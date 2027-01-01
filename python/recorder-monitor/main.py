"""Run a single status check or serve a shared, read-only snapshot."""

import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic

import httpx

from recorder import Log, Recorder, RecorderError, State, Status


def demo_snapshot():
    now = datetime.now(timezone.utc)
    logs = [
        Log(LogId=i, LogName=name, SourceType=source, State=state,
            LastSegmentRecordedUtc=now - timedelta(seconds=age) if age else None,
            SourceLabel="Studio inputs 1–2" if source == "Soundcard" else "stream.example.org:8000",
            RequestedState="Running" if state == "StartPending" else state,
            SegmentDurationSeconds=60, ProcessRestarts=0)
        for i, (name, source, state, age) in enumerate([
            ("Studio One", "Soundcard", "Running", 12),
            ("Network feed", "URL", "Stopped", 480),
            ("Studio Two", "Soundcard", "StartPending", None),
            ("Outside broadcast", "URL", "Undefined", None),
            ("Backup feed", "URL", "Running", 165),
        ], 1)
    ]
    return "Demo", Status(UtcTime=now, Logs=logs)


def segment_health(log, now, since):
    """Use Recorder time. Allow two nominal intervals for the first notification."""
    if log.State != State.RUNNING:
        return "Stopped" if log.State == State.STOPPED else "Not assessed"
    duration = log.SegmentDurationSeconds
    if not duration or duration < 0:
        return "Unknown interval"
    if since:
        waiting = (now - since).total_seconds()
        return "First segment late" if waiting > 2 * duration else "Awaiting first segment"
    age = (now - log.LastSegmentRecordedUtc).total_seconds()
    if age < 0:
        return "Check clock"
    return "Segment late" if age > 2 * duration else "On time"


async def read_detail(operation, log_id):
    """Allow messages and process counters to fail independently."""
    try:
        return await operation(log_id)
    except (RecorderError, ValueError, TypeError, KeyError):
        return None


