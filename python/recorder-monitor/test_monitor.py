"""Offline contract checks using the same HTTP client as the dashboard."""

import asyncio
import os
import unittest
from unittest.mock import patch

import httpx

from main import Monitor, parse_args
from recorder import Recorder

VERSION = {"AssemblyVersion": {"_Major": 7, "_Minor": 0, "_Build": 1, "_Revision": 2},
           "FileVersion": "7.0.1.2", "InformationVersion": "7.0.1"}
LOG = {"LogId": 1, "LogName": "Studio", "SourceType": "Soundcard", "State": "Running"}
STATUS = {"Result": None, "UtcTime": "2026-12-31T16:00:00Z", "Logs": [LOG]}


class StartupTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_container_without_origin_requires_key_unless_demo_is_explicit(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            parse_args(["--container"])
        self.assertEqual(error.exception.code, 2)
        self.assertTrue(parse_args(["--container", "--demo"]).demo)

    @patch.dict(os.environ, {"MYRIADLOGGING_READ_KEY": "example"}, clear=True)
    def test_container_without_origin_uses_host(self):
        for settings in ({}, {"MYRIADLOGGING_SERVER": ""}):
            with self.subTest(settings=settings), patch.dict(os.environ, settings):
                args = parse_args(["--container"])
                self.assertFalse(args.demo)
                self.assertEqual(args.server, "http://host.docker.internal:9180")

    @patch.dict(os.environ, {"MYRIADLOGGING_SERVER": "http://recorder:9180"}, clear=True)
    def test_live_requires_key_unless_demo_is_explicit(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            parse_args(["--container"])
        self.assertEqual(error.exception.code, 2)
        self.assertTrue(parse_args(["--container", "--demo"]).demo)
        os.environ["MYRIADLOGGING_READ_KEY"] = "example"
        args = parse_args(["--container"])
        self.assertFalse(args.demo)
        self.assertEqual(args.server, "http://recorder:9180")
        self.assertEqual(parse_args(["--server", "http://other:9180"]).server, "http://other:9180")

    @patch.dict(os.environ, {"MYRIADLOGGING_READ_KEY": "example"}, clear=True)
    def test_native_default_is_unchanged(self):
        args = parse_args([])
        self.assertFalse(args.demo)
        self.assertEqual(args.server, "http://localhost:9180")


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = []
        self.details = {}
        self.discovery = [dict(LOG, LogId=2, SourceUrl="private"), LOG]
        self.response = httpx.Response(200, json=STATUS)
        client = httpx.AsyncClient(base_url="http://test/api/",
                                   transport=httpx.MockTransport(self.respond))
        self.addAsyncCleanup(client.aclose)
        self.monitor = Monitor(Recorder(client, "test-key"), 10)

    def respond(self, request):
        self.assertEqual(request.method, "GET")
        path = request.url.path
        self.calls.append(path)
        if path == "/api/Application/GetVersion":
            self.assertNotIn("X-API-Key", request.headers)
            return httpx.Response(200, json={"Result": VERSION})
        self.assertEqual(request.headers["X-API-Key"], "test-key")
        if path == "/api/Recorder/ReadLogs":
            return httpx.Response(200, json={"Result": self.discovery})
        if path in self.details:
            self.assertEqual(request.url.params["logId"], "1")
            return self.details[path]
        self.assertEqual(path, "/api/Application/GetStatus")
        if isinstance(self.response, Exception):
            raise self.response
        return self.response

    async def test_summary_metadata_is_optional_and_only_for_running_logs(self):
        path = "/api/Recorder/GetMetadata"
        self.details[path] = httpx.Response(200, json={"Result": "Morning show"})
        await self.monitor.poll()
        await self.monitor.refresh_metadata()
        running, unloaded = self.monitor.result()["Logs"]
        self.assertEqual(running["Metadata"], "Morning show")
        self.assertNotIn("Metadata", unloaded)
        self.assertEqual(self.calls[3:], [path])
        await self.monitor.poll()
        self.assertEqual(self.monitor.result()["Logs"][0]["Metadata"], "Morning show")
        self.details[path] = httpx.Response(503)
        await self.monitor.refresh_metadata()
        self.assertIsNone(self.monitor.result()["Logs"][0]["Metadata"])
        self.assertFalse(self.monitor.result()["stale"])
        self.response = httpx.Response(200, json=dict(STATUS, Logs=[dict(LOG, State="Stopped")]))
        await self.monitor.poll()
        await self.monitor.refresh_metadata()
        self.assertNotIn("Metadata", self.monitor.result()["Logs"][0])
        self.assertEqual(self.calls.count(path), 2)

    async def test_slow_metadata_does_not_block_status_or_survive_a_restart(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def slow_read(log_id):
            started.set()
            await release.wait()
            return "Old programme"

        await self.monitor.poll()
        with patch.object(self.monitor.recorder, "metadata", slow_read):
            task = asyncio.create_task(self.monitor.refresh_metadata())
            await asyncio.wait_for(started.wait(), 1)
            self.response = httpx.Response(200, json=dict(STATUS, Logs=[dict(LOG, ProcessRestarts=2)]))
            await asyncio.wait_for(self.monitor.poll(), 1)
            release.set()
            await task
        self.assertNotIn("Metadata", self.monitor.result()["Logs"][0])

    async def test_discovery_and_cache(self):
        await self.monitor.poll()
        data = self.monitor.result()
        self.assertEqual(data["build"], VERSION["FileVersion"])
        self.assertNotIn("private", str(data))
        self.assertEqual([(x["LogId"], x["State"]) for x in data["Logs"]],
                         [(1, "Running"), (2, "Undefined")])
        self.assertFalse(self.monitor.result()["stale"])
        self.assertEqual(len(self.calls), 3)
        await self.monitor.poll()
        self.assertEqual(len(self.calls), 4)
        with patch("main.monotonic", return_value=self.monitor.last_good + 31):
            self.assertTrue(self.monitor.result()["stale"])

    async def test_only_unauthorised_requests_include_the_api_key_hint(self):
        self.response = httpx.Response(401)
        await self.monitor.poll()
        self.assertEqual(self.monitor.result()["error"],
                         "Application/GetStatus returned HTTP 401. Check the Recorder address and read API key.")
        self.response = httpx.Response(500)
        await self.monitor.poll()
        self.assertEqual(self.monitor.result()["error"], "Application/GetStatus returned HTTP 500")

    async def test_unavailable_recorder_includes_connection_hint(self):
        for failure in (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
            with self.subTest(failure=failure):
                self.response = failure("private")
                await self.monitor.poll()
                self.assertEqual(
                    self.monitor.result()["error"],
                    f"Recorder unavailable ({failure.__name__}). "
                    "Check the Recorder address and port, and make sure the Recorder Service is running.",
                )

    async def test_failures_keep_previous_snapshot_then_recover(self):
        await self.monitor.poll()
        for failure in [httpx.ReadTimeout("timeout"), httpx.Response(401),
                        httpx.Response(200, json={"FailMessage": "private"}),
                        httpx.Response(200, json={"ExceptionMessage": "private"}),
                        httpx.Response(200, text="invalid"), httpx.Response(200, json={})]:
            self.response = failure
            await self.monitor.poll()
            data = self.monitor.result()
            self.assertTrue(data["stale"])
            self.assertTrue(data["error"])
            self.assertNotIn("private", str(data))
            self.assertEqual(data["Logs"][0]["State"], "Running")
        self.response = httpx.Response(200, json=STATUS)
        await self.monitor.poll()
        self.assertFalse(self.monitor.result()["stale"])

    async def test_future_and_pending_states(self):
        logs = [dict(LOG, State="StopPending"),
                dict(LOG, LogId=3, State="Future", SourceType="Other")]
        self.response = httpx.Response(200, json=dict(STATUS, Logs=logs))
        await self.monitor.poll()
        result = self.monitor.result()["Logs"]
        self.assertEqual(result[0]["State"], "StopPending")
        self.assertEqual(result[-1]["State"], "Undefined")
        self.assertEqual(result[-1]["SourceType"], "Unknown")

    async def test_empty_is_valid(self):
        self.discovery = []
        self.response = httpx.Response(200, json=dict(STATUS, Logs=[]))
        await self.monitor.poll()
        self.assertEqual(self.monitor.result()["Logs"], [])
        self.assertFalse(self.monitor.result()["stale"])

    async def test_details_on_demand_and_shared(self):
        await self.monitor.poll()
        self.assertIsNone(await self.monitor.details(2))
        self.assertIsNone(await self.monitor.details(999))
        self.assertEqual(len(self.calls), 3)
        messages = [dict(MessageType="NewSegment", Severity="Information",
                         Message=str(i), TimestampUtc=f"2026-12-31T16:0{i}:00Z")
                    for i in range(7)]
        self.details = {
            "/api/Recorder/ReadProcessInfo": httpx.Response(200, json={
                "Result": {"LogId": 1, "ProcessRunning": True, "WorkingSetBytes": 1024}}),
            "/api/Recorder/GetMessages": httpx.Response(200, json={"Result": messages}),
            "/api/Recorder/GetMetadata": httpx.Response(200, json={"Result": "Breakfast show"}),
        }
        first, second = await asyncio.gather(self.monitor.details(1), self.monitor.details(1))
        self.assertEqual(first, second)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(first["metadata"], "Breakfast show")
        self.assertEqual(first["process"]["WorkingSetBytes"], 1024)
        self.assertEqual([m["Message"] for m in first["messages"]], list("65432"))
        self.response = httpx.Response(200, json=dict(STATUS, Logs=[dict(LOG, State="Stopped")]))
        self.details["/api/Recorder/ReadProcessInfo"] = httpx.Response(200, json={
            "Result": {"LogId": 1, "ProcessRunning": False, "WorkingSetBytes": None}})
        self.details["/api/Recorder/GetMessages"] = httpx.Response(200, json={"FailMessage": "failed"})
        await self.monitor.poll()
        stopped = await self.monitor.details(1)
        self.assertFalse(stopped["process"]["ProcessRunning"])
        self.assertIsNone(stopped["messages"])
        self.assertFalse(self.monitor.result()["stale"])
        self.response = httpx.Response(401)
        await self.monitor.poll()
        self.assertIsNone(await self.monitor.details(1))

    async def test_source_labels_exclude_private_fields(self):
        self.discovery = [
            dict(LOG, SourceDeviceName="Inputs 1 and 2"),
            dict(LOG, LogId=2, SourceType="URL", SourceUrl="https://user:private@feed.example:8443/private?key=private"),
            dict(LOG, LogId=3, SourceType="URL", SourceUrl="https://private:invalid"),
        ]
        await self.monitor.poll()
        rows = self.monitor.result()["Logs"]
        self.assertEqual([row["SourceLabel"] for row in rows], ["Inputs 1 and 2", "feed.example:8443", None])
        self.assertNotIn("private", str(rows))

    async def test_manual_refresh_updates_status_without_repeating_discovery(self):
        await self.monitor.poll()
        self.monitor.details_cache[1] = ("Running", 0, {})
        await asyncio.gather(self.monitor.poll(manual=True), self.monitor.poll(manual=True))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.calls[-1], "/api/Application/GetStatus")
        self.assertFalse(self.monitor.details_cache)

    async def test_segment_age_uses_recorder_time(self):
        for state, time, expected in [
            ("Running", "15:58:00", "On time"),
            ("Running", "15:57:59", "Segment late"),
            ("Stopped", "15:00:00", "Stopped"),
            ("StartPending", "15:00:00", "Not assessed"),
            ("Running", "16:00:01", "Check clock"),
        ]:
            log = dict(LOG, State=state, SegmentDurationSeconds=60,
                       LastSegmentRecordedUtc=f"2026-12-31T{time}Z")
            self.response = httpx.Response(200, json=dict(STATUS, Logs=[log]))
            await self.monitor.poll()
            self.assertEqual(self.monitor.result()["Logs"][0]["SegmentHealth"], expected)

    async def test_first_segment_grace_resets_on_stop(self):
        for state, minute, expected in [
            ("Running", 0, "Awaiting first segment"),
            ("Running", 3, "First segment late"),
            ("Stopped", 4, "Stopped"),
            ("Running", 5, "Awaiting first segment"),
        ]:
            log = dict(LOG, State=state, SegmentDurationSeconds=60)
            self.response = httpx.Response(200, json=dict(
                STATUS, UtcTime=f"2026-12-31T16:0{minute}:00Z", Logs=[log]))
            await self.monitor.poll()
            self.assertEqual(self.monitor.result()["Logs"][0]["SegmentHealth"], expected)

    async def test_restart_ignores_old_notification(self):
        for state, segment, expected in [
            ("Stopped", "15:00:00", "Stopped"),
            ("Running", "15:00:00", "Awaiting first segment"),
            ("Running", "16:00:00", "On time"),
        ]:
            log = dict(LOG, State=state, SegmentDurationSeconds=60,
                       LastSegmentRecordedUtc=f"2026-12-31T{segment}Z")
            self.response = httpx.Response(200, json=dict(STATUS, Logs=[log]))
            await self.monitor.poll()
            self.assertEqual(self.monitor.result()["Logs"][0]["SegmentHealth"], expected)
