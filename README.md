# Myriad Logging v7 API examples

## About Myriad Logging

**[Myriad Logging v7](http://broadrad.com/logging)** is broadcast recording and monitoring software from
**[Broadcast Radio Ltd](https://www.broadcastradio.com/)**. It records audio from soundcards and network streams
so broadcasters can monitor, review and replay their output.

Before using these examples with live Logs, install and configure **Myriad
Logging Recorder v7**. Set up the Logs you want to monitor, make sure the
Recorder Service is running and configure a read API key in Recorder Options.
You can try the dashboard with simulated Logs without installing Myriad Logging.

The examples use the Recorder's REST API over HTTP and JSON. You can run them
on the Recorder computer or a separate monitoring host without installing
Myriad libraries or connecting to the database.

## Monitoring dashboard

The dashboard shows all configured Logs, their recording state and when the
Recorder last received a segment notification. Times default to your browser's
local time. Select UTC if you monitor Recorders across time zones.

Running Logs show available metadata under their names. Expand a Log to see
its ID, recent messages and process statistics. The dashboard flags late
segments and distinguishes a requested stop from an unexpected one.

For automated monitoring, use the [health checks and Prometheus metrics](python/recorder-monitor/README.md#connect-a-monitoring-agent).
The examples only read Recorder data and cannot start or stop Logs.

## Start with simulated Logs

Clone this repository or extract the ZIP to a writable location. Choose either Docker Compose
or a local Python installation.

**Docker Compose**

Use a running Linux container engine with Docker Compose v2. No host Python
installation is needed.

```sh
cd python/recorder-monitor
docker compose -f compose.yaml -f compose.demo.yaml up --build
```

For normal use, copy [the settings template](python/recorder-monitor/.env.example)
to `.env` beside compose.yaml, set MYRIADLOGGING_READ_KEY, then run
`docker compose up --build -d`. The monitor connects to the Recorder on the
Docker host at port 9180 by default. Set MYRIADLOGGING_SERVER to select a
different Recorder. See the [Docker guide](python/recorder-monitor/README.md#docker-compose)
for port settings, tests and cleanup.

After editing `.env`, [recreate the monitor](python/recorder-monitor/README.md#apply-configuration-changes).
Docker Desktop's Restart button keeps the previous environment variables.

**Local Python**

Use Python 3.11 or later with
venv and pip. Setup downloads packages from your configured Python package
index. The dashboard itself uses local assets.

**Windows**

```powershell
cd python/recorder-monitor
python install.py
.\StartDemo.cmd
```

**Linux**

```sh
cd python/recorder-monitor
python3 install.py
.venv/bin/python main.py --demo
```

Open [the dashboard](http://127.0.0.1:8080). Select a Log name to inspect
recent messages and process counters. Backup feed demonstrates a late segment.
Press Ctrl+C to stop. Demo mode makes no Recorder requests.

## Connect your monitoring tools

1. Follow the [monitor guide](python/recorder-monitor/README.md) to supply a read
   key, choose a Recorder and configure which Logs must be running.
2. Keep the monitor running. Run local checks from a second terminal in the
   examples root. Only the monitor needs the Recorder key.
3. Use the Recorder's hosted Swagger to check compatibility with the service
   you have installed. See [the independent HTTP client](python/recorder-monitor/recorder.py)
   for the requests and data models.

| Example | What it does |
| --- | --- |
| [PowerShell 7](powershell/Test-RecorderHealth.ps1) | Checks all Logs or one Log and returns an exit code |
| [curl](curl/README.md) | Reads the health endpoints and metrics |
| [Prometheus](prometheus/prometheus.yml) | Scrapes the cached metrics from the same host |

```powershell
pwsh -File ./powershell/Test-RecorderHealth.ps1
pwsh -File ./powershell/Test-RecorderHealth.ps1 -LogId 1
```

The PowerShell check returns 0 for a live pass, 1 for a failed health check
and 2 for a missing or unusable result, including simulated data. Use
`-Port` if you changed the dashboard port.

The dashboard is read-only and local to this computer. It has no user
authentication. Keep the read key in the local environment or the ignored
`.env` file. Never share that file. Check Log messages and metadata for
usernames, source addresses and paths before sharing output or screenshots.

## Build the examples ZIP

Run `python scripts/PackageApiExamples.py` from the repository root with
Python 3.11 or later. The script writes `dist/myriad-logging-api-examples.zip`
using an explicit file list. It excludes local settings and virtual environments.

## Licence

The example code is available under the [MIT licence](LICENSE).