class Monitor:
    def __init__(self, recorder, interval):
        self.recorder = recorder
        self.interval = interval
        self.last_good = None
        self.data = {}
        self.error = "Waiting for first poll"
        self.waiting_since = {}
        self.details_cache = {}
        self.locks = {}
        self.metadata_due = asyncio.Event()
        self.rows = {}
        self.poll_lock = asyncio.Lock()
        self.next_manual = float("-inf")

    async def poll(self, manual=False):
        """Serialise polls and limit repeated clicks across dashboards."""
        async with self.poll_lock:
            if manual:
                if monotonic() < self.next_manual:
                    return
                self.next_manual = monotonic() + 2
                self.details_cache.clear()
            await self._poll()

    async def _poll(self):
        try:
            build, status = await self.recorder.snapshot() if self.recorder else demo_snapshot()
        except RecorderError as exc:
            self.error = str(exc)
        except (ValueError, KeyError, TypeError):
            self.error = "Unexpected Recorder response format"
        else:
            previous = self.rows
            self.data = {"build": build, **status.model_dump(mode="json")}
            self.rows = {}
            for log, row in zip(status.Logs, self.data["Logs"]):
                key = log.LogId
                self.rows[key] = row
                prior = previous.get(key)
                if prior and (prior["State"] != log.State or prior["ProcessRestarts"] != log.ProcessRestarts):
                    self.details_cache.pop(key, None)
                    self.waiting_since.pop(key, None)
                    if (log.State == State.RUNNING and log.LastSegmentRecordedUtc and
                            row["LastSegmentRecordedUtc"] == prior["LastSegmentRecordedUtc"]):
                        self.waiting_since[key] = status.UtcTime
                elif prior and "Metadata" in prior:
                    row["Metadata"] = prior["Metadata"]
                if log.State == State.RUNNING and not log.LastSegmentRecordedUtc:
                    self.waiting_since.setdefault(key, status.UtcTime)
                since = self.waiting_since.get(key)
                if since and log.LastSegmentRecordedUtc and log.LastSegmentRecordedUtc >= since:
                    self.waiting_since.pop(key)
                    since = None
                row["SegmentHealth"] = segment_health(log, status.UtcTime, since)
                self.locks.setdefault(key, asyncio.Lock())
            for key in self.locks.keys() - self.rows.keys():
                self.locks.pop(key)
                self.waiting_since.pop(key, None)
                self.details_cache.pop(key, None)
            self.last_good = monotonic()
            self.error = None
            self.metadata_due.set()

    async def read_metadata(self, log_id, row=None):
        if row is not None and "Metadata" in row:
            return row["Metadata"]
        if self.recorder:
            return await read_detail(self.recorder.metadata, log_id)
        return "Studio One · Morning programme" if log_id == 1 else ""

    async def refresh_metadata(self):
        """Keep optional reads off the status polling path and bound concurrency."""
        limit = asyncio.Semaphore(4)

        async def update(row):
            async with limit:
                if self.result()["stale"]:
                    return
                value = await self.read_metadata(row["LogId"])
                # A state change or restart invalidates in-flight metadata.
                current = self.rows.get(row["LogId"])
                if (current and current["State"] == State.RUNNING and
                        current["ProcessRestarts"] == row["ProcessRestarts"] and not self.result()["stale"]):
                    current["Metadata"] = value

        await asyncio.gather(*(update(row) for row in self.rows.values() if row["State"] == State.RUNNING))

    async def details(self, log_id):
        """Share on-demand reads for 30 seconds, invalidating on state changes."""
        lock = self.locks.get(log_id)
        if not lock:
            return None
        async with lock:
            row = self.rows.get(log_id)
            if not row or self.result()["stale"] or row["State"] == State.UNDEFINED:
                return None
            state = row["State"]
            cached = self.details_cache.get(log_id)
            if cached and cached[0] == state and monotonic() < cached[1]:
                return {**cached[2], "metadata": row.get("Metadata", cached[2]["metadata"])}
            if self.recorder:
                process, messages, metadata = await asyncio.gather(
                    read_detail(self.recorder.process_info, log_id),
                    read_detail(self.recorder.messages, log_id),
                    self.read_metadata(log_id, row),
                )
            else:
                metadata = await self.read_metadata(log_id, row)
                process = {"ProcessRunning": state == State.RUNNING}
                if process["ProcessRunning"]:
                    process.update(ProcessId=1200 + log_id, WorkingSetBytes=104857600,
                                   UptimeSeconds=560, IOWriteBytes=10844792422, ThreadCount=18)
                messages = [{"Severity": "Information", "MessageType": "NewSegment",
                             "Message": "Simulated segment received",
                             "TimestampUtc": row["LastSegmentRecordedUtc"]}] if row["LastSegmentRecordedUtc"] else []
            details = {"process": process, "messages": messages, "metadata": metadata, "state": state}
            if self.locks.get(log_id) is lock:
                self.details_cache[log_id] = (state, monotonic() + 30, details)
            return details

    def result(self):
        age = monotonic() - self.last_good if self.last_good is not None else None
        return {**self.data, "error": self.error, "age": age,
                "stale": bool(self.error) or age is None or age > 3 * self.interval}


@asynccontextmanager
async def open_monitor(args):
    url = "http://localhost/" if args.demo else f"{args.server}/BrMyriadLogging/v7/Service/api/"
    async with httpx.AsyncClient(base_url=url, timeout=args.timeout, trust_env=False,
                                 headers={"Accept": "application/json"}) as client:
        recorder = None if args.demo else Recorder(client, os.environ["MYRIADLOGGING_READ_KEY"])
        yield Monitor(recorder, args.interval)


