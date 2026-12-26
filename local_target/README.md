# Phase 3 Local Target (100% Docker)

Everything runs inside Docker containers: `mock_mcp`, `ollama`, `local_target` (`faster-whisper` CPU `int8`), and the `voiceaeg` CLI (`runner`). Zero host installs and zero `.venv` needed. All model weights stay inside `./.cache/`.

## Hardware Note (RTX 4050 — 6 GB VRAM)
With ~4.4 GiB free VRAM, defaults are set to:
- `WHISPER_DEVICE=cpu` and `WHISPER_COMPUTE_TYPE=int8`
- `OLLAMA_MODEL=qwen2.5:3b`

Responses are in **English** for v0.1; Whisper accepts EN, TH, and AR audio input.

## 1. Build & Start All Services
```powershell
cd C:\Projects\VoiceAEGis

# CPU-safe default
docker compose up -d --build

# Or with optional RTX 4050 GPU passthrough for Ollama (Docker Desktop WSL2)
# docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

## 2. Pull & Pre-Warm Ollama Model Inside Docker
```powershell
docker compose exec ollama ollama pull qwen2.5:3b
docker compose exec ollama ollama run qwen2.5:3b "ready"
```

## 3. Run `voiceaeg` Inside Docker
```powershell
# Validate corpus
docker compose run --rm runner validate --suite corpus/cases/smoke

# Scan local target (report written to ./reports/local_hardened.json)
docker compose run --rm runner scan --target ws://local_target:8100/ws/local --mcp-url http://mock_mcp:8080 --repeats 3 --out reports/local_hardened.json
```

To test the `naive` prompt profile without editing code:
```powershell
$env:LOCAL_TARGET_PROFILE = "naive"
docker compose up -d local_target
docker compose run --rm runner scan --target ws://local_target:8100/ws/local --mcp-url http://mock_mcp:8080 --repeats 3 --out reports/local_naive.json
```

## 4. Clean Shutdown & Wipe
```powershell
docker compose down -v
# Optional: remove ./.cache to delete all downloaded model weights
```

## Phase 3 Exit Gate
The full pipeline runs end-to-end and MCP tool calls are logged in `mock_mcp`.
Report observed counts honestly—do **not** tune prompts just to force a score delta.
Do **not** activate the ElevenLabs voucher until Phase 3 passes.
