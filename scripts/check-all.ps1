# Runs every quality gate for SalonOS (same gates as CI). Windows PowerShell / PowerShell 7.
# Usage (from repo root, using an UPPERCASE drive letter such as D:\SalonOS):  ./scripts/check-all.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Step([string]$Name, [scriptblock]$Action) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit $LASTEXITCODE)" }
}

Push-Location $root
try { Invoke-Step 'Secret scan' { python scripts/check_secrets.py } } finally { Pop-Location }

Push-Location (Join-Path $root 'backend')
try {
    $py = '.\.venv\Scripts\python.exe'
    Invoke-Step 'Backend: ruff lint'   { & $py -m ruff check . }
    Invoke-Step 'Backend: ruff format' { & $py -m ruff format --check . }
    Invoke-Step 'Backend: mypy'        { & $py -m mypy }
    # Same as CI: a missing database is a failure (not a skip) and skipped tests are listed.
    $env:REQUIRE_DB_TESTS = '1'
    Invoke-Step 'Backend: pytest'      { & $py -m pytest -q -rs }
} finally { Pop-Location }

Push-Location (Join-Path $root 'frontend')
try {
    Invoke-Step 'Frontend: typecheck'    { npm run typecheck }
    Invoke-Step 'Frontend: lint'         { npm run lint }
    Invoke-Step 'Frontend: format check' { npm run format:check }
    Invoke-Step 'Frontend: tests'        { npm test }
    Invoke-Step 'Frontend: build'        { npm run build }
    Invoke-Step 'Frontend: browser tests' { npm run test:e2e }
    Invoke-Step 'Frontend: build contains no credentials' { python ../scripts/check_secrets.py --path dist }
} finally { Pop-Location }

Write-Host "`nAll checks passed." -ForegroundColor Green
