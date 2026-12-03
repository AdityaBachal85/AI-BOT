# Runs the chat app on Windows WITHOUT Docker.
#   The Ollama app (installed from ollama.com) runs the AI models.
#   Open WebUI (the chat screen) runs as a normal Python program, installed by uv.
#
# Start (also re-applies the DBOT theme and syncs company-docs\ every time):
#   powershell -ExecutionPolicy Bypass -File start-windows.ps1
# Stop: close the window titled "DBOT AI server".
#
# Settings come from .env, the same file the Docker setup uses.
# Users, chats and documents are kept in the "data" folder next to this script.

param(
    [switch]$NoSetup   # start only; skip creating assistants and syncing documents
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$OpenWebUIVersion = "0.12.3"
$PythonVersion = "3.12"
# 127.0.0.1 rather than "localhost": Windows tries IPv6 first, and these servers listen on IPv4.
$Ollama = "http://127.0.0.1:11434"

function Fail($text) {
    Write-Host ""
    Write-Host "ERROR: $text" -ForegroundColor Red
    exit 1
}

# Local addresses must never go through a proxy (company laptops often have one set).
$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = $env:NO_PROXY

function Test-Url($url) {
    # curl.exe ships with Windows 10 and 11; --noproxy skips any system proxy.
    $curl = Join-Path $env:SystemRoot "System32\curl.exe"
    if (Test-Path $curl) {
        try {
            $code = & $curl -s -o NUL -w "%{http_code}" --noproxy "*" --max-time 5 $url
            return "$code" -eq "200"
        } catch {
            return $false
        }
    }
    try {
        $request = [System.Net.WebRequest]::Create($url)
        $request.Proxy = $null
        $request.Timeout = 5000
        $response = $request.GetResponse()
        $ok = [int]$response.StatusCode -eq 200
        $response.Close()
        return $ok
    } catch {
        return $false
    }
}

# ---------------------------------------------------------------- 1. Settings from .env
if (-not (Test-Path ".env")) {
    Fail ".env not found. Run:  copy .env.example .env   then fill it in (README, step 3)."
}
$cfg = @{}
foreach ($line in Get-Content ".env") {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#")) { continue }
    $i = $t.IndexOf("=")
    if ($i -lt 1) { continue }
    $key = $t.Substring(0, $i).Trim()
    $value = $t.Substring($i + 1).Trim()
    if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    $cfg[$key] = $value
}
function Setting($name, $default) {
    if ($cfg.ContainsKey($name) -and $cfg[$name] -ne "") { return $cfg[$name] }
    return $default
}
foreach ($required in "ADMIN_EMAIL", "ADMIN_PASSWORD", "WEBUI_SECRET_KEY") {
    if ((Setting $required "") -eq "") { Fail "$required is empty in .env. Open it with: notepad .env" }
}
$Port = Setting "PORT" "3000"
$Local = "http://127.0.0.1:$Port"
$Url = "http://localhost:$Port"

# ---------------------------------------------------------------- 2. Ollama app
Write-Host "Checking the Ollama app ..."
if (-not (Test-Url "$Ollama/api/version")) {
    Fail "The Ollama app is not running. Open 'Ollama' from the Start menu (a llama icon appears near the clock), then run this again."
}

# ---------------------------------------------------------------- 3. uv (installs Python and Open WebUI)
$uvDir = Join-Path $env:USERPROFILE ".local\bin"
if (Test-Path (Join-Path $uvDir "uv.exe")) { $env:Path = "$uvDir;$env:Path" }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installing uv, the tool that installs Python and Open WebUI (one time) ..."
    powershell -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$uvDir;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Fail "uv could not be installed. Send a screenshot of this window to the person helping you."
    }
}

# ---------------------------------------------------------------- 4. Open WebUI settings (same as docker-compose.yml)
$Data = Join-Path $PSScriptRoot "data"
$Static = Join-Path $Data "static"
New-Item -ItemType Directory -Force -Path $Static | Out-Null

