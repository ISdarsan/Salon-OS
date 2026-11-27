# One command for the local test stack:  .\scripts\dev.ps1 start | reset | stop | status
# Uses the backend virtual environment. See scripts/dev_stack.py for what runs and what it refuses to do.
param([Parameter(Mandatory = $true)][ValidateSet('start', 'reset', 'stop', 'status')][string]$Command)
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Write-Error "Backend virtual environment not found at $python. Create it first (see docs/master/TEST_GUIDE.md)."; exit 1 }
& $python (Join-Path $PSScriptRoot 'dev_stack.py') $Command
exit $LASTEXITCODE
