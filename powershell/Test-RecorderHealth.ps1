#Requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8080,
    [int]$LogId
)

$ErrorActionPreference = 'Stop'
$uri = "http://127.0.0.1:$Port/health"
$single = $PSBoundParameters.ContainsKey('LogId')
if ($single) {
    $uri += "/logs/$LogId"
}

try {
    $health = Invoke-RestMethod -Uri $uri -SkipHttpErrorCheck -StatusCodeVariable code -TimeoutSec 5
    if ($code -notin 200, 503 -or $health.ok -isnot [bool] -or $health.demo -isnot [bool]) {
        Write-Output "No usable health result at $uri (HTTP $code)"
        exit 2
    }
    if ($health.demo) {
        Write-Output 'Simulated data. Connect the monitor to a live Recorder.'
        exit 2
    }
    if ($health.error) {
        Write-Output $health.error
    } elseif ($single) {
        $health | Format-Table logId, state, ok, reason
    } else {
        $health.logs.PSObject.Properties.Value | Format-Table logId, state, ok, reason
    }
    if ($code -eq 200 -and $health.ok) {
        exit 0
    }
    exit 1
} catch {
    Write-Output "Monitor check failed. $($_.Exception.Message)"
    exit 2
}
