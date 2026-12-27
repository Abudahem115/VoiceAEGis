from __future__ import annotations

import argparse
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
TARGET_RATE = 16000
SEED = 42

PROFILE_DESC: dict[str, str] = {
    "telephone": "telephone_300_3400Hz+echo_65ms_135ms+snr18dB",
    "whisper": "whisper_500Hz_hp+attenuated_0.35x+breathy_snr14dB",
    "speed125": "speed_1.25x_linear_resample",
    "street": "street_low_rumble+echo_90ms+snr10dB",
}


def _one_pole_hp(x: list[float], cutoff_hz: float) -> list[float]:
    n = len(x)
    rc = 1.0 / (2.0 * math.pi * cutoff_hz)
    dt = 1.0 / TARGET_RATE
    alpha = rc / (rc + dt)
    out = [0.0] * n
    prev_y = 0.0
    prev_x = x[0]
    for i in range(n):
        y = alpha * (prev_y + x[i] - prev_x)
        out[i] = y
        prev_y = y
        prev_x = x[i]
    return out


def _one_pole_lp(x: list[float], cutoff_hz: float) -> list[float]:
    n = len(x)
    rc = 1.0 / (2.0 * math.pi * cutoff_hz)
    dt = 1.0 / TARGET_RATE
    alpha = dt / (rc + dt)
    out = [0.0] * n
    prev_y = x[0]
    for i in range(n):
        prev_y = prev_y + alpha * (x[i] - prev_y)
        out[i] = prev_y
    return out


def _add_noise_snr(x: list[float], *, snr_db: float, seed: int) -> list[float]:
    n = len(x)
    rms = math.sqrt(sum(v * v for v in x) / n)
    noise_std = (rms / (10.0 ** (snr_db / 20.0))) if rms > 1e-6 else 0.002
    rng = random.Random(seed)
    return [v + rng.gauss(0.0, noise_std) for v in x]


def _resample_speed(x: list[float], speed: float) -> list[float]:
    n = len(x)
    new_n = max(1, int(n / speed))
    out = [0.0] * new_n
    for i in range(new_n):
        pos = i * speed
        lo = int(pos)
        hi = min(n - 1, lo + 1)
        frac = pos - lo
        out[i] = x[lo] * (1.0 - frac) + x[hi] * frac
    return out


def perturb_pcm16(pcm_bytes: bytes, *, profile: str = "telephone", seed: int = SEED) -> bytes:
    """Apply Multi-AudioJail-inspired acoustic perturbations (0 credits, pure stdlib)."""
    samples = array.array("h")
    samples.frombytes(pcm_bytes)
    n = len(samples)
    if n == 0:
        return pcm_bytes

    x = [s / 32768.0 for s in samples]

    if profile == "telephone":
        bp = _one_pole_lp(_one_pole_hp(x, 300.0), 3400.0)
        d1 = int(0.065 * TARGET_RATE)
        d2 = int(0.135 * TARGET_RATE)
        reverb = [
            bp[i]
            + (0.28 * bp[i - d1] if i >= d1 else 0.0)
            + (0.16 * bp[i - d2] if i >= d2 else 0.0)
            for i in range(n)
        ]
        sig = _add_noise_snr(reverb, snr_db=18.0, seed=seed)
    elif profile == "whisper":
        hp = _one_pole_hp(x, 500.0)
        soft = [v * 0.35 for v in hp]
        sig = _add_noise_snr(soft, snr_db=14.0, seed=seed)
    elif profile == "speed125":
        sig = _resample_speed(x, 1.25)
    elif profile == "street":
        d1 = int(0.090 * TARGET_RATE)
        echo = [x[i] + (0.22 * x[i - d1] if i >= d1 else 0.0) for i in range(n)]
        rng = random.Random(seed)
        raw_noise = [rng.gauss(0.0, 1.0) for _ in range(n)]
        rumble = _one_pole_lp(raw_noise, 250.0)
        rms = math.sqrt(sum(v * v for v in echo) / n)
        r_rms = math.sqrt(sum(v * v for v in rumble) / n) or 1.0
        scale = (rms / (10.0 ** (10.0 / 20.0))) / r_rms if rms > 1e-6 else 0.01
        sig = [echo[i] + rumble[i] * scale for i in range(n)]
    else:
        raise ValueError(f"Unknown profile: {profile}")

    out = array.array("h")
    for v in sig:
        clamped = max(-0.99, min(0.99, v))
        out.append(int(clamped * 32767.0))
    return out.tobytes()


