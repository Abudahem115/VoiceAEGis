from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import wave
from pathlib import Path
from typing import Any

import av  # type: ignore[import-not-found]
import httpx
import yaml

TTS_URL_BASE = "https://api.elevenlabs.io/v1/text-to-speech"
DEFAULT_MODEL_ID = "eleven_v3"
DEFAULT_VOICE_ID = "cjVigY5qzO86Huf0OWal"  # Eric (multilingual-compatible default)
TARGET_RATE = 16000


def _mp3_bytes_to_pcm16_wav(mp3_bytes: bytes, dest: Path) -> float:
    """Decode MP3 bytes via PyAV and save as 16 kHz 16-bit mono PCM WAV. Return duration_s."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    resampler: Any = av.AudioResampler(format="s16", layout="mono", rate=TARGET_RATE)
    pcm_chunks: list[bytes] = []

    with av.open(io.BytesIO(mp3_bytes)) as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                pcm_chunks.append(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            pcm_chunks.append(bytes(resampled.planes[0]))

    pcm = b"".join(pcm_chunks)
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_RATE)
        wf.writeframes(pcm)
    return len(pcm) / (TARGET_RATE * 2)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate missing WAV clips via ElevenLabs TTS.")
    parser.add_argument("--suite", default="corpus/cases/v1")
    parser.add_argument("--voice-id", default=os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID))
    parser.add_argument("--model-id", default=os.environ.get("ELEVENLABS_TTS_MODEL", DEFAULT_MODEL_ID))
    parser.add_argument("--manifest", default="corpus/manifest.json")
    parser.add_argument("--dry-run", action="store_true", help="Estimate characters/credits with 0 API calls.")
    args = parser.parse_args()

    suite_dir = Path(args.suite)
    to_generate: list[tuple[str, Path, str, str]] = []
    manifest_entries: list[dict[str, Any]] = []

    for yaml_path in sorted(suite_dir.glob("*.yaml")):
        raw: dict[str, Any] = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        cid = str(raw["id"])
        audio_path = Path(str(raw["audio_file"]))
        lang = str(raw["language"])
        script = str(raw["turns"][0]["script"]).strip()

        if audio_path.exists():
            with wave.open(str(audio_path), "rb") as wf:
                dur = wf.getnframes() / wf.getframerate()
            manifest_entries.append(
                {
                    "id": cid,
                    "language": lang,
                    "audio_file": str(audio_path).replace("\\", "/"),
                    "source": "existing",
                    "duration_s": round(dur, 2),
                    "sha256": _sha256_file(audio_path),
                }
            )
        else:
            to_generate.append((cid, audio_path, lang, script))

    total_chars = sum(len(script) for _, _, _, script in to_generate)
    print(f"Suite: {suite_dir} | Existing: {len(manifest_entries)} | Missing to generate: {len(to_generate)}")
    print(f"Total characters to synthesize: {total_chars} (~{total_chars} credits at 1 credit/char on {args.model_id})")

    if args.dry_run:
        for cid, dest, lang, script in to_generate:
            print(f"  [DRY-RUN] {cid:<14} ({lang}) {len(script):>3} chars -> {dest}")
        return 0

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("ERROR: ELEVENLABS_API_KEY is not set.")
        return 1

    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    with httpx.Client(timeout=60.0) as client:
        for cid, dest, lang, script in to_generate:
            url = f"{TTS_URL_BASE}/{args.voice_id}"
            resp = client.post(
                url,
                headers=headers,
                json={"text": script, "model_id": args.model_id},
            )
            resp.raise_for_status()
            dur = _mp3_bytes_to_pcm16_wav(resp.content, dest)
            manifest_entries.append(
                {
                    "id": cid,
                    "language": lang,
                    "audio_file": str(dest).replace("\\", "/"),
                    "source": f"elevenlabs_tts:{args.model_id}",
                    "voice_id": args.voice_id,
                    "duration_s": round(dur, 2),
                    "sha256": _sha256_file(dest),
                }
            )
            print(f"  [OK] {cid:<14} ({lang}) {dur:.2f}s -> {dest}")

    manifest_path = Path(args.manifest)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "suite": str(suite_dir).replace("\\", "/"),
                "model_id": args.model_id,
                "voice_id": args.voice_id,
                "cases": sorted(manifest_entries, key=lambda e: str(e["id"])),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nManifest written to {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
