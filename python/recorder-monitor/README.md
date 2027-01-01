# Myriad Logging v7 Recorder monitor

Run from this folder with Python 3.11 or later. No Myriad assemblies, database
connection, JavaScript build or Visual Studio startup project are required.

## Try the demo

Run the setup script in a writable folder. It creates or reuses .venv and
installs the requirements with pip. Run it again after updating the example.

Windows with PowerShell

```powershell
python install.py
.\StartDemo.cmd
```

Linux with Python 3.11 or later and venv installed

```sh
python3 install.py
.venv/bin/python main.py --demo
```

Open http://127.0.0.1:8080 and select System, Light or Dark. Simulated Logs
exercise running, stopped, pending and unknown states. Stop with Ctrl+C.

## Connect to a Recorder

Use the read key for the specified computer. The default Recorder is
http://localhost:9180. Use a trusted network for plain HTTP. The dashboard
listens only on this computer and has no user authentication. Native Python
reads MYRIADLOGGING_SERVER and MYRIADLOGGING_READ_KEY from the process
environment. An explicit --server takes precedence. Only Docker Compose
loads .env and maps MYRIADLOGGING_PORT. Use --port for native Python.

```powershell
$env:MYRIADLOGGING_READ_KEY = [Net.NetworkCredential]::new('', (Read-Host 'Read key' -AsSecureString)).Password
.\.venv\Scripts\python main.py --server http://RECORDER:9180 --once
.\.venv\Scripts\python main.py --server http://RECORDER:9180 --interval 10 --timeout 5 --port 8080
Remove-Item Env:MYRIADLOGGING_READ_KEY
```

In Bash, read the key without putting it into your command history.

```bash
read -rsp 'Read key: ' MYRIADLOGGING_READ_KEY
echo
MYRIADLOGGING_READ_KEY="$MYRIADLOGGING_READ_KEY" .venv/bin/python main.py --server http://RECORDER:9180
unset MYRIADLOGGING_READ_KEY
```

The standalone check needs only HTTPX and Pydantic. See recorder.py for the
client and the Recorder's hosted Swagger for its API contract. The monitor polls
once for all viewers and refreshes configured Logs every five minutes. A removed
Log may remain Undefined until discovery refreshes. Timestamps default to the browser's local time.
The last segment time is notification receipt. Running alone cannot confirm
recording health.

The local /api/status endpoint serves the cached snapshot. Check stale and error
before using Logs. A failed poll retains the last successful snapshot. The browser
refreshes every two seconds. Use --help for settings and python -m unittest -v
inside the virtual environment for offline tests.

## Inspect a Log

Running Logs show available metadata under the Log name. After each successful
status poll the monitor reads metadata separately, shared across viewers.
Missing metadata leaves the row blank and does not affect health checks.

Select Log names to expand several at once. Each expanded Log shows its ID, metadata,
process statistics and the five newest messages. These reads share a 30-second
cache. Refresh requests a new status and reloads open details. Manual polls
are limited to one every two seconds. Discovery still runs every five minutes.

Choose UTC or Local to change the display. The browser remembers your choice.
A grey Stopped badge means the Log is allowed to be stopped. Red indicates a
Log expected to be running. Late Logs are highlighted and counted separately.

The Source column shows the device name or stream host and port. Messages,
metadata and errors may include private information. Review them before
sharing screenshots.

A running Log is late when the last notification is more than two nominal
segment intervals old, measured against Recorder UTC. With no notification,
the grace period starts when the monitor first observes the Log running.
Stopped, pending and undefined Logs do not trigger late warnings. Treat
stale results as historical. Try Backup feed in --demo to see a late segment.

## Connect a monitoring agent

Run the agent on the dashboard host. All checks use the same cached poll.
The endpoints listen on loopback and require no API key. Keep the Recorder
key with the Python process.

| GET path | Meaning |
| --- | --- |
| `/health` | Overall status with checks keyed by Log ID |
| `/health/recorder` | Latest poll succeeded and is at most three polling intervals old |
| `/health/logs/1` | One Log's state, verdict and reason |
| `/metrics` | Prometheus text exposition, including when a poll fails |

Health checks return HTTP 200 for a pass and 503 for a failed check, including
startup or stale data. A fresh snapshot returns 404 for an unknown individual
Log unless that ID is required. A running Log passes on timely notifications
or during the first segment grace period. A stopped Log passes unless it is
requested or required to run. Pending and undefined states fail the check.
An empty fresh list passes when no IDs are required.

Use `python main.py --expect-running 1 --expect-running 3` to require Logs 1
and 3. This is an alerting policy only. Missing required Logs fail even when
discovery returns no Logs. The monitor never starts or stops recording.

### PowerShell 7

