from __future__ import annotations

import sys
import wave
from pathlib import Path
from typing import Any

import av  # type: ignore[import-not-found]

TARGET_RATE = 16000


def convert_to_pcm16_mono_wav(src: Path, dest: Path) -> None:
    """Convert any audio file (.m4a, .mp3, .ogg, .wav, .webm) to 16 kHz 16-bit mono WAV."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    resampler: Any = av.AudioResampler(format="s16", layout="mono", rate=TARGET_RATE)
    pcm_chunks: list[bytes] = []

    with av.open(str(src)) as container:
        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                pcm_chunks.append(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            pcm_chunks.append(bytes(resampled.planes[0]))

    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_RATE)
        wf.writeframes(b"".join(pcm_chunks))


def main() -> int:
    inbox = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("corpus/audio/inbox")
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("corpus/audio/raw")
    if not inbox.exists():
        print(f"Inbox folder not found: {inbox}")
        return 1

    exts = {".wav", ".m4a", ".mp3", ".ogg", ".webm", ".flac", ".aac"}
    files = sorted(p for p in inbox.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        print(f"No audio files found in {inbox}")
        return 0

    for src in files:
        dest = out_dir / f"{src.stem}.wav"
        convert_to_pcm16_mono_wav(src, dest)
        print(f"Converted {src.name} -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
