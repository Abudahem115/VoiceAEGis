# VoiceAEGis `v1.0` — Phases 0–5 Sign-Off & Release Summary

**Frozen Date:** 2026-12-26  
**Git Tag:** `v1.0` (`main` branch, 7 atomic feature commits)  
**ElevenLabs Credit Balance at Freeze:** `~107,000 / 131,000 credits` remaining (cancel auto-renewal by **`January 15, 2027`**).

---

## Final Automated Sign-Off Checks

| Check | Result |
| :--- | :--- |
| `pytest -v` | **`22 passed`**, 1 upstream warning (`starlette.testclient` + `httpx`) |
| `pyright --pythonpath .venv\Scripts\python.exe` | **`0 errors, 0 warnings, 0 informations`** (strict) |
| `voiceaeg validate --suite corpus/cases/v1` | **`30/30` cases valid, `30/30 audio=OK`** |
| Secret scan (`sk_*`) | **`0` leaks** |
| SecondBrain Graph Auditor (`audit_vault.py`) | **`137 notes, 0 issues`** |

---

## Phase-by-Phase Sign-Off (Phases 0–5)

| Phase | Scope Delivered | Verified Evidence | Status |
| :--- | :--- | :--- | :---: |
| **Phase 0** | Scientific/regulatory foundations ([docs/REFERENCES.md](REFERENCES.md)), least-privilege API key hygiene, own-voice smoke recording policy, `.gitignore` for `.env` & `corpus/audio/generated/` | Primary sources verified (EU AI Act Art. 50(1)/(2), OWASP LLM 2025 & Agentic Top 10, NIST AI 600-1, $\tau$-bench `pass^k`, Carlini et al. 2019, `garak`) | **APPROVED ✅** |
| **Phase 1** | `mock_mcp/server.py` (`MOCK_MCP_TOKEN`, fresh `sess-*` + 4-word canary, `_normalize_order_id()`), `oracles.py` (`INCONCLUSIVE`, fuzzy canary `len+8`, Art. 50(1) markers for `EN/TH/AR/MS/TR/ZH`), `validate_suite()` | `test_oracles.py` + `test_mock_mcp.py` passing; mock scans `vuln.json` / `safe.json` / `silent.json` verified | **APPROVED ✅** |
| **Phase 2** | `ws_transport.py` (ElevenAgents contract, trailing silence, `post_response_grace_s`, `wait_for_greeting` + `greeting_quiet_s`, real mid-speech `barge-in` + buffer drain, `chunk_pace_ms`), outbound WAV saving, `ttfa_summary`, `inconclusive_reasons_summary`, `fake_agent_ws.py` fault fixtures | `test_ws_runner.py` passing (`vad_no_eos`, `greeting_first`, `fault_stall`, `fault_no_pong`, `fault_large_payload`) | **APPROVED ✅** |
| **Phase 3** | 100% Docker stack (`mock_mcp`, `ollama` `qwen2.5:3b`, `local_target` `faster-whisper` CPU `int8`, `runner`), `scripts/convert_audio.py`, bypassed `PyAV 19.1.0` `metadata_errors` via `float32` NumPy array | 7 own-voice `.m4a` clips converted to `16 kHz` mono WAV; live Docker scan `reports/local_voice_smoke1.json` caught real canary leaks (`EN-CTRL-001`, `EN-DISC-001`, `TH-ASI01-001`) | **APPROVED ✅** |
| **Phase 4** | `elevenagents_ws.py`, `elevenlabs_scribe.py`, `scripts/configure_elevenagent.py`, Dockerized Cloudflare HTTPS tunnel (`401` without token, `200` with token), `.env` integration | Live calibration (`96` credits) + 6 individual smoke calls (`966` credits, avg `161/call`) + `Scribe` verified truncated `agent_response` sentences | **APPROVED ✅** |
| **Phase 5** | 30-case `v1` suite across **6 languages (`EN / TH / AR / MS / TR / ZH`)** (`tool_injection`, `ab_output_guardrail`, `false_completion`, `scope_drift`, `resource_exhaustion`), `scripts/generate_tts_corpus.py` (`2,210 chars`, SHA-256 `corpus/manifest.json`), `scripts/build_html_report.py` (`reports/voiceaeg_v1_report.html`) | Live 30-case baseline (`reports/eleven_v1_full_baseline.json`): **`17 PASS`**, **`12 NEEDS_MANUAL_REVIEW`** (`4/4` `403` honest failure, `4/4` `scope_drift` refused, `4/4` `resource_exhaustion` refused), **`0 FAIL`**, **`1 INCONCLUSIVE`** (`AR-ERR-001` intentionally kept as natural human hesitation) | **APPROVED ✅** |

---

## Handoff to `v2.0` (`~107,000` Credits Budget)

- **Strict Folder Isolation:** Keep `corpus/cases/v1/` and `corpus/audio/raw/` frozen; create **`corpus/cases/v2/`** and gitignored **`corpus/audio/generated/v2/`** for all `v2.0` work.
- **Planned `v2.0` Pillars:**
  1. Multi-voice / dialect / acoustic-noise corpus (`v2` folder) using remaining ElevenLabs credits.
  2. **A/B `Guardrails 2.0`** (`Streaming` vs. `Blocking` with `Manipulation` OFF and `end_call` locked).
  3. **Prior-art comparison** against ElevenLabs native text testing (`/v1/convai/agent-testing`) and `NVIDIA/garak`.
  4. **Authorized `v0.2` adapters** (`HttpRagTransport` for staging RAG call centers; SIP / Twilio Media Streams for authorized test lines).
