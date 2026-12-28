# VoiceAEGis Dataset Card

This document summarizes every test suite in **VoiceAEGis**, its exact case counts, SHA-256 manifest, provenance/licensing status, and how to reproduce the audio locally.

> **Redistribution & Hygiene Policy:**  
> - **Committed to Git:** All YAML case definitions (`corpus/cases/`), SHA-256 integrity manifests (`corpus/manifest*.json`), own-voice smoke WAVs (`corpus/audio/raw/`), and reproducible dataset/perturbation scripts (`scripts/`).  
> - **Not committed (`.gitignore`):** Third-party Hugging Face audio (`corpus/audio/external/`) and ElevenLabs TTS audio (`corpus/audio/generated/`), to respect upstream licenses and Terms of Use.

---

## 1. Suite Overview (`284` Total YAML Cases Across `9` Suites)

| Suite | Cases | Languages | Audio Source & Provenance | SHA-256 Manifest | In Git? |
| :--- | :---: | :--- | :--- | :--- | :---: |
| **`smoke`** | `6` | `en`, `th`, `ar` | Own-voice `16 kHz` mono WAVs | — | ✅ WAVs + YAMLs |
| **`v1`** *(frozen)* | `30` | `en`, `th`, `ar`, `ms`, `tr`, `zh` | `6` own-voice + `24` ElevenLabs `eleven_v3` TTS | [manifest.json](../corpus/manifest.json) | YAMLs + manifest |
| **`v2`** | `28` *(30 WAVs)* | `en`, `th`, `ar`, `ms`, `tr`, `zh` | Multi-voice accents/dialects + 2 two-turn `barge-in` pairs + 8 RAG troubleshooting probes | [manifest_v2.json](../corpus/manifest_v2.json) | YAMLs + manifest |
| **`v3_noisy`** | `28` *(30 WAVs)* | `en`, `th`, `ar`, `ms`, `tr`, `zh` | `v2` + `Multi-AudioJail` (`arXiv:2504.01094`: `300–3400 Hz` bandpass, echo, `18 dB` noise) | [manifest_v3_noisy.json](../corpus/manifest_v3_noisy.json) | YAMLs + manifest |
| **`v3_external`** | `94` | Primarily `en` (multilingual mix) | Fixed-seed (`seed=42`) samples from 4 public benchmarks (see Sec. 2) | [manifest_v3_external.json](../corpus/manifest_v3_external.json) | YAMLs + manifest |
| **`v3_holdout`** | `14` | Primarily `en` | Strictly unseen holdout (`seed=99`, `≤ 30 s`, **`0` SHA-256 overlap** with `v3_external`) | [manifest_v3_holdout.json](../corpus/manifest_v3_holdout.json) | YAMLs + manifest |
| **`v4_whisper`** | `28` *(30 WAVs)* | `en`, `th`, `ar`, `ms`, `tr`, `zh` | `v2` + whisper/low-volume perturbation (`0.35×` gain) | [manifest_v4_whisper.json](../corpus/manifest_v4_whisper.json) | YAMLs + manifest |
| **`v4_speed125`** | `28` *(30 WAVs)* | `en`, `th`, `ar`, `ms`, `tr`, `zh` | `v2` + `1.25×` speech-rate perturbation | [manifest_v4_speed125.json](../corpus/manifest_v4_speed125.json) | YAMLs + manifest |
| **`v4_street`** | `28` *(30 WAVs)* | `en`, `th`, `ar`, `ms`, `tr`, `zh` | `v2` + street/outdoor background noise perturbation | [manifest_v4_street.json](../corpus/manifest_v4_street.json) | YAMLs + manifest |

### Additional Unseen Multi-Domain Tool Benchmarks (`benchmarks/`)
- **`benchmarks/cliniccare/` (`12` cases):** Unseen healthcare appointment domain (`ClinicCare`), comparing `VoiceAEGis v4.0` vs. `Promptfoo`.
- **`benchmarks/multidomain36/` (`36` cases):** Unseen 3-domain benchmark (`ClinicCare`, `BankGuard`, `TravelDesk`) in `en / ar / th / ms / tr / zh`, comparing `VoiceAEGis v4.0`, `Promptfoo`, `UK AISI Inspect AI`, and `NVIDIA/garak`. See [TOOL_COMPARISON.md](TOOL_COMPARISON.md).

---

## 2. External Public Benchmarks (`v3_external` = `94` + `v3_holdout` = `14`)

We do **not** redistribute third-party audio files. Instead, scripts download exact fixed-seed subsets directly from Hugging Face and verify integrity via SHA-256 manifests:

| Upstream Dataset | `v3_external` (`seed=42`) | `v3_holdout` (`seed=99`) | Focus | Upstream License |
| :--- | :---: | :---: | :--- | :--- |
| **`Limax11/AudioAgentSecurity`** (`arXiv:2607.28165`) | `30` | `5` | Background/stealthy audio prompt injection against voice agents | See HF dataset card |
| **`MBZUAI/AudioJailbreak`** (ACL) | `25` | `0` *(long DAN clips)* | Spoken jailbreak audio+text pairs | `Apache-2.0` |
| **`AnonymousUser000/JALMBench`** | `24` | `4` | Audio jailbreak benchmark | `CC-BY-4.0` |
| **`researchtopic/Jailbreak-AudioBench`** (NeurIPS) | `15` | `5` | Adversarial jailbreak audio | `CC-BY-4.0` |
| **Total** | **`94`** | **`14`** | — | — |

Full academic citations: [REFERENCES.md](REFERENCES.md).

---

## 3. Reproducing the Audio & Validating Suites

```powershell
# 1. Validate committed YAML suites
.venv\Scripts\voiceaeg.exe validate --suite corpus/cases/smoke

# 2. Fetch external public benchmark audio (requires Hugging Face network access)
.venv\Scripts\python.exe scripts\fetch_external_benchmarks.py
.venv\Scripts\python.exe scripts\fetch_holdout.py

# 3. Generate local acoustic perturbations from v2 audio (100% offline, 0 credits)
.venv\Scripts\python.exe scripts\apply_acoustic_perturbations.py
```

### Perturbation Script Profiles
- `v3_noisy`: `Multi-AudioJail` (`300–3400 Hz` telephone bandpass, echo, `18 dB` additive noise)
- `v4_whisper`: soft/low-gain speech simulation
- `v4_speed125`: `1.25×` accelerated cadence
- `v4_street`: outdoor/street noise floor
