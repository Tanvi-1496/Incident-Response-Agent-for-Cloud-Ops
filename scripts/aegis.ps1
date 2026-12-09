<#
.SYNOPSIS
  AEGIS helper for Windows PowerShell 5.1+ / PowerShell 7.

.EXAMPLE
  .\scripts\aegis.ps1 init            # create .env with random secrets
  .\scripts\aegis.ps1 up lite         # core only: API, worker, Warden, UI, Postgres, Redis, Qdrant (~1.5 GB RAM)
  .\scripts\aegis.ps1 up demo         # + observability + Meridian demo system (~3.3 GB RAM)
  .\scripts\aegis.ps1 up full         # + Sentinel anomaly detection + MLflow (~4.1 GB RAM)
  .\scripts\aegis.ps1 status
  .\scripts\aegis.ps1 logs api
  .\scripts\aegis.ps1 demo inject inventory db_pool_leak   # demo fault (local simulation)
  .\scripts\aegis.ps1 demo reset                           # clear all demo faults
  .\scripts\aegis.ps1 down            # stop (keeps data)
  .\scripts\aegis.ps1 reset           # stop and DELETE all local data volumes (asks first)
#>
[CmdletBinding()]
param(
  [Parameter(Position = 0)][ValidateSet("init", "up", "down", "reset", "status", "logs", "build", "demo", "test", "help")]
  [string]$Command = "help",
  [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function New-Secret([int]$Bytes = 32) {
  $b = New-Object byte[] $Bytes
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  return ([Convert]::ToBase64String($b) -replace '[+/=]', '')
}

function Assert-Docker {
  if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is not installed or not on PATH. Install Docker Desktop (WSL 2 backend)." }
  docker info *> $null
  if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running. Start it and try again." }
}

function Get-Profiles([string]$Preset) {
  switch ($Preset) {
    "lite" { return @() }
    "demo" { return @("--profile", "obs", "--profile", "demo") }
    "full" { return @("--profile", "obs", "--profile", "demo", "--profile", "ml") }
    default { throw "Unknown preset '$Preset'. Use lite, demo or full." }
  }
}

switch ($Command) {
  "init" {
    if (Test-Path .env) { Write-Host ".env already exists - leaving it unchanged." -ForegroundColor Yellow; break }
    $content = Get-Content .env.example -Raw
    $map = @{
      "AEGIS_JWT_SECRET="              = "AEGIS_JWT_SECRET=$(New-Secret 48)"
      "AEGIS_ALERT_WEBHOOK_SECRET="    = "AEGIS_ALERT_WEBHOOK_SECRET=$(New-Secret)"
      "AEGIS_WARDEN_TOKEN="            = "AEGIS_WARDEN_TOKEN=$(New-Secret)"
      "MERIDIAN_ADMIN_TOKEN="          = "MERIDIAN_ADMIN_TOKEN=$(New-Secret)"
      "GRAFANA_ADMIN_PASSWORD="        = "GRAFANA_ADMIN_PASSWORD=$(New-Secret 18)"
      "AEGIS_BOOTSTRAP_ADMIN_PASSWORD=" = "AEGIS_BOOTSTRAP_ADMIN_PASSWORD=$(New-Secret 18)"
    }
    foreach ($k in $map.Keys) { $content = $content -replace "(?m)^$([regex]::Escape($k))\s*$", $map[$k] }
    # Write UTF-8 without BOM and with LF endings so Docker Compose parses it identically everywhere.
    [System.IO.File]::WriteAllText((Join-Path $Root ".env"), ($content -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding $false))
    $pw = (Select-String -Path .env -Pattern '^AEGIS_BOOTSTRAP_ADMIN_PASSWORD=(.*)$').Matches[0].Groups[1].Value
    Write-Host "Created .env with random secrets." -ForegroundColor Green
    Write-Host "Demo users: admin / approver / responder / viewer   password: $pw"
    Write-Host "Add GEMINI_API_KEY to .env and set AEGIS_LLM_PROVIDER=gemini to use Gemini."
  }
  "up" {
    Assert-Docker
    if (-not (Test-Path .env)) { & $PSCommandPath init }
    $preset = if ($Rest) { $Rest[0] } else { "demo" }
    $profiles = Get-Profiles $preset
    docker compose @profiles up -d --build
    if ($LASTEXITCODE -ne 0) { throw "docker compose up failed" }
    Write-Host ""
    Write-Host "AEGIS UI        http://localhost:8080" -ForegroundColor Green
    Write-Host "API docs        http://localhost:8000/api/docs"
    if ($preset -ne "lite") {
      Write-Host "Grafana         http://localhost:3000"
      Write-Host "Prometheus      http://localhost:9090"
      Write-Host "Jaeger          http://localhost:16686"
    }
  }
  "down" { Assert-Docker; docker compose --profile obs --profile demo --profile ml down }
  "reset" {
    Assert-Docker
    $answer = Read-Host "This deletes ALL local AEGIS data volumes (incidents, metrics, logs). Type 'delete' to continue"
    if ($answer -ne "delete") { Write-Host "Cancelled."; break }
    docker compose --profile obs --profile demo --profile ml down -v
  }
  "status" { Assert-Docker; docker compose --profile obs --profile demo --profile ml ps }
  "logs" { Assert-Docker; docker compose --profile obs --profile demo --profile ml logs -f --tail 200 @Rest }
  "build" { Assert-Docker; docker compose --profile obs --profile demo --profile ml build }
  "demo" {
    # Warden holds the Meridian admin token; faults are a labelled local simulation.
    Assert-Docker
    docker compose exec warden aegis demo @Rest
  }
  "test" {
    Push-Location backend; try { uv run pytest -q } finally { Pop-Location }
    Push-Location frontend; try { pnpm test } finally { Pop-Location }
  }
  default { Get-Help $PSCommandPath -Detailed }
}
