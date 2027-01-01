"""Read-only Myriad Logging v7 client. No web server dependencies."""

from enum import StrEnum
from time import monotonic
from urllib.parse import urlsplit

import httpx
from pydantic import AwareDatetime, BaseModel


class State(StrEnum):
    RUNNING = "Running"
    STOPPED = "Stopped"
    START_PENDING = "StartPending"
    STOP_PENDING = "StopPending"
    UNDEFINED = "Undefined"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            return cls.UNDEFINED


class Source(StrEnum):
    SOUNDCARD = "Soundcard"
    URL = "URL"
    UNKNOWN = "Unknown"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            return cls.UNKNOWN


class Version(BaseModel):
    FileVersion: str
    InformationVersion: str
    AssemblyVersion: dict[str, int]


class Log(BaseModel):
    LogId: int
    LogName: str
    SourceType: Source
    SourceLabel: str | None = None
    State: State
    RequestedState: State | None = None
    LastSegmentRecordedUtc: AwareDatetime | None = None
    SegmentDurationSeconds: int | None = None
    ProcessRestarts: int | None = None
    LastErrorUtc: AwareDatetime | None = None
    LastErrorMessage: str | None = None


def source_label(item):
    """Retain a device name or stream host and port, never a raw stream URL."""
    if item.get("SourceType") == Source.SOUNDCARD:
        return item.get("SourceDeviceName")
    if item.get("SourceType") != Source.URL or not isinstance(item.get("SourceUrl"), str):
        return None
    try:
        url = urlsplit(item["SourceUrl"])
        host = url.hostname
        if not host or "\\" in host or "%" in host:
            return None
        if ":" in host:
            host = f"[{host}]"
        return f"{host}:{url.port}" if url.port else host
    except ValueError:
        return None


class ProcessInfo(BaseModel):
    LogId: int
    ProcessRunning: bool
    ProcessId: int | None = None
    UptimeSeconds: float | None = None
    WorkingSetBytes: int | None = None
    IOWriteBytes: int | None = None
    ThreadCount: int | None = None


class Message(BaseModel):
    TimestampUtc: AwareDatetime
    Severity: str
    MessageType: str
    Message: str


class Status(BaseModel):
    UtcTime: AwareDatetime
    Logs: list[Log]


class RecorderError(Exception):
    """Safe to display without disclosing wire data or credentials."""


class Recorder:
    def __init__(self, client: httpx.AsyncClient, key: str):
        self.client = client
        self.headers = {"X-API-Key": key}
        self.version = None
        self.configured = []
        self.discovery_due = float("-inf")

    async def _get(self, route, **params):
        try:
            response = await self.client.get(
                route, params=params, headers={} if route == "Application/GetVersion" else self.headers
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            message = f"{route} returned HTTP {exc.response.status_code}"
            if exc.response.status_code == 401:
                message += ". Check the Recorder address and read API key."
            raise RecorderError(message) from exc
        except httpx.RequestError as exc:
            raise RecorderError(
                f"Recorder unavailable ({type(exc).__name__}). "
                "Check the Recorder address and port, and make sure the Recorder Service is running."
            ) from exc
        except ValueError as exc:
            raise RecorderError("Invalid Recorder JSON") from exc

        if not isinstance(data, dict):
            raise RecorderError("Invalid Recorder response")
        if data.get("FailMessage") or data.get("ExceptionMessage"):
            raise RecorderError(f"{route} reported a failure")
        return data

    async def get_version(self):
        return Version.model_validate((await self._get("Application/GetVersion"))["Result"])

    async def read_logs(self):
        items = (await self._get("Recorder/ReadLogs"))["Result"]
        logs = []
        for item in items:
            log = Log.model_validate(item)
            log.SourceLabel = source_label(item)
            logs.append(log)
        return logs

    async def get_status(self):
        return Status.model_validate(await self._get("Application/GetStatus"))

    async def process_info(self, log_id):
        data = await self._get("Recorder/ReadProcessInfo", logId=log_id)
        info = ProcessInfo.model_validate(data["Result"])
        if info.LogId != log_id:
            raise RecorderError("Unexpected process Log ID")
        return info.model_dump(mode="json")

    async def metadata(self, log_id):
        data = await self._get("Recorder/GetMetadata", logId=log_id)
        value = data.get("Result")
        return value if isinstance(value, str) else ""

    async def messages(self, log_id):
        data = await self._get("Recorder/GetMessages", logId=log_id)
        items = [Message.model_validate(item) for item in data["Result"]]
        items.sort(key=lambda item: item.TimestampUtc, reverse=True)
        return [item.model_dump(mode="json") for item in items[:5]]

    async def snapshot(self):
        """Refresh discovery every five minutes. Only status confirms loaded Logs."""
        if monotonic() >= self.discovery_due:
            self.version = await self.get_version()
            self.configured = await self.read_logs()
            self.discovery_due = monotonic() + 300

        status = await self.get_status()
        logs = {log.LogId: log.model_copy(update={"State": State.UNDEFINED})
                for log in self.configured}
        for log in status.Logs:
            configured = logs.get(log.LogId)
            log.SourceLabel = configured.SourceLabel if configured and configured.SourceType == log.SourceType else None
            logs[log.LogId] = log
        status.Logs = [logs[key] for key in sorted(logs)]
        return self.version.FileVersion, status
