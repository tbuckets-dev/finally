<#
.SYNOPSIS
    Start FinAlly in Docker (Windows PowerShell). Idempotent: safe to run repeatedly.
.PARAMETER Build
    Force a rebuild of the image (and recreate the container).
.PARAMETER NoOpen
    Don't open the browser.
.PARAMETER Port
    Host port (default 8000).
.EXAMPLE
    .\scripts\start_windows.ps1 -Build
#>
param(
    [switch]$Build,
    [switch]$NoOpen,
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'

$Image = 'finally'
$Container = 'finally'
$Volume = 'finally-data'
$Url = "http://localhost:$Port"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Error 'docker is not installed or not on PATH.'
    exit 1
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error 'The Docker daemon is not running. Start Docker Desktop and try again.'
    exit 1
}

$EnvArgs = @()
if (Test-Path (Join-Path $Root '.env')) {
    $EnvArgs = @('--env-file', '.env')
} else {
    Write-Warning "No .env file found in $Root."
    Write-Warning 'The app will run, but AI chat needs OPENROUTER_API_KEY.'
    Write-Warning 'Copy .env.example to .env and add your key, or set LLM_MOCK=true for mock replies.'
}

# Build the image if it is missing or a rebuild was requested.
$Rebuilt = $false
docker image inspect $Image *> $null
if ($Build -or $LASTEXITCODE -ne 0) {
    Write-Host "Building image '$Image'..."
    docker build -t $Image .
    if ($LASTEXITCODE -ne 0) { Write-Error 'docker build failed.'; exit 1 }
    $Rebuilt = $true
}

$Running = docker ps -q --filter "name=^/$Container$"
if ($Running -and -not $Rebuilt) {
    Write-Host "FinAlly is already running at $Url"
} else {
    # Remove a stopped (or outdated) container so it is recreated with the current image and .env.
    docker container inspect $Container *> $null
    if ($LASTEXITCODE -eq 0) { docker rm -f $Container | Out-Null }

    Write-Host "Starting container '$Container'..."
    $RunArgs = @('run', '-d', '--name', $Container, '-p', "${Port}:8000", '-v', "${Volume}:/app/db") +
        $EnvArgs + @('-e', 'DB_PATH=/app/db/finally.db', '--restart', 'unless-stopped', $Image)
    docker @RunArgs | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Error 'docker run failed.'; exit 1 }

    Write-Host -NoNewline 'Waiting for the app to become healthy'
    $Healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $r = Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 2
            if ($r.StatusCode -eq 200) { $Healthy = $true; break }
        } catch { }
        Write-Host -NoNewline '.'
        Start-Sleep -Seconds 1
    }
    Write-Host ''
    if (-not $Healthy) {
        Write-Warning "The app did not answer on $Url/api/health within 30s. Check: docker logs $Container"
    }
}

Write-Host "FinAlly: $Url"

if (-not $NoOpen) {
    Start-Process $Url
}
