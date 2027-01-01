# Query the local dashboard with curl

Start the [monitor](../README.md) first. These commands read the local cache.
They use curl 7.76 or later. In Windows PowerShell call curl.exe explicitly.

```sh
curl -sS --max-time 5 --fail-with-body http://127.0.0.1:8080/health
curl -sS --max-time 5 --fail-with-body http://127.0.0.1:8080/health/recorder
curl -sS --max-time 5 --fail-with-body http://127.0.0.1:8080/health/logs/1
curl -sS --max-time 5 --fail-with-body http://127.0.0.1:8080/metrics
```

An HTTP failure returns curl exit code 22 and retains the response body.
Check the JSON demo flag before using the result for live alerts. Demo Log 1
passes and Log 5 is late, so overall health returns HTTP 503 in demo mode.
