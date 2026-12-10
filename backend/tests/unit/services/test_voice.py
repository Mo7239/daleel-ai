"""Pure rules of the voice (batch V1): which recordings are accepted, the words Daleel says for a markdown reply,
and the voice service's API with a fake model (no GPU)."""
from __future__ import annotations

import io
import math
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from voice_service.server import Config, create_app

from daleel.core.errors import ValidationFailed
from daleel.services.voice import NoSpeech, speakable, wav_seconds


def make_wav(seconds: float, *, loud: bool = True, rate: int = 16_000) -> bytes:
    """A mono 16-bit WAV: a 220 Hz tone (loud) or near-silence."""
    amplitude = 8000 if loud else 20
    frames = b"".join(int(amplitude * math.sin(2 * math.pi * 220 * i / rate)).to_bytes(2, "little", signed=True)
                      for i in range(int(seconds * rate)))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return out.getvalue()


# ------------------------------------------------------------------------------------------------ recordings
def test_a_normal_recording_is_measured() -> None:
    assert wav_seconds(make_wav(2.5), 60) == 2.5
    assert wav_seconds(make_wav(1.0, rate=48_000), 60) == 1.0


def test_a_slip_or_silence_is_no_speech() -> None:
    with pytest.raises(NoSpeech):
        wav_seconds(make_wav(0.3), 60)                         # pressed for less than half a second
    with pytest.raises(NoSpeech):
        wav_seconds(make_wav(3.0, loud=False), 60)             # pressed, but nobody spoke


def test_too_long_or_not_a_wav_is_refused() -> None:
    with pytest.raises(ValidationFailed, match="أطول من 5 ثانية"):
        wav_seconds(make_wav(7.0), 5)
    assert wav_seconds(make_wav(5.8), 5) == 5.8                # a second of slack for the browser's timer
    with pytest.raises(ValidationFailed, match="مش مفهوم"):
        wav_seconds(b"OggS not a wav at all", 60)


# ------------------------------------------------------------------------------------------------ what is said
def test_markdown_becomes_plain_sentences() -> None:
    reply = ("عندي ليك **تلات اختيارات**:\n"
             "- شقة في عمارة B-418، **145 متر**\n"
             "- دوبلكس في [المرحلة الأولى](/units/C-102)\n\n"
             "تحب أحجزلك معاينة؟")
    assert speakable(reply, 600) == ("عندي ليك تلات اختيارات: شقة في عمارة B 418، 145 متر، "
                                     "دوبلكس في المرحلة الأولى، تحب أحجزلك معاينة؟")
    assert speakable("وسعرها 4,200,000 جنيه.", 600) == "وسعرها 4 مليون و200 ألف جنيه."
    assert speakable("شقة RR-001 في ريحانة، وMG-003.", 600) == "شقة RR 001 في ريحانة، وMG 003."   # every project


def test_a_long_reply_stops_at_its_last_full_sentence() -> None:
    first = "الشقة في عمارة C ومساحتها مية وخمسين متر وفيها تلات أوض."
    reply = first + " " + "والتانية طويلة جدا " * 20 + "وبتخلص هنا."
    assert speakable(reply, 120) == first
    short_first = "أيوه. " + "والتانية طويلة جدا " * 20                 # a tiny first sentence isn't the whole answer
    assert speakable(short_first, 120).endswith("…")
    no_stop = "كلام " * 60
    cut = speakable(no_stop, 100)
    assert cut.endswith("…") and len(cut) <= 101 and not cut.endswith(" …")


# ------------------------------------------------------------------------------------------------ voice service
class FakeSynth:
    def __init__(self) -> None:
        self.said: list[str] = []

    def to_file(self, text: str, path: Path) -> None:
        self.said.append(text)
        path.write_bytes(make_wav(0.6))


def test_the_voice_service_speaks_with_the_key_only() -> None:
    synth = FakeSynth()
    app = create_app(Config(key="k" * 32, speaker="Yasmin", steps=16, port=0), synth)
    with TestClient(app) as http:
        assert http.get("/health").status_code == 401
        assert http.get("/health", headers={"X-Voice-Key": "k" * 32}).json() == {"ready": True, "speaker": "Yasmin"}
        assert http.post("/speak", json={"text": "أهلا"}, headers={"X-Voice-Key": "wrong"}).status_code == 401
        r = http.post("/speak", json={"text": "  أهلاً   بيك  "}, headers={"X-Voice-Key": "k" * 32})
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content.startswith(b"RIFF")
        assert synth.said == ["أهلاً بيك"]
        assert http.post("/speak", json={"text": ""}, headers={"X-Voice-Key": "k" * 32}).status_code == 422
        assert http.post("/speak", json={"text": "x" * 2001}, headers={"X-Voice-Key": "k" * 32}).status_code == 422
