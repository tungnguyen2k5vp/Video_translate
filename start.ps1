$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = Join-Path $projectDir '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Virtual environment is missing. Follow the installation section in README.md.'
}

Set-Location $projectDir
$env:REALTIME_SOURCE_CHUNK_SECONDS = '2.5'
$env:REALTIME_SOURCE_TIMEOUT_SECONDS = '10'
$env:REALTIME_SOURCE_FFMPEG_TIMEOUT_SECONDS = '14'
# Khi YouTube chặn URL media trực tiếp (HTTP 403), bắt audio công khai từ
# trình phát trong browser rồi chuyển sang Whisper. Không dùng cookie trình duyệt.
$env:YOUTUBE_BROWSER_FALLBACK = 'true'
$env:YOUTUBE_BROWSER_CAPTURE_RATE = '1.25'
Write-Host 'VietSub Flow is running at http://127.0.0.1:8000' -ForegroundColor Green
& $pythonExe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
