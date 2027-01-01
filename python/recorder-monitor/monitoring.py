"""Read-only monitoring views of the shared Recorder snapshot."""

from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

from recorder import State


def check_log(log, required):
    state = log["State"]
    if state == State.RUNNING:
        segment = log["SegmentHealth"]
        return segment in ("On time", "Awaiting first segment"), segment
    if required or log["RequestedState"] == State.RUNNING:
        return False, "Expected running"
    return state == State.STOPPED, state


def report(snapshot, expected, demo):
    """Ignore historical rows when the Recorder is unreachable or data has aged out."""
    fresh = not snapshot["stale"]
    checks = {}
    if fresh:
        for log in snapshot["Logs"]:
            key = log["LogId"]
            ok, reason = check_log(log, key in expected)
            checks[key] = {"logId": key, "state": log["State"], "ok": ok, "reason": reason}
        for key in sorted(expected - checks.keys()):
            checks[key] = {"logId": key, "state": "Missing", "ok": False, "reason": "Required Log missing"}
    return {
        "ok": fresh and all(item["ok"] for item in checks.values()),
        "recorderOk": fresh,
        "demo": demo,
        "ageSeconds": snapshot["age"],
        "error": snapshot["error"] or (None if fresh else "Stale Recorder data"),
        "logs": checks,
    }


def metrics(result):
    """Create an isolated registry so removed and stale Logs leave no old samples."""
    registry = CollectorRegistry()
    Gauge("myriad_recorder_up", "Latest Recorder poll succeeded and is fresh.",
          registry=registry).set(result["recorderOk"])
    Gauge("myriad_monitor_ok", "Recorder and all Log checks pass.",
          registry=registry).set(result["ok"])
    Gauge("myriad_monitor_demo", "Monitor is using simulated data.",
          registry=registry).set(result["demo"])
    if result["ageSeconds"] is not None:
        Gauge("myriad_snapshot_age_seconds", "Seconds since the last successful poll.",
              registry=registry).set(result["ageSeconds"])

    def per_log(name, help_text):
        return Gauge("myriad_log_" + name, help_text, ["log_id"], registry=registry)

    passed = per_log("ok", "Log meets the configured monitoring policy.")
    running = per_log("running", "Recorder reports the Log as Running.")
    late = per_log("segment_late", "A segment notification is overdue.")
    for key, check in result["logs"].items():
        passed.labels(key).set(check["ok"])
        running.labels(key).set(check["state"] == State.RUNNING)
        late.labels(key).set(check["reason"] in ("Segment late", "First segment late"))
    return generate_latest(registry)


def add_monitoring_routes(app, expected, demo):
    def current():
        return report(app.state.monitor.result(), expected, demo)

    def response(data):
        return JSONResponse(data, status_code=200 if data["ok"] else 503,
                            headers={"Cache-Control": "no-store"})

    @app.get("/health")
    async def overall():
        return response(current())

    @app.get("/health/recorder")
    async def recorder():
        data = current()
        return response({"ok": data["recorderOk"], "demo": demo,
                         "ageSeconds": data["ageSeconds"], "error": data["error"]})

    @app.get("/health/logs/{log_id}")
    async def individual(log_id: int):
        data = current()
        if not data["recorderOk"]:
            return response({"ok": False, "demo": demo, "error": data["error"]})
        if log_id not in data["logs"]:
            return JSONResponse({"ok": False, "demo": demo, "error": "Unknown Log"}, status_code=404,
                                headers={"Cache-Control": "no-store"})
        return response({"demo": demo, **data["logs"][log_id]})

    @app.get("/metrics")
    async def scrape():
        return Response(metrics(current()), headers={"Content-Type": CONTENT_TYPE_LATEST,
                                                     "Cache-Control": "no-store"})
