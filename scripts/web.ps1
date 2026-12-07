param(
    [ValidateSet('install', 'dev', 'check', 'test', 'e2e', 'live', 'build', 'preview')]
    [string]$Action = 'dev'
)
$ErrorActionPreference = 'Stop'
$workspace = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
$node = if ($nodeCommand) { $nodeCommand.Source } else { 'C:/Program Files/nodejs/node.exe' }
if (-not (Test-Path -LiteralPath $node)) { throw 'Install Node 24 before running the web workspace.' }
$nodeBin = Split-Path -Parent $node
$pnpmEntry = Join-Path $workspace '.tools/pnpm-js/node_modules/pnpm/bin/pnpm.cjs'
$pnpmBin = Join-Path $workspace '.tools/pnpm-js/node_modules/.bin'
$env:PATH = "$nodeBin;$pnpmBin;" + $env:PATH
Push-Location -LiteralPath $workspace
try {
    if ($Action -eq 'install' -and -not (Test-Path -LiteralPath $pnpmEntry)) {
        $env:npm_config_cache = Join-Path $workspace '.cache/npm'
        & (Join-Path $nodeBin 'npm.cmd') install --prefix .tools/pnpm-js --no-audit --no-fund --ignore-scripts pnpm@10.34.9
        if ($LASTEXITCODE -ne 0) { throw 'Could not bootstrap project-local pnpm 10.34.9.' }
    }
    if (-not (Test-Path -LiteralPath $pnpmEntry)) {
        throw 'Run this helper with install first to bootstrap the project-local package manager.'
    }
    [string[]]$taskArguments = switch ($Action) {
        'install' { @('install', '--frozen-lockfile') }
        'e2e' { @('--filter', '@bakul-bijak/web', 'test:e2e') }
        'live' { @('--filter', '@bakul-bijak/web', 'test:live') }
        'preview' { @('--filter', '@bakul-bijak/web', 'preview', '--port', '4173') }
        default { @($Action) }
    }
    & $node $pnpmEntry @taskArguments
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