async def check(args):
    async with open_monitor(args) as monitor:
        await monitor.poll()
        data = monitor.result()
        if data["error"]:
            raise SystemExit(data["error"])
        print(f"Myriad Logging v7  |  {args.server}  |  {data['build']}  |  {data['UtcTime']}")
        print(f"{'ID':>4}  {'Log':30}  {'Source':12}  State")
        for log in data["Logs"]:
            print(f"{log['LogId']:4}  {log['LogName']:30}  {log['SourceType']:12}  {log['State']}")


def serve(args):
    import uvicorn
    from fastapi import FastAPI, Header
    from fastapi.responses import FileResponse
    from monitoring import add_monitoring_routes, check_log

    async def refresh(monitor):
        while True:
            await monitor.poll()
            await asyncio.sleep(args.interval)

    async def refresh_metadata(monitor):
        while True:
            await monitor.metadata_due.wait()
            monitor.metadata_due.clear()
            await monitor.refresh_metadata()

    @asynccontextmanager
    async def lifespan(app):
        async with open_monitor(args) as monitor:
            app.state.monitor = monitor
            task = asyncio.create_task(refresh(monitor))
            metadata = asyncio.create_task(refresh_metadata(monitor))
            try:
                yield
            finally:
                task.cancel()
                metadata.cancel()
                await asyncio.gather(task, metadata, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    expected = set(args.expect_running)
    add_monitoring_routes(app, expected, args.demo)

    @app.get("/")
    async def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.get("/api/status")
    async def status():
        data = app.state.monitor.result()
        if "Logs" in data:
            data["Logs"] = [
                {**row, "ExpectedStop": row["State"] == State.STOPPED and check_log(row, row["LogId"] in expected)[0]}
                for row in data["Logs"]
            ]
        return {"server": args.server, "interval": args.interval, **data}

    @app.post("/api/refresh")
    async def manual_refresh(x_monitor_refresh: str = Header()):
        await app.state.monitor.poll(manual=True)
        return await status()

    @app.get("/api/logs/{log_id}/details")
    async def details(log_id: int):
        return await app.state.monitor.details(log_id)

    uvicorn.run(app, host="0.0.0.0" if args.container else "127.0.0.1", port=args.port, access_log=False)


def parse_args(argv=None):
    """Use the Docker host or native localhost unless a server or demo is specified."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", default=os.environ.get("MYRIADLOGGING_SERVER"), help="Recorder origin")
    parser.add_argument("--interval", type=int, default=10, help="Seconds between polls")
    parser.add_argument("--timeout", type=int, default=5, help="HTTP timeout in seconds")
    parser.add_argument("--port", type=int, default=8080, help="Local dashboard port")
    parser.add_argument("--container", action="store_true",
                        help="Bind all interfaces inside Docker only. Publish on host loopback.")
    parser.add_argument("--expect-running", action="append", type=int, default=[], metavar="ID",
                        help="Require this Log to run in health checks (repeatable)")
    parser.add_argument("--demo", action="store_true", help="Use simulated data")
    parser.add_argument("--once", action="store_true", help="Print one snapshot and exit")
    args = parser.parse_args(argv)
    if min(args.interval, args.timeout, args.port) < 1 or args.port > 65535:
        parser.error("Check interval, timeout and port")
    if args.demo:
        args.server = "Simulation"
    else:
        default_server = "http://host.docker.internal:9180" if args.container else "http://localhost:9180"
        origin = httpx.URL(args.server or default_server)
        if origin.scheme not in ("http", "https") or not origin.host or origin.userinfo or origin.raw_path != b"/" or origin.fragment:
            parser.error("Specify an HTTP(S) origin with no credentials or path")
        args.server = str(origin).rstrip("/")
        if not os.environ.get("MYRIADLOGGING_READ_KEY", "").strip():
            parser.error("Set MYRIADLOGGING_READ_KEY or use --demo")
    return args


if __name__ == "__main__":
    args = parse_args()
    if args.once:
        asyncio.run(check(args))
    else:
        serve(args)
