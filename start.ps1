$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = Join-Path $projectDir '.venv\Scripts\python.exe'
$databasePath = Join-Path $projectDir 'data\vietsub-flow.sqlite3'

if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Virtual environment is missing. Follow the installation section in README.md.'
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Warning 'FFmpeg is not on PATH; imageio-ffmpeg fallback will be checked by the application.'
}
if (-not (Get-Command yt-dlp -ErrorAction SilentlyContinue)) {
    Write-Host 'yt-dlp CLI is not on PATH; the Python package will be used.' -ForegroundColor DarkYellow
}
$browserCandidates = @(
    (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe')
    (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe')
    (Join-Path $env:LocalAppData 'Google\Chrome\Application\chrome.exe')
)
$browserPath = $browserCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $browserPath) {
    Write-Warning 'Chrome/Edge was not found. Generic yt-dlp sources still work, but browser fallback is unavailable.'
} else {
    Write-Host "Browser fallback: $browserPath" -ForegroundColor DarkGray
}
$dataDir = Split-Path -Parent $databasePath
if (-not (Test-Path -LiteralPath $dataDir)) {
    New-Item -ItemType Directory -Path $dataDir | Out-Null
}
try {
    $probePath = Join-Path $dataDir '.write-probe'
    [IO.File]::WriteAllText($probePath, 'ok')
    Remove-Item -LiteralPath $probePath
} catch {
    throw "Data directory is not writable: $dataDir"
}
Write-Host "SQLite: $databasePath" -ForegroundColor DarkGray
Write-Host 'Optional WhisperX, diarization and AI separation are loaded only when enabled.' -ForegroundColor DarkGray

Set-Location $projectDir
$env:REALTIME_SOURCE_CHUNK_SECONDS = '2.5'
$env:REALTIME_SOURCE_TIMEOUT_SECONDS = '10'
$env:REALTIME_SOURCE_FFMPEG_TIMEOUT_SECONDS = '14'
# Khi YouTube chặn URL media trực tiếp (HTTP 403), bắt audio công khai từ
# trình phát trong browser rồi chuyển sang Whisper. Không dùng cookie trình duyệt.
$env:YOUTUBE_BROWSER_FALLBACK = 'true'
$env:YOUTUBE_BROWSER_CAPTURE_RATE = '2.0'
$env:YOUTUBE_BROWSER_STALL_SECONDS = '45'
$env:ASR_CHUNK_SECONDS = '45'
$env:ASR_CHUNK_EXTRACT_TIMEOUT_SECONDS = '90'
$env:GOOGLE_REQUEST_INTERVAL_SECONDS = '1.25'
$env:GOOGLE_SAFE_BATCH_SIZE = '16'
$env:GOOGLE_TIMEOUT_SECONDS = '20'
$env:GOOGLE_BATCH_TIMEOUT_SECONDS = '30'
$env:GOOGLE_RATE_LIMIT_BACKOFF_SECONDS = '30'
$env:GOOGLE_RATE_LIMIT_MAX_RETRIES = '2'
$env:TRANSLATION_RATE_LIMIT_BACKOFF_SECONDS = '30'
if (-not $env:LOCAL_TRANSLATION_WARMUP) { $env:LOCAL_TRANSLATION_WARMUP = 'true' }
$serverArgs = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
if (Test-Path -LiteralPath (Join-Path $projectDir '.env')) { $serverArgs += @('--env-file', '.env') }
Write-Host 'VietSub Flow is running at http://127.0.0.1:8000' -ForegroundColor Green
& $pythonExe @serverArgs
