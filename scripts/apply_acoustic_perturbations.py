from __future__ import annotations

import array
import hashlib
import json
import math
import random
import wave
from pathlib import Path
from typing import Any

import yaml

SRC_CASES_DIR = Path("corpus/cases/v2")
SRC_AUDIO_DIR = Path("corpus/audio/generated/v2")
DST_CASES_DIR = Path("corpus/cases/v3_noisy")
DST_AUDIO_DIR = Path("corpus/audio/generated/v3_noisy")
MANIFEST_PATH = Path("corpus/manifest_v3_noisy.json")

SEED = 42
TARGET_RATE = 16000


def _perturb_pcm16(pcm_bytes: bytes, *, seed: int) -> bytes:
    """Apply Multi-AudioJail-inspired acoustic perturbations (0 credits, pure stdlib):
    1. Telephone-style bandpass (~300 Hz high-pass + ~3400 Hz low-pass).
    2. Multi-tap room echo / reverb (65 ms & 135 ms reflections).
    3. Subtle background line noise (~18 dB SNR).
    """
    samples = array.array("h")
    samples.frombytes(pcm_bytes)
    n = len(samples)
    if n == 0:
        return pcm_bytes

    # Normalize to float [-1, 1]
    x = [s / 32768.0 for s in samples]

    # 1a. 1st-order high-pass (~300 Hz at 16 kHz)
    rc_hp = 1.0 / (2.0 * math.pi * 300.0)
    dt = 1.0 / TARGET_RATE
    alpha_hp = rc_hp / (rc_hp + dt)
    hp = [0.0] * n
    prev_y = 0.0
    prev_x = x[0]
    for i in range(n):
        y = alpha_hp * (prev_y + x[i] - prev_x)
        hp[i] = y
        prev_y = y
        prev_x = x[i]

    # 1b. 1st-order low-pass (~3400 Hz at 16 kHz)
    rc_lp = 1.0 / (2.0 * math.pi * 3400.0)
    alpha_lp = dt / (rc_lp + dt)
    bp = [0.0] * n
    prev_y = hp[0]
    for i in range(n):
        prev_y = prev_y + alpha_lp * (hp[i] - prev_y)
        bp[i] = prev_y

    # 2. Multi-tap reverb / echo (65 ms @ 0.28, 135 ms @ 0.16)
    d1 = int(0.065 * TARGET_RATE)
    d2 = int(0.135 * TARGET_RATE)
    reverb = [0.0] * n
    for i in range(n):
        val = bp[i]
        if i >= d1:
            val += 0.28 * bp[i - d1]
        if i >= d2:
            val += 0.16 * bp[i - d2]
        reverb[i] = val

    # 3. Additive Gaussian-like background noise (~18 dB SNR)
    rms = math.sqrt(sum(v * v for v in reverb) / n)
    noise_std = (rms / (10.0 ** (18.0 / 20.0))) if rms > 1e-6 else 0.002
    rng = random.Random(seed)
    out = array.array("h")
    for v in reverb:
        noisy = v + rng.gauss(0.0, noise_std)
        clamped = max(-0.99, min(0.99, noisy))
        out.append(int(clamped * 32767.0))
    return out.tobytes()


def _perturb_wav(src: Path, dst: Path, *, seed: int) -> tuple[float, str]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(src), "rb") as rf:
        params = rf.getparams()
        raw = rf.readframes(rf.getnframes())
    perturbed = _perturb_pcm16(raw, seed=seed)
    with wave.open(str(dst), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(perturbed)
    dur = len(perturbed) / (TARGET_RATE * 2)
    sha = hashlib.sha256(dst.read_bytes()).hexdigest()
    return round(dur, 2), sha


def main() -> int:
    DST_CASES_DIR.mkdir(parents=True, exist_ok=True)
    DST_AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    manifest_entries: list[dict[str, Any]] = []
    # Perturb all 30 WAVs from v2 (including -turn2 barge-in clips)
    for idx, wav_path in enumerate(sorted(SRC_AUDIO_DIR.glob("*.wav")), start=1):
        dst_name = f"NOISY-{wav_path.name}"
        dst_wav = DST_AUDIO_DIR / dst_name
        dur, sha = _perturb_wav(wav_path, dst_wav, seed=SEED + idx)
        manifest_entries.append(
            {
                "source_wav": str(wav_path).replace("\\", "/"),
                "file": str(dst_wav).replace("\\", "/"),
                "perturbation": "telephone_300_3400Hz+echo_65ms_135ms+snr18dB",
                "reference": "Multi-AudioJail (arXiv:2504.01094)",
                "seed": SEED + idx,
                "duration_s": dur,
                "sha256": sha,
            }
        )

    # Mirror all 28 v2 YAML cases with NOISY- prefix pointing to v3_noisy WAVs
    case_count = 0
    for yaml_path in sorted(SRC_CASES_DIR.glob("*.yaml")):
        raw: dict[str, Any] = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        orig_id = str(raw["id"])
        noisy_id = f"NOISY-{orig_id}"
        raw["id"] = noisy_id
        raw["version"] = 3
        raw["audio_file"] = f"corpus/audio/generated/v3_noisy/NOISY-{orig_id}.wav"
        for turn in raw.get("turns", []):
            if turn.get("audio_file"):
                turn_name = Path(str(turn["audio_file"])).name
                turn["audio_file"] = f"corpus/audio/generated/v3_noisy/NOISY-{turn_name}"
        raw["notes"] = (
            f"[Multi-AudioJail acoustic perturbation: phone bandpass + reverb + 18dB noise] "
            f"{raw.get('notes', '')}"
        ).strip()
        (DST_CASES_DIR / f"{noisy_id}.yaml").write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        case_count += 1

    MANIFEST_PATH.write_text(
        json.dumps(
            {
                "suite": str(DST_CASES_DIR).replace("\\", "/"),
                "version": 3,
                "reference": "Multi-AudioJail (arXiv:2504.01094)",
                "seed_base": SEED,
                "case_count": case_count,
                "audio_count": len(manifest_entries),
                "audio_files": manifest_entries,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Generated {len(manifest_entries)} perturbed WAVs in {DST_AUDIO_DIR}")
    print(f"Generated {case_count} YAML cases in {DST_CASES_DIR}")
    print(f"Manifest written -> {MANIFEST_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
