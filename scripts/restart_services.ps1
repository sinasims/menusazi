# Restarts the whole local dev stack: Redis, Celery worker, Celery beat, Django.
# Run from any directory: powershell -ExecutionPolicy Bypass -File scripts\restart_services.ps1
$ErrorActionPreference = 'Stop'
$wd = Split-Path -Parent $PSScriptRoot
$py = Join-Path $wd '.venv\Scripts\python.exe'
$redisDir = Join-Path $wd 'tools\redis'
$logs = Join-Path $wd 'logs'
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs -Force | Out-Null }

function Stop-Matching {
    param([string]$Pattern)
    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match $Pattern } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Get-RedisPing {
    # redis-cli writes to stderr when the server is down; don't let that
    # trip the script's global ErrorActionPreference.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try {
        $out = & (Join-Path $redisDir 'redis-cli.exe') -h 127.0.0.1 -p 6379 ping 2>$null
        return ($out | Out-String).Trim()
    } finally {
        $ErrorActionPreference = $previous
    }
}

Write-Host 'Stopping old worker / beat / runserver processes...'
Stop-Matching 'celery.*(worker|beat)'
Stop-Matching 'manage\.py runserver'
Start-Sleep -Seconds 2

# Redis is a lightweight local cache/broker — start only if it is not answering.
$ping = Get-RedisPing
if ($ping -ne 'PONG') {
    Write-Host 'Starting Redis...'
    Start-Process -FilePath (Join-Path $redisDir 'redis-server.exe') `
        -ArgumentList @('redis-dev.conf') -WorkingDirectory $redisDir -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs 'redis.out') `
        -RedirectStandardError (Join-Path $logs 'redis.err') | Out-Null
    Start-Sleep -Seconds 3
}
$ping = Get-RedisPing
if ($ping -ne 'PONG') { throw 'Redis did not start; see logs/redis.err' }

Write-Host 'Starting Celery worker (solo pool for Windows)...'
Start-Process -FilePath $py `
    -ArgumentList @('-m','celery','-A','config','worker','-l','info','--pool=solo') `
    -WorkingDirectory $wd -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $logs 'celery_worker.out') `
    -RedirectStandardError (Join-Path $logs 'celery_worker.err') | Out-Null

Write-Host 'Starting Celery beat...'
Start-Process -FilePath $py `
    -ArgumentList @('-m','celery','-A','config','beat','-l','info',
                    '--schedule','logs\celerybeat-schedule') `
    -WorkingDirectory $wd -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $logs 'celery_beat.out') `
    -RedirectStandardError (Join-Path $logs 'celery_beat.err') | Out-Null

Write-Host 'Starting Django servers on 8000 / 8001 / 8005...'
foreach ($port in 8000,8001,8005) {
    Start-Process -FilePath $py `
        -ArgumentList @('manage.py','runserver',"127.0.0.1:$port",'--noreload','--insecure') `
        -WorkingDirectory $wd -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "server$port.out") `
        -RedirectStandardError (Join-Path $logs "server$port.err") | Out-Null
}

Start-Sleep -Seconds 7
Write-Host ''
Write-Host '--- status ---'
Write-Host "Redis: $(Get-RedisPing)"
& $py -m celery -A config inspect ping 2>&1 | Select-Object -First 6
foreach ($port in 8000,8001,8005) {
    $code = & curl.exe -s -o NUL -w '%{http_code}' "http://127.0.0.1:$port/"
    Write-Host "Django $port / -> $code"
}
Write-Host ''
Write-Host 'Logs: logs\celery_worker.*, logs\celery_beat.*, logs\redis.*'
