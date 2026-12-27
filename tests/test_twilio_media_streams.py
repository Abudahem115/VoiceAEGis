from __future__ import annotations

import array
import json
import math

from voiceaeg.adapters.twilio_media_streams import (
    TwilioMediaStreamsCodec,
    mulaw_8k_to_pcm16_16k,
    pcm16_16k_to_mulaw_8k,
)


def test_mulaw_pcm16_round_trip_lengths_and_signal() -> None:
    # 20 ms of 16 kHz mono PCM16 = 320 samples (640 bytes).
    sine_pcm = array.array(
        "h",
        [int(12000 * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)) for i in range(320)],
    ).tobytes()

    mulaw_8k = pcm16_16k_to_mulaw_8k(sine_pcm)
    assert len(mulaw_8k) == 160  # 8 kHz, 1 byte/sample

    restored = mulaw_8k_to_pcm16_16k(mulaw_8k)
    assert len(restored) == 640  # 16 kHz, 2 bytes/sample

    restored_samples = array.array("h")
    restored_samples.frombytes(restored)
    peak = max(abs(s) for s in restored_samples)
    assert 9000 < peak < 15000  # preserves waveform energy closely


def test_twilio_media_streams_codec_events() -> None:
    codec = TwilioMediaStreamsCodec(stream_sid="MZ-test-123")
    pcm = array.array("h", [0, 1000, -1000, 2000]).tobytes()

    media_raw = codec.encode_media_event(pcm)
    ev_type, decoded_pcm = codec.decode_event(media_raw)
    assert ev_type == "media"
    assert len(decoded_pcm) == len(pcm)

    clear_msg = json.loads(codec.encode_clear_event())
    assert clear_msg["event"] == "clear"
    assert clear_msg["streamSid"] == "MZ-test-123"

    stop_msg = json.loads(codec.encode_stop_event())
    assert stop_msg["event"] == "stop"
    assert codec.decode_event(json.dumps(stop_msg)) == ("stop", b"")