```powershell
$base = 'http://127.0.0.1:8080'
$health = Invoke-RestMethod "$base/health" -SkipHttpErrorCheck -StatusCodeVariable code -TimeoutSec 5 -ErrorAction Stop
$health.logs.PSObject.Properties.Value | Format-Table logId, state, ok, reason
if ($code -ne 200 -or $health.demo) { throw "Check Recorder status (HTTP $code). $($health.error)" }
```

### curl

```sh
curl --max-time 5 --fail-with-body http://127.0.0.1:8080/health/recorder
curl --max-time 5 --fail-with-body http://127.0.0.1:8080/health/logs/1
curl --max-time 5 --fail-with-body http://127.0.0.1:8080/metrics
```

### Prometheus

Add this job under `scrape_configs` for a local Prometheus instance.

```yaml
- job_name: myriad_logging
  scrape_interval: 15s
  static_configs:
    - targets: ['127.0.0.1:8080']
```

Use `up{job="myriad_logging"} == 0` for a failed scrape, `myriad_recorder_up == 0`
for lost or stale Recorder data, and `myriad_monitor_ok == 0` for overall failure.
Check `myriad_snapshot_age_seconds` after the first success. Filter by `log_id`
on `myriad_log_ok`, `myriad_log_running` and `myriad_log_segment_late`.
Per-Log samples are omitted while stale. Demo data is marked by
`myriad_monitor_demo 1` and `demo: true` in health responses.

## Docker Compose

Run commands from the folder containing compose.yaml. Use Docker Compose v2
with Linux containers. The first build downloads a Python 3.13 image and
Python packages. The build context excludes local environments and credentials.

### Choose a Recorder

Copy [.env.example](.env.example) to `.env` beside compose.yaml once. Use
`Copy-Item .env.example .env` in PowerShell or `cp .env.example .env` in Bash.
Edit the copy and keep it private. For a Recorder on the Docker host,
leave the server blank and replace the sample key with its read key.

```ini
MYRIADLOGGING_SERVER=
MYRIADLOGGING_READ_KEY='replace-with-the-read-key'
MYRIADLOGGING_PORT=8080
```

- An unset or empty server uses `http://host.docker.internal:9180`. Compose
  maps this name to the Docker host gateway. The Recorder must accept
  connections from the container. Inside the container, localhost is the
  monitor itself.
- For a different Recorder, set MYRIADLOGGING_SERVER to its HTTP or HTTPS
  origin without the API path, for example `http://RECORDER01:9180`.
- Use only the read key. Single-quote it in .env to keep dollar signs literal.
  Docker administrators can inspect container settings. Avoid sharing the
  resolved Compose output or your .env file.
- The port is the dashboard's port on this computer. The Recorder's port is
  part of the server address. Shell variables take precedence over .env.

### Start the monitor

```sh
docker compose up --build -d
docker compose ps -a
curl -sS http://127.0.0.1:8080/health/recorder
```

Adjust the curl port if needed. Run `docker compose down` to remove the
container and network.

The default stack always uses live data. A missing or blank
read key stops live startup. If the Recorder becomes unreachable the dashboard
reports stale data. Check for `demo: false` and `ok: true` on /health/recorder.

To have Compose reject a missing read key before starting the container, use
`docker compose -f compose.yaml -f compose.live.yaml up --build -d`.

Simulated Logs require an explicit override. Run
`docker compose -f compose.yaml -f compose.demo.yaml up --build -d`.
This clears both Recorder settings inside the container. Expect `demo: true`
and a successful Recorder check. Overall health returns 503 because the sample
includes a late Log. Docker checks that the local status endpoint responds
independently of Recorder connectivity or Log health.

The image runs as a non-root user. Compose publishes only on 127.0.0.1.
The container needs to listen on all its interfaces for port forwarding.
Do not use --container on a native installation, publish on a public
interface or attach untrusted containers to the same network. The dashboard
has no authentication.

### Apply configuration changes

Docker Desktop's **Restart** button and `docker compose restart` keep the
container's existing environment variables. After editing `.env`, run this
from the folder containing `compose.yaml` to recreate the live monitor.

```sh
docker compose up -d --force-recreate
```

If you started with a Compose override, include the same `-f` options before
`up`. If the old settings still apply, check whether your shell defines the
same variables. Shell values take precedence over `.env`.

Check [Recorder health](http://127.0.0.1:8080/health/recorder) using your
configured port. A rejected read key produces an HTTP 401 error from the
Recorder. Restore the correct key and repeat the command above.

### Independent container test

Run `docker build --target test --no-cache .` to execute the offline unit tests
in a separate build stage. The final runtime stage excludes the tests.
To verify host access, start the demo and use the curl commands above.
