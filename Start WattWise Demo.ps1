$ErrorActionPreference = 'Stop'

$repo = $PSScriptRoot
$backend = Join-Path $repo 'backend'
$frontend = Join-Path $repo 'frontend'
$logs = Join-Path $backend '.venv'
$dashboard = 'http://127.0.0.1:5173/dashboard'
$backendHealth = 'http://127.0.0.1:8100/api/v1/health/live'
$ollamaTags = 'http://127.0.0.1:11434/api/tags'

function Test-DemoUrl($Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Wait-DemoUrl($Url, $Service) {
    $deadline = (Get-Date).AddSeconds(45)
    do {
        if (Test-DemoUrl $Url) { return }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    throw "$Service did not respond. See the logs in $logs."
}

function Start-DemoService($Executable, $Arguments, $Directory, $Name) {
    Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $Directory -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logs "launcher-$Name.out.log") `
        -RedirectStandardError (Join-Path $logs "launcher-$Name.err.log")
}

try {
    if (!(Test-Path -LiteralPath $logs)) {
        throw 'WattWise local demo dependencies are missing. Keep the launcher in the WattWise checkout and set up the backend dependencies first.'
    }

    Write-Host 'Checking Ollama...'
    if (!(Test-DemoUrl $ollamaTags)) {
        $ollama = (Get-Command ollama.exe -ErrorAction SilentlyContinue).Source
        if (!$ollama) { $ollama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe' }
        if (!(Test-Path -LiteralPath $ollama)) { throw 'Ollama could not be found on this laptop.' }
        Start-DemoService $ollama 'serve' $repo 'ollama'
        Wait-DemoUrl $ollamaTags 'Ollama'
    }
    $models = Invoke-RestMethod -Uri $ollamaTags -TimeoutSec 5
    if ($models.models.name -notcontains 'qwen3.5:9b') {
        throw 'The local Qwen3.5 9B model is missing. Open Ollama and download qwen3.5:9b before demo day.'
    }

    Write-Host 'Checking the WattWise backend...'
    if (!(Test-DemoUrl $backendHealth)) {
        $python = Join-Path $backend '.venv\Scripts\python.exe'
        if (!(Test-Path -LiteralPath $python)) {
            $runtime = Get-AppxPackage '*CodexPrimaryRuntime*' -ErrorAction SilentlyContinue |
                Sort-Object Version -Descending | Select-Object -First 1
            if ($runtime) { $python = Join-Path $runtime.InstallLocation 'dependencies\python\python.exe' }
        }
        if (!(Test-Path -LiteralPath $python)) { throw 'The Python runtime for the demo could not be found.' }
        $env:PYTHONPATH = '.venv/deps;src'
        $env:WATTWISE_ENABLE_LOCAL_ASSISTANT = 'true'
        $env:WATTWISE_ENABLE_DEMO_API = 'true'
        Start-DemoService $python '-m uvicorn wattwise.main:create_app --factory --host 127.0.0.1 --port 8100' $backend 'backend'
        Wait-DemoUrl $backendHealth 'The WattWise backend'
    }

    Write-Host 'Checking the dashboard...'
    if (!(Test-DemoUrl $dashboard)) {
        $node = (Get-Command node.exe -ErrorAction SilentlyContinue).Source
        if (!$node) {
            $runtime = Get-AppxPackage '*CodexPrimaryRuntime*' -ErrorAction SilentlyContinue |
                Sort-Object Version -Descending | Select-Object -First 1
            if ($runtime) { $node = Join-Path $runtime.InstallLocation 'dependencies\node\bin\node.exe' }
        }
        if (!$node -or !(Test-Path -LiteralPath $node)) { throw 'Node.js could not be found on this laptop.' }
        if (!(Test-Path -LiteralPath (Join-Path $frontend 'node_modules\vite\bin\vite.js'))) {
            throw 'Install the frontend dependencies in this checkout before launching the demo.'
        }
        $env:VITE_ENABLE_LOCAL_ASSISTANT = 'true'
        $env:VITE_DATA_MODE = 'fixture'
        Start-DemoService $node 'node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort' $frontend 'dashboard'
        Wait-DemoUrl $dashboard 'The WattWise dashboard'
    }

    Write-Host 'Opening WattWise...'
    Start-Process $dashboard
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