$env:DATA_DIR = $Data
$env:STATIC_DIR = $Static
$env:WEBUI_NAME = Setting "BOT_NAME" "Company AI"
$env:WEBUI_SECRET_KEY = Setting "WEBUI_SECRET_KEY" ""
$env:WEBUI_ADMIN_NAME = Setting "ADMIN_NAME" "Admin"
$env:WEBUI_ADMIN_EMAIL = Setting "ADMIN_EMAIL" ""
$env:WEBUI_ADMIN_PASSWORD = Setting "ADMIN_PASSWORD" ""
$env:ENABLE_SIGNUP = "true"
$env:DEFAULT_USER_ROLE = "pending"
$env:OLLAMA_BASE_URL = $Ollama
$env:ENABLE_OPENAI_API = "false"
$env:RAG_EMBEDDING_ENGINE = "ollama"
$env:RAG_EMBEDDING_MODEL = Setting "EMBEDDING_MODEL" "embeddinggemma"
$env:RAG_TOP_K = "5"
$env:ENABLE_MEMORIES = "true"
$env:ENABLE_MEMORY_BACKGROUND_REVIEW = "true"
$env:OFFLINE_MODE = "true"
$env:ENABLE_COMMUNITY_SHARING = "false"
$env:ANONYMIZED_TELEMETRY = "false"
$env:DO_NOT_TRACK = "true"
$env:SCARF_NO_ANALYTICS = "true"
$env:PYTHONIOENCODING = "utf-8"

# ---------------------------------------------------------------- 5. Start Open WebUI in its own window
if (Test-Url "$Local/health") {
    Write-Host "The chat app is already running at $Url"
    Write-Host "(If that is the old Docker version, stop it first: quit Docker Desktop, then run this again.)"
} else {
    Write-Host "Starting the chat app in a new window titled 'DBOT AI server' (keep it open) ..."
    $serve = "title DBOT AI server && uvx --python $PythonVersion open-webui@$OpenWebUIVersion serve --port $Port"
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", $serve -WindowStyle Minimized | Out-Null

    Write-Host "Waiting for it to be ready. The FIRST start downloads Open WebUI (about 1-2 GB)"
    Write-Host "and can take 10-20 minutes. Later starts take about a minute."
    $started = Get-Date
    $reported = 0
    while (-not (Test-Url "$Local/health")) {
        Start-Sleep -Seconds 5
        $minutes = [math]::Floor(((Get-Date) - $started).TotalMinutes)
        if ($minutes -ge 40) {
            Fail "The chat app did not start within 40 minutes. Open the 'DBOT AI server' window (taskbar) and send a screenshot of it."
        }
        if ($minutes -gt $reported) {
            $reported = $minutes
            Write-Host "  still starting ... $minutes min"
        }
    }
    Write-Host "The chat app is running."
}

# ---------------------------------------------------------------- 6. DBOT theme
# Open WebUI resets its static folder at every start, so the theme is copied in afterwards.
Copy-Item (Join-Path $PSScriptRoot "theme\custom.css") (Join-Path $Static "custom.css") -Force
$brand = Join-Path $Static "brand"
New-Item -ItemType Directory -Force -Path $brand | Out-Null
Copy-Item (Join-Path $PSScriptRoot "theme\*.png") $brand -Force
Write-Host "DBOT theme applied."

# ---------------------------------------------------------------- 7. Assistants and documents
if (-not $NoSetup) {
    $env:WEBUI_URL = $Local
    $env:PUBLIC_URL = $Url
    $env:KIT_DIR = $PSScriptRoot
    $env:COMPANY_NAME = Setting "COMPANY_NAME" "our company"
    $env:ADMIN_EMAIL = Setting "ADMIN_EMAIL" ""
    $env:ADMIN_PASSWORD = Setting "ADMIN_PASSWORD" ""
    $env:CHAT_MODEL = Setting "CHAT_MODEL" "gemma4:e4b"
    $env:EMBEDDING_MODEL = Setting "EMBEDDING_MODEL" "embeddinggemma"
    $env:EXTRA_MODELS = Setting "EXTRA_MODELS" ""
    $env:CONTEXT_LENGTH = Setting "CONTEXT_LENGTH" "8192"
    $env:DEFAULT_ASSISTANT = Setting "DEFAULT_ASSISTANT" "auto"
    uv run --no-project --python $PythonVersion (Join-Path $PSScriptRoot "setup\setup.py")
    if ($LASTEXITCODE -eq 2) {
        Write-Host "Some documents could not be read (see above). Everything else is ready." -ForegroundColor Yellow
    } elseif ($LASTEXITCODE -ne 0) {
        Fail "Setup did not finish (see the message above)."
    }
}

Write-Host ""
Write-Host "Ready: $Url  (press Ctrl+F5 in the browser if the colours look old)" -ForegroundColor Green
Start-Process $Url
