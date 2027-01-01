"""Exercise the public HTTP routes in memory without contacting a Recorder."""

import unittest

import httpx
from fastapi import FastAPI
from prometheus_client.parser import text_string_to_metric_families

from main import Monitor
from monitoring import add_monitoring_routes


class MonitoringTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.monitor = Monitor(None, 10)
        app = FastAPI()
        app.state.monitor = self.monitor
        self.expected = set()
        add_monitoring_routes(app, self.expected, True)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def samples(self):
        response = await self.client.get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/plain"))
        return {(sample.name, sample.labels.get("log_id")): sample.value
                for family in text_string_to_metric_families(response.text)
                for sample in family.samples}

    async def test_fresh_but_late(self):
        await self.monitor.poll()
        self.assertEqual((await self.client.get("/health/recorder")).status_code, 200)
        overall = await self.client.get("/health")
        self.assertEqual(overall.status_code, 503)
        self.assertEqual(overall.json()["logs"]["5"]["reason"], "Segment late")
        self.assertEqual((await self.client.get("/health/logs/5")).status_code, 503)
        self.assertEqual((await self.client.get("/health/logs/99")).status_code, 404)
        samples = await self.samples()
        self.assertEqual(samples["myriad_monitor_ok", None], 0)
        self.assertEqual(samples["myriad_recorder_up", None], 1)
        self.assertEqual(samples["myriad_log_segment_late", "5"], 1)
        self.assertEqual(samples["myriad_log_running", "5"], 1)
        self.assertEqual(samples["myriad_log_ok", "2"], 1)
        self.assertEqual(samples["myriad_log_running", "2"], 0)

    async def test_expected_logs(self):
        await self.monitor.poll()
        self.monitor.data["Logs"] = self.monitor.data["Logs"][:2]
        self.assertEqual((await self.client.get("/health")).status_code, 200)
        self.expected.update([2, 99])
        self.assertEqual((await self.client.get("/health")).status_code, 503)
        for key in (2, 99):
            response = await self.client.get(f"/health/logs/{key}")
            self.assertEqual(response.status_code, 503)
            self.assertFalse(response.json()["ok"])
        self.expected.clear()
        self.monitor.data["Logs"][1]["RequestedState"] = "Running"
        self.assertEqual((await self.client.get("/health/logs/2")).status_code, 503)

    async def test_startup_stale_and_recovery(self):
        for mode in ("startup", "failed", "expired"):
            if mode != "startup":
                await self.monitor.poll()
                if mode == "failed":
                    self.monitor.error = "offline"
                else:
                    self.monitor.last_good -= 31
            for path in ("/health", "/health/recorder", "/health/logs/1"):
                response = await self.client.get(path)
                self.assertEqual(response.status_code, 503)
                self.assertTrue(response.json()["error"])
            samples = await self.samples()
            self.assertEqual(samples["myriad_recorder_up", None], 0)
            self.assertFalse(any(key for name, key in samples))
        await self.monitor.poll()
        self.assertEqual((await self.client.get("/health/logs/1")).status_code, 200)
        self.assertEqual((await self.samples())["myriad_log_ok", "1"], 1)
