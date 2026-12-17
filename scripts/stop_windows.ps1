<#
.SYNOPSIS
    Stop and remove the FinAlly container (Windows PowerShell). Idempotent.
    The finally-data volume is kept, so portfolio data persists.
    To wipe data as well: docker volume rm finally-data
#>

$Container = 'finally'

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Error 'docker is not installed or not on PATH.'
    exit 1
}

docker container inspect $Container *> $null
if ($LASTEXITCODE -eq 0) {
    docker rm -f $Container | Out-Null
    Write-Host "FinAlly stopped (data kept in the 'finally-data' volume)."
} else {
    Write-Host 'FinAlly is not running.'
}
