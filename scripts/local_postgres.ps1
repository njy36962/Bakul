param(
    [ValidateSet('start', 'stop', 'status')][string]$Action = 'status',
    [string]$Bin = 'C:/Program Files/PostgreSQL/18/bin'
)
$ErrorActionPreference = 'Stop'
$workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$cluster = Join-Path $workspace 'data/postgres'
$log = Join-Path $workspace 'data/postgres-server.log'
$passwordFile = Join-Path $workspace '.cache/postgres-init-password.txt'
if (-not (Test-Path (Join-Path $Bin 'pg_ctl.exe'))) { throw "PostgreSQL binaries not found: $Bin" }
if ($Action -eq 'start') {
    New-Item -ItemType Directory -Force (Join-Path $workspace 'data'),(Join-Path $workspace '.cache') | Out-Null
    if (-not (Test-Path (Join-Path $cluster 'PG_VERSION'))) {
        [IO.File]::WriteAllText($passwordFile, "bakul_local`n")
        try {
            & (Join-Path $Bin 'initdb.exe') -D $cluster -U bakul --auth=scram-sha-256 --encoding=UTF8 --locale=C --pwfile=$passwordFile
            if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
        } finally {
            if (Test-Path $passwordFile) { Remove-Item -LiteralPath $passwordFile }
        }
    }
    & (Join-Path $Bin 'pg_ctl.exe') -D $cluster status *> $null
    if ($LASTEXITCODE -eq 0) { Write-Output 'Project PostgreSQL is already running'; exit 0 }
    $arguments = @('-D', ('"' + $cluster + '"'), '-l', ('"' + $log + '"'), '-o', '"-p 55432 -h 127.0.0.1"', '-w', 'start')
    $process = Start-Process -FilePath (Join-Path $Bin 'pg_ctl.exe') -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workspace 'data/pg-start.stdout.log') -RedirectStandardError (Join-Path $workspace 'data/pg-start.stderr.log')
    # Wait for pg_ctl itself; Start-Process -Wait also waits for the server child.
    $process.WaitForExit()
    & (Join-Path $Bin 'pg_ctl.exe') -D $cluster status *> $null
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl start failed; see $log and data/pg-start.stderr.log" }
    $env:PGPASSWORD = 'bakul_local'
    try {
        $exists = & (Join-Path $Bin 'psql.exe') -h 127.0.0.1 -p 55432 -U bakul -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='bakul'"
        if ($LASTEXITCODE -ne 0) { throw 'Could not connect to project PostgreSQL' }
        if ($exists -ne '1') {
            & (Join-Path $Bin 'createdb.exe') -h 127.0.0.1 -p 55432 -U bakul bakul
            if ($LASTEXITCODE -ne 0) { throw 'createdb failed' }
        }
    } finally { Remove-Item Env:PGPASSWORD }
    Write-Output 'Bakul Bijak PostgreSQL ready at 127.0.0.1:55432/bakul'
} elseif ($Action -eq 'stop') {
    & (Join-Path $Bin 'pg_ctl.exe') -D $cluster -m fast -w stop
    exit $LASTEXITCODE
} else {
    & (Join-Path $Bin 'pg_ctl.exe') -D $cluster status
    exit $LASTEXITCODE
}
