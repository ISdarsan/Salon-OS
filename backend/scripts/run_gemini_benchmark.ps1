<#
.SYNOPSIS
  Runs the Gemini benchmark (Inventory and Quality agents, synthetic data, throwaway local database).

.DESCRIPTION
  Run this yourself in a terminal; it asks for the API key with a hidden prompt.

  Key handling:
    * Read-Host -AsSecureString: nothing is echoed, and the prompt is not stored in PowerShell history.
    * The key lives only in this process' environment (and so in the pytest child) and is removed again in `finally`.
      Variables that existed before are restored to their previous values.
    * It is never written to a file, never passed on a command line, never printed. The report holds counts, timings,
      error codes and the model name only.

  Safety settings applied for this process only:
    LLM_EXTERNAL_ENABLED=true               (hosted inference allowed for this run only)
    LLM_ALLOW_CUSTOMER_DATA_EXTERNAL=false  (customer and personal data can never go to Gemini)
    LLM_PRIMARY_PROVIDER=ollama, no fallback, and ONLY inventory and quality routed to gemini
  It does not create or modify any .env file and does not run migrations.

.PARAMETER Model
  Gemini model id. Default gemini-3.8-flash; the test confirms it exists on the account before any inference request.

.PARAMETER Reps
  Runs per agent (default 5).

.PARAMETER PauseSeconds
  Pause between runs, to stay under free-tier rate limits (default 4).

.PARAMETER ReportPath
  Where to write the JSON report (default: %TEMP%\salonos_gemini_benchmark.json). Contains no key.

.PARAMETER OfflineCheck
  Makes NO Gemini request: uses a dummy key and runs only the safety-guard tests (routing and privacy checks).

.EXAMPLE
  cd D:\SalonOS\backend
  .\scripts\run_gemini_benchmark.ps1
#>
[CmdletBinding()]
param(
    [string]$Model = 'gemini-3.8-flash',
    [ValidateRange(1, 20)][int]$Reps = 5,
    [ValidateRange(0, 120)][double]$PauseSeconds = 4,
    [string]$ReportPath = (Join-Path ([System.IO.Path]::GetTempPath()) 'salonos_gemini_benchmark.json'),
    [switch]$OfflineCheck
)

$ErrorActionPreference = 'Stop'
$backend = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    Write-Error "Backend virtualenv not found at $python"
    exit 2
}
if ($Model -notmatch '^[A-Za-z0-9._-]{3,80}$') {
    Write-Error 'The model id may only contain letters, digits, dot, dash and underscore.'
    exit 2
}

# Every variable this script sets: remembered first, restored (or removed) in `finally`.
$managed = @(
    'GEMINI_API_KEY', 'GEMINI_MODEL', 'GEMINI_QUALITY_MODEL', 'LLM_EXTERNAL_ENABLED',
    'LLM_ALLOW_CUSTOMER_DATA_EXTERNAL', 'LLM_PRIMARY_PROVIDER', 'LLM_FALLBACK_PROVIDERS', 'LLM_AGENT_ROUTES',
    'REQUIRE_DB_TESTS', 'RUN_LIVE_GEMINI', 'GEMINI_BENCH_REPS', 'GEMINI_BENCH_PAUSE_S', 'GEMINI_BENCH_REPORT',
    'PYTHONUTF8'
)
$saved = @{}
foreach ($name in $managed) { $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }

# ---- the key: hidden prompt, in memory only -------------------------------------------------------------------
$plain = $null
if ($OfflineCheck) {
    $plain = 'offline-check-not-a-real-key'   # a placeholder so the routing guards can be exercised; no request is made
}
else {
    try {
        $secure = Read-Host -Prompt 'Gemini API key (input is hidden)' -AsSecureString
    }
    catch {
        Write-Host 'No key was entered (the prompt is not available here). Run this script in your own terminal.'
        exit 2
    }
    if ($null -eq $secure -or $secure.Length -eq 0) {
        Write-Host 'No key was entered. Nothing was run.'
        exit 2
    }
    $plain = [System.Net.NetworkCredential]::new('', $secure).Password
    $secure.Dispose()
    if ($plain -match '\s' -or $plain.Length -lt 20) {
        $plain = $null
        Write-Host 'That does not look like an API key (spaces or too short). Nothing was run.'
        exit 2
    }
}

$exitCode = 1
Push-Location $backend
try {
    $env:GEMINI_API_KEY = $plain
    $plain = $null
    $env:GEMINI_MODEL = $Model
    $env:GEMINI_QUALITY_MODEL = ''
    $env:LLM_EXTERNAL_ENABLED = 'true'
    $env:LLM_ALLOW_CUSTOMER_DATA_EXTERNAL = 'false'
    $env:LLM_PRIMARY_PROVIDER = 'ollama'
    $env:LLM_FALLBACK_PROVIDERS = ''
    $env:LLM_AGENT_ROUTES = '{"inventory":{"provider":"gemini"},"quality":{"provider":"gemini"}}'
    $env:REQUIRE_DB_TESTS = '1'
    $env:RUN_LIVE_GEMINI = '1'
    $env:GEMINI_BENCH_REPS = "$Reps"
    $env:GEMINI_BENCH_PAUSE_S = "$PauseSeconds"
    $env:GEMINI_BENCH_REPORT = $ReportPath
    $env:PYTHONUTF8 = '1'

    $pytestArgs = @('-m', 'pytest', 'tests/live/test_gemini_benchmark.py', '-q', '-s', '--tb=short', '-p', 'no:cacheprovider')
    if ($OfflineCheck) {
        # the safety-guard tests only: nothing here can reach the network
        $pytestArgs += @('-k', 'guards')
        Write-Host 'OFFLINE CHECK: no Gemini request will be made.'
    }
    else {
        Write-Host "Model: $Model | runs per agent: $Reps | external inference: ON for this process only | customer data external: OFF"
    }
    & $python @pytestArgs
    $exitCode = $LASTEXITCODE
}
finally {
    foreach ($name in $managed) {
        [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process')   # $null removes the variable
    }
    Pop-Location
    $leftover = [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'Process')
    if ($leftover -and $leftover -ne $saved['GEMINI_API_KEY']) {
        Write-Warning 'The key is still in this process environment. Close this terminal.'
    }
    else {
        Write-Host 'External inference is off again and the key has been removed from this process.'
    }
}
if (-not $OfflineCheck -and (Test-Path -LiteralPath $ReportPath)) {
    Write-Host "Report: $ReportPath (counts and timings only)"
}
exit $exitCode
