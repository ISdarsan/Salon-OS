<#
.SYNOPSIS
  Launches the app against a throwaway LOCAL stack (synthetic data only) and opens a signed-in browser.

.DESCRIPTION
  Builds the frontend, starts scripts/live_stack.py, opens a browser signed in as a synthetic person, and shuts the stack down
  when that browser window is closed. It always serves the current build of the app (the Signature design).

  Nothing here touches a hosted system, a real database or any secret.

.PARAMETER Person
  Synthetic person to sign in as: owner, manager_a1, desk_staff, hr_staff, accountant_staff, customer_login ...

.PARAMETER Path
  First page to open.

.PARAMETER Seed
  Also run the reports browser spec once so the dashboard shows real (synthetic) figures. Writes synthetic rows
  into the throwaway local database only.

.EXAMPLE
  .\scripts\preview-local.ps1
  .\scripts\preview-local.ps1 -Seed
  .\scripts\preview-local.ps1 -Person customer_login -Path /customer
#>
param(
  [string]$Person = 'owner',
  [string]$Path = '/owner',
  [switch]$Seed
)

$ErrorActionPreference = 'Continue' # native tools write progress to stderr; failures are checked explicitly below
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Backend virtual environment not found at $py. Set it up first (see docs/development)." }

$dir = Join-Path $env:TEMP 'salonos-preview'
New-Item -ItemType Directory -Force $dir | Out-Null
$state = Join-Path $dir 'state.json'
Remove-Item "$state*" -Force -ErrorAction SilentlyContinue
$log = Join-Path $dir 'stack.log'
Remove-Item $log, "$log.err" -Force -ErrorAction SilentlyContinue

Write-Output 'Starting the local preview stack (first start takes a minute or two)...'
$stack = Start-Process -FilePath $py -ArgumentList @('scripts\live_stack.py', '--state', $state) `
  -WorkingDirectory $repo -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru -WindowStyle Hidden

function Stop-PreviewStack {
  New-Item "$state.stop" -ItemType File -Force | Out-Null
  Start-Sleep -Seconds 8
  & taskkill /PID $stack.Id /T /F 2>&1 | Out-Null
  Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -match 'vite preview|salonos-live-pg' } |
    ForEach-Object { & taskkill /PID $_.ProcessId /T /F 2>&1 | Out-Null }
}

try {
  $ready = $false
  for ($i = 0; $i -lt 240; $i++) {
    if ((Test-Path $log) -and (Select-String -Path $log -Pattern 'READY' -Quiet -ErrorAction SilentlyContinue)) { $ready = $true; break }
    if ($stack.HasExited) { break }
    Start-Sleep -Seconds 2
  }
  if (-not $ready) {
    Get-Content $log, "$log.err" -ErrorAction SilentlyContinue | Select-Object -Last 30
    throw 'The preview stack did not become ready.'
  }

  # The stack reports READY before the web server is necessarily accepting connections; wait until the site answers.
  $web = (Get-Content $state -Raw | ConvertFrom-Json).web
  $up = $false
  for ($i = 0; $i -lt 60; $i++) {
    try { if ((Invoke-WebRequest -Uri $web -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { $up = $true; break } } catch { Start-Sleep -Seconds 2 }
  }
  if (-not $up) { throw "The preview site did not answer at $web." }

  if ($Seed) {
    Write-Output 'Seeding synthetic figures (reports spec)...'
    $env:LIVE_STATE = $state
    Push-Location (Join-Path $repo 'frontend')
    npx playwright test -c playwright.live.config.ts --project=desktop reports.spec.ts 2>&1 | Select-Object -Last 3
    Pop-Location
    Remove-Item Env:LIVE_STATE -ErrorAction SilentlyContinue
  }

  Write-Output "Preview ready. Opening as '$Person' at $Path . Close the browser window to stop the stack."
  node (Join-Path $PSScriptRoot 'preview_open.cjs') $state $Person $Path
}
finally {
  Write-Output 'Stopping the preview stack...'
  Stop-PreviewStack
  # Generated test output must not be left in the working tree.
  Remove-Item (Join-Path $repo 'frontend\test-results-live') -Recurse -Force -ErrorAction SilentlyContinue
}
