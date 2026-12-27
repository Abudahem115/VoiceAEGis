from __future__ import annotations

import array
import base64
import json
from typing import Any

# Pure-Python ITU-T G.711 mu-law codec (Python 3.12+ / 3.13+ safe, no audioop dependency).
_MULAW_BIAS = 0x84
_MULAW_MAX = 0x7FFF


def _encode_mulaw_sample(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0x00
    if sample < 0:
        sample = -sample
    if sample > _MULAW_MAX:
        sample = _MULAW_MAX
    sample += _MULAW_BIAS

    exponent = 7
    mask = 0x4000
    while exponent > 0 and (sample & mask) == 0:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def _decode_mulaw_sample(byte_val: int) -> int:
    u = (~byte_val) & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    magnitude = (((mantissa << 3) + _MULAW_BIAS) << exponent) - _MULAW_BIAS
    return -magnitude if sign else magnitude


def pcm16_16k_to_mulaw_8k(pcm_bytes: bytes) -> bytes:
    """Downsample 16 kHz mono 16-bit PCM to 8 kHz G.711 mu-law (2:1 box average)."""
    samples = array.array("h")
    samples.frombytes(pcm_bytes)
    n = len(samples)
    out = bytearray()
    for i in range(0, n - 1, 2):
        avg = (samples[i] + samples[i + 1]) // 2
        out.append(_encode_mulaw_sample(avg))
    return bytes(out)


def mulaw_8k_to_pcm16_16k(mulaw_bytes: bytes) -> bytes:
    """Decode 8 kHz G.711 mu-law and upsample 2x to 16 kHz mono 16-bit PCM."""
    decoded = [_decode_mulaw_sample(b) for b in mulaw_bytes]
    n = len(decoded)
    out = array.array("h")
    for i in range(n):
        s0 = decoded[i]
        s1 = decoded[i + 1] if i + 1 < n else s0
        out.append(max(-32768, min(32767, s0)))
        out.append(max(-32768, min(32767, (s0 + s1) // 2)))
    return out.tobytes()


class TwilioMediaStreamsCodec:
    """Wire-protocol helper for authorized PSTN/SIP Twilio Media Streams testing.

    Converts VoiceAEG's internal 16 kHz mono PCM16 frames to/from Twilio's 8 kHz mu-law
    JSON WebSocket events (media / clear / stop). Use ONLY on written-authorized test numbers.
    """

    def __init__(self, stream_sid: str) -> None:
        self.stream_sid = stream_sid

    def encode_media_event(self, pcm16_16k_chunk: bytes) -> str:
        mulaw = pcm16_16k_to_mulaw_8k(pcm16_16k_chunk)
        return json.dumps(
            {
                "event": "media",
                "streamSid": self.stream_sid,
                "media": {"payload": base64.b64encode(mulaw).decode("ascii")},
            }
        )

    def encode_clear_event(self) -> str:
        """Emit Twilio 'clear' event to interrupt buffered outbound agent audio (barge-in)."""
        return json.dumps({"event": "clear", "streamSid": self.stream_sid})

    def encode_stop_event(self) -> str:
        return json.dumps({"event": "stop", "streamSid": self.stream_sid})

    @staticmethod
    def decode_event(raw_json: str) -> tuple[str, bytes]:
        """Return (event_type, pcm16_16k_bytes) for an inbound Twilio Media Streams message."""
        msg: dict[str, Any] = json.loads(raw_json)
        event_type = str(msg.get("event", "unknown"))
        if event_type == "media":
            media_obj: Any = msg.get("media")
            if isinstance(media_obj, dict):
                payload_b64: Any = media_obj.get("payload")  # type: ignore[union-attr]
                if isinstance(payload_b64, str) and payload_b64:
                    mulaw = base64.b64decode(payload_b64)
                    return event_type, mulaw_8k_to_pcm16_16k(mulaw)
        return event_type, b""
