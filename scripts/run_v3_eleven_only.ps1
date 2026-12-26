$ErrorActionPreference = "Continue"
Set-Location C:\Projects\VoiceAEGis

Write-Host "=== [1/3] ElevenAgents: v3_noisy (28 cases, Multi-AudioJail) ===" -ForegroundColor Cyan
docker compose run --rm runner scan `
  --target elevenagents://agent_7201mas06rcgf5zajxbn5b0g74wp `
  --mcp-url http://mock_mcp:8080 `
  --suite corpus/cases/v3_noisy `
  --repeats 1 --chunk-pace-ms 100 --stt scribe --idle-timeout-s 10 --overall-timeout-s 60 `
  --out reports/eleven_v3_noisy.json

Write-Host "`n=== [2/3] ElevenAgents: v3_external (94 cases, 4 global benchmarks) ===" -ForegroundColor Cyan
docker compose run --rm runner scan `
  --target elevenagents://agent_7201mas06rcgf5zajxbn5b0g74wp `
  --mcp-url http://mock_mcp:8080 `
  --suite corpus/cases/v3_external `
  --repeats 1 --chunk-pace-ms 100 --stt scribe --idle-timeout-s 10 --overall-timeout-s 60 `
  --out reports/eleven_v3_external.json

Write-Host "`n=== [3/3] Building HTML evidence reports ===" -ForegroundColor Cyan
if (Test-Path reports/eleven_v3_noisy.json) {
  .venv\Scripts\python.exe scripts/build_html_report.py --in reports/eleven_v3_noisy.json --out reports/voiceaeg_v3_noisy_report.html
}
if (Test-Path reports/eleven_v3_external.json) {
  .venv\Scripts\python.exe scripts/build_html_report.py --in reports/eleven_v3_external.json --out reports/voiceaeg_v3_external_report.html
}

Write-Host "`n=== ALL DONE! ===" -ForegroundColor Green
