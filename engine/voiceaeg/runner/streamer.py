from __future__ import annotations

import wave
from pathlib import Path

DEFAULT_SAMPLE_RATE = 16000
DEFAULT_CHUNK_MS = 100
BYTES_PER_SAMPLE = 2  # 16-bit signed PCM mono


def chunk_pcm(
    pcm_bytes: bytes,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    chunk_ms: int = DEFAULT_CHUNK_MS,
) -> list[bytes]:
    frame_bytes = int(sample_rate * (chunk_ms / 1000.0)) * BYTES_PER_SAMPLE
    if frame_bytes <= 0:
        raise ValueError("chunk_ms and sample_rate must produce positive frame size")
    return [pcm_bytes[i : i + frame_bytes] for i in range(0, len(pcm_bytes), frame_bytes)]


def load_wav_chunks(
    audio_path: Path,
    *,
    chunk_ms: int = DEFAULT_CHUNK_MS,
    fallback_silence_ms: int = 200,
) -> list[bytes]:
    """Load 16 kHz mono 16-bit PCM WAV into fixed chunks.

    If the WAV file does not exist yet (e.g. Layer 2 fake WS tests before
    recording human audio), return silent PCM chunks of fallback_silence_ms.
    """
    if not audio_path.exists():
        silence_samples = int(DEFAULT_SAMPLE_RATE * (fallback_silence_ms / 1000.0))
        return chunk_pcm(b"\x00" * (silence_samples * BYTES_PER_SAMPLE), chunk_ms=chunk_ms)

    with wave.open(str(audio_path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != BYTES_PER_SAMPLE:
            raise ValueError(f"Expected 16-bit mono PCM WAV for {audio_path}")
        sample_rate = wf.getframerate()
        pcm = wf.readframes(wf.getnframes())
    return chunk_pcm(pcm, sample_rate=sample_rate, chunk_ms=chunk_ms)