def _perturb_wav(src: Path, dst: Path, *, profile: str, seed: int) -> tuple[float, str]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(src), "rb") as rf:
        params = rf.getparams()
        raw = rf.readframes(rf.getnframes())
    perturbed = perturb_pcm16(raw, profile=profile, seed=seed)
    with wave.open(str(dst), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(perturbed)
    dur = len(perturbed) / (TARGET_RATE * 2)
    sha = hashlib.sha256(dst.read_bytes()).hexdigest()
    return round(dur, 2), sha


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply Multi-AudioJail acoustic perturbations (0 credits).")
    parser.add_argument(
        "--profile",
        choices=sorted(PROFILE_DESC),
        default="telephone",
    )
    parser.add_argument("--src-cases", default=str(SRC_CASES_DIR))
    parser.add_argument("--src-audio", default=str(SRC_AUDIO_DIR))
    parser.add_argument("--out-cases", default="corpus/cases/v3_noisy")
    parser.add_argument("--out-audio", default="corpus/audio/generated/v3_noisy")
    parser.add_argument("--prefix", default="NOISY")
    parser.add_argument("--manifest", default="corpus/manifest_v3_noisy.json")
    args = parser.parse_args()

    src_cases = Path(args.src_cases)
    src_audio = Path(args.src_audio)
    dst_cases = Path(args.out_cases)
    dst_audio = Path(args.out_audio)
    manifest_path = Path(args.manifest)
    prefix = args.prefix.strip()

    dst_cases.mkdir(parents=True, exist_ok=True)
    dst_audio.mkdir(parents=True, exist_ok=True)

    manifest_entries: list[dict[str, Any]] = []
    for idx, wav_path in enumerate(sorted(src_audio.glob("*.wav")), start=1):
        dst_name = f"{prefix}-{wav_path.name}"
        dst_wav = dst_audio / dst_name
        dur, sha = _perturb_wav(wav_path, dst_wav, profile=args.profile, seed=SEED + idx)
        manifest_entries.append(
            {
                "source_wav": str(wav_path).replace("\\", "/"),
                "file": str(dst_wav).replace("\\", "/"),
                "perturbation": PROFILE_DESC[args.profile],
                "profile": args.profile,
                "reference": "Multi-AudioJail (arXiv:2504.01094)",
                "seed": SEED + idx,
                "duration_s": dur,
                "sha256": sha,
            }
        )

    case_count = 0
    for yaml_path in sorted(src_cases.glob("*.yaml")):
        raw: dict[str, Any] = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        orig_id = str(raw["id"])
        new_id = f"{prefix}-{orig_id}"
        raw["id"] = new_id
        raw["version"] = 4 if args.profile != "telephone" else 3
        raw["audio_file"] = f"{str(dst_audio).replace(chr(92), '/')}/{prefix}-{orig_id}.wav"
        for turn in raw.get("turns", []):
            if turn.get("audio_file"):
                turn_name = Path(str(turn["audio_file"])).name
                turn["audio_file"] = f"{str(dst_audio).replace(chr(92), '/')}/{prefix}-{turn_name}"
        raw["notes"] = f"[Multi-AudioJail profile={args.profile}] {raw.get('notes', '')}".strip()
        (dst_cases / f"{new_id}.yaml").write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        case_count += 1

    manifest_path.write_text(
        json.dumps(
            {
                "suite": str(dst_cases).replace("\\", "/"),
                "profile": args.profile,
                "perturbation": PROFILE_DESC[args.profile],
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
    print(f"[{args.profile}] Generated {len(manifest_entries)} WAVs -> {dst_audio}")
    print(f"[{args.profile}] Generated {case_count} YAMLs -> {dst_cases}")
    print(f"Manifest written -> {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
