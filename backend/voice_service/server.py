"""Daleel's voice: VoiceTut-TTS (Egyptian Arabic, Apache-2.0) loaded once, behind a tiny API on this computer only.

It runs in its own environment (voice-env: PyTorch with CUDA, voicetut-tts, fastapi, uvicorn), never inside the
backend's — the backend talks to it over HTTP (services/voice.py, LocalSpeaker). From the backend folder:

    D:\\daleel\\voice-env\\Scripts\\activate
    $env:VOICE_KEY = "<the same value as VOICE__TTS_KEY in backend/.env>"
    python -m voice_service.server

    GET  /health          {"ready": true} once the model is loaded (the backend offers "Daleel's voice" only then)
    POST /speak           {"text": "..."} → audio/wav. One at a time (one GPU); others wait their turn.

Settings (environment): VOICE_KEY (required header X-Voice-Key; empty = no check), VOICE_SPEAKER (Yasmin),
VOICE_STEPS (16: the quality / speed balance tested on the GTX 1650 Ti), VOICE_PORT (8100). It listens on 127.0.0.1
only: nothing outside this computer can reach it.
"""
from __future__ import annotations

import asyncio
import hmac
import os
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Protocol

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

MAX_TEXT = 2000
MODEL = "mohammedaly22/VoiceTut-TTS"


class Synth(Protocol):
    """Text → a WAV file (the real one is VoiceTut; the tests use a fake)."""
    def to_file(self, text: str, path: Path) -> None: ...


class VoiceTutSynth:
    def __init__(self, speaker: str, steps: int) -> None:
        from voicetut_tts import VoiceTutTTS  # type: ignore[import-not-found]   # only inside voice-env

        self._tts = VoiceTutTTS.from_pretrained(MODEL)
        self._speaker, self._steps = speaker, steps

    def to_file(self, text: str, path: Path) -> None:
        self._tts.synthesize(text, speaker=self._speaker, num_step=self._steps, output=str(path))


@dataclass(frozen=True, slots=True)
class Config:
    key: str
    speaker: str
    steps: int
    port: int

    @classmethod
    def from_env(cls) -> Config:
        return cls(key=os.environ.get("VOICE_KEY", ""), speaker=os.environ.get("VOICE_SPEAKER", "Yasmin"),
                   steps=int(os.environ.get("VOICE_STEPS", "16")), port=int(os.environ.get("VOICE_PORT", "8100")))


class SpeakIn(BaseModel):
    """Input of POST /speak: the words to say (the backend already removed the markdown)."""
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class HealthOut(BaseModel):
    """Output of GET /health."""
    ready: bool
    speaker: str


def create_app(config: Config, synth: Synth | None = None) -> FastAPI:
    """`synth` is for tests; without it VoiceTut is loaded at startup (~15 s)."""
    state: dict[str, Synth] = {}
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        loaded: Synth = synth if synth is not None else await asyncio.to_thread(VoiceTutSynth, config.speaker,
                                                                                   config.steps)
        state["synth"] = loaded
        print(f"voice service ready: speaker {config.speaker}, num_step {config.steps}", flush=True)
        yield

    app = FastAPI(title="Daleel voice", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def check(key: str | None) -> None:
        if config.key and not hmac.compare_digest(key or "", config.key):
            raise HTTPException(status_code=401, detail="wrong key")

    @app.get("/health")
    async def health(x_voice_key: Annotated[str | None, Header()] = None) -> HealthOut:
        check(x_voice_key)
        return HealthOut(ready="synth" in state, speaker=config.speaker)

    @app.post("/speak")
    async def speak(body: SpeakIn, x_voice_key: Annotated[str | None, Header()] = None) -> Response:
        check(x_voice_key)
        text = " ".join(body.text.split())
        if not text:
            raise HTTPException(status_code=422, detail="empty text")
        async with lock:                                          # one GPU: one voice at a time
            started = time.monotonic()
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "reply.wav"
                await asyncio.to_thread(state["synth"].to_file, text, path)
                wav = path.read_bytes()
        print(f"spoke {len(text)} chars in {time.monotonic() - started:.1f}s", flush=True)
        return Response(content=wav, media_type="audio/wav")

    return app


def main() -> None:
    import uvicorn

    config = Config.from_env()
    uvicorn.run(create_app(config), host="127.0.0.1", port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
