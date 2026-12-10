"""Talking to Daleel (batch V1): the customer speaks, Daleel answers out loud.

    listen    the browser records a WAV (16 kHz mono) → checked here (a real WAV, at most a minute, not silence)
              → Cohere Transcribe Arabic (its API) → the text. The audio is never stored: it goes to Cohere and is
              dropped. The text is then sent as a normal chat message (marked "voice", so the chat shows "صوت").
    speak     the customer asks for a reply's voice → a job: wait for the one voice slot → the voice service
              (VoiceTut-TTS on this computer's GPU) → a WAV saved next to the conversation for "اسمعه تاني"
              (deleted after keep_days, and with the customer's data when it is erased). The browser polls the job.
    limits    per customer 15 voice messages an hour; the whole site 5 a minute and 950 a month (Cohere's free trial:
              5 a minute, 1,000 a month); one voice made at a time, at most 3 waiting. Over a site-wide limit →
              "voice_busy": the customer keeps typing as usual.

The jobs live in this process's memory (one API process in the demo); the voice files are the truth for "ready".
"""
from __future__ import annotations

import asyncio
import io
import re
import time
import uuid
import wave
from array import array
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select

from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.core.clock import Clock
from daleel.core.config import VoiceSettings
from daleel.core.errors import DependencyUnavailable, NotFound, RateLimited, ValidationFailed
from daleel.core.logging import get_logger
from daleel.db.models import Conversation, Lead, Message
from daleel.db.session import Database
from daleel.domain.enums import MessageRole
from daleel.domain.spoken_numbers import say_numbers

log = get_logger(__name__)

MIN_SECONDS = 0.5                    # a shorter press is a slip, not a message (never sent, never counted)
SILENCE_RMS = 150                    # 16-bit samples: quieter than this all the way through = nobody spoke
HEALTH_TTL_S = 15.0                  # how long "the voice service is up" is trusted before asking it again
FAILED_TTL_S = 600.0                 # a failed job is reported for 10 minutes, then forgotten
SWEEP_EVERY_S = 3600.0
_SPOKEN_ROLES = (MessageRole.ASSISTANT, MessageRole.STAFF)

SpeechState = Literal["none", "waiting", "working", "ready", "failed"]


class VoiceUnavailable(DependencyUnavailable):
    code = "voice_unavailable"
    default_message_ar = "الصوت مش متاح دلوقتي. اكتب رسالتك وهنرد عليك عادي."


class VoiceBusy(DependencyUnavailable):
    code = "voice_busy"
    default_message_ar = "الصوت عليه ضغط دلوقتي. اكتب رسالتك وهنرد عليك عادي."


class NoSpeech(ValidationFailed):
    code = "no_speech"
    default_message_ar = "مسمعناش كلام. دوس مطوّل وانت بتتكلم، وقرّب من المايك."


# ------------------------------------------------------------------------------------------------------- engines
class Transcriber(Protocol):
    """Speech → text."""
    @property
    def enabled(self) -> bool: ...

    async def transcribe(self, wav: bytes) -> str: ...


class Speaker(Protocol):
    """Text → speech (a WAV)."""
    async def healthy(self) -> bool: ...

    async def speak(self, text: str) -> bytes: ...


class CohereTranscriber:
    """Cohere's audio transcriptions endpoint (multipart: model, language, file) → {"text": ...}."""

    def __init__(self, settings: VoiceSettings, http: httpx.AsyncClient) -> None:
        self._s = settings
        self._http = http

    @property
    def enabled(self) -> bool:
        return self._s.enabled

    async def transcribe(self, wav: bytes) -> str:
        try:
            r = await self._http.post(
                self._s.stt_url, timeout=self._s.stt_timeout_s,
                headers={"Authorization": f"Bearer {self._s.cohere_api_key.get_secret_value()}"},
                data={"model": self._s.stt_model, "language": "ar"},
                files={"file": ("voice.wav", wav, "audio/wav")})
        except httpx.HTTPError as exc:
            log.warning("stt_unreachable", error=type(exc).__name__)
            raise VoiceUnavailable() from exc
        if r.status_code == 429:
            log.warning("stt_rate_limited")
            raise VoiceBusy()
        if r.status_code != 200:
            log.warning("stt_failed", status=r.status_code)          # never the body: it may echo the request
            raise VoiceUnavailable()
        text = r.json().get("text")
        return text.strip() if isinstance(text, str) else ""


class LocalSpeaker:
    """The voice service (voice_service/server.py): GET /health → {"ready": bool}, POST /speak {"text"} → a WAV."""

    def __init__(self, settings: VoiceSettings, http: httpx.AsyncClient) -> None:
        self._s = settings
        self._http = http

    def _headers(self) -> dict[str, str]:
        key = self._s.tts_key.get_secret_value()
        return {"X-Voice-Key": key} if key else {}

    async def healthy(self) -> bool:
        try:
            r = await self._http.get(f"{self._s.tts_url}/health", headers=self._headers(), timeout=3)
            return r.status_code == 200 and r.json().get("ready") is True
        except (httpx.HTTPError, ValueError):
            return False

    async def speak(self, text: str) -> bytes:
        r = await self._http.post(f"{self._s.tts_url}/speak", json={"text": text}, headers=self._headers(),
                                  timeout=self._s.tts_timeout_s)
        if r.status_code != 200 or not r.content.startswith(b"RIFF"):
            raise VoiceUnavailable(reason=f"voice service answered {r.status_code}")
        return r.content


# ------------------------------------------------------------------------------------------------------- audio / text
def wav_seconds(data: bytes, max_seconds: int) -> float:
    """Input: the uploaded bytes. Output: the recording's length in seconds.
    ValidationFailed: not a WAV, or longer than max_seconds. NoSpeech: shorter than half a second, or silent."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            rate, frames, width, channels = w.getframerate(), w.getnframes(), w.getsampwidth(), w.getnchannels()
            pcm = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise ValidationFailed("التسجيل ده مش مفهوم. سجّل تاني.") from exc
    if rate <= 0 or channels <= 0:
        raise ValidationFailed("التسجيل ده مش مفهوم. سجّل تاني.")
    seconds: float = frames / rate
    if seconds > max_seconds + 1:                      # a second of slack for the browser's timer
        raise ValidationFailed(f"الرسالة الصوتية أطول من {max_seconds} ثانية.")
    if seconds < MIN_SECONDS:
        raise NoSpeech()
    if width == 2 and _rms(pcm) < SILENCE_RMS:
        raise NoSpeech()
    return round(seconds, 1)


def _rms(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if not samples:
        return 0.0
    total: int = sum(s * s for s in samples)
    return float(sqrt(total / len(samples)))


_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MARKS = re.compile(r"[*_`#>|~]+")
_BULLET = re.compile(r"^\s*(?:[-•]|\d+[.)])\s+", re.MULTILINE)
_CODE = re.compile(r"(?<![A-Za-z])([A-Z]{1,3})-(\d{2,4})(?!\d)")   # B-418, RR-001, "وMG-003" (Arabic و glued on)
_END = ".؟?!،:"


def speakable(text: str, max_chars: int) -> str:
    """Input: a reply as the chat shows it (markdown). Output: the words to say — no markdown, one line per thought
    joined with pauses, a unit code read as letters + number ("B-418" → "B 418", "RR-001" → "RR 001"), a long
    figure laid out in parts ("4,200,000" → "4 مليون و200 ألف"), cut after the last full sentence before max_chars."""
    text = _LINK.sub(r"\1", text)
    text = _BULLET.sub("", text)
    text = _MARKS.sub("", text)
    text = say_numbers(_CODE.sub(r"\1 \2", text))
    parts = [" ".join(line.split()) for line in text.splitlines()]
    out = ""
    for part in (p for p in parts if p):
        if out:
            out += " " if out[-1] in _END else "، "
        out += part
    if len(out) <= max_chars:
        return out
    cut = out[:max_chars]
    end = max(cut.rfind(c) for c in ".؟?!")
    return cut[: end + 1] if end >= max_chars // 3 else cut.rsplit(" ", 1)[0] + "…"


# ------------------------------------------------------------------------------------------------------- output
class VoiceStatusOut(BaseModel):
    """Output of GET /chat/voice: what the voice screen may offer right now."""
    listen: bool                                   # the microphone (Cohere key set, the month not used up)
    speak: bool                                    # Daleel's voice (the voice service is up)
    max_seconds: int


class TranscriptOut(BaseModel):
    """Output of POST /chat/voice/transcribe: what the customer said (sent next as a chat message with voice=true)."""
    text: str
    seconds: float


class SpeechOut(BaseModel):
    """Output of the speech job: none (never asked) · waiting (behind another) · working · ready · failed."""
    message_id: int
    state: SpeechState


@dataclass(slots=True)
class _Job:
    state: SpeechState
    at: float


@dataclass(frozen=True, slots=True)
class _Spoken:
    conversation_id: uuid.UUID
    text: str


# ------------------------------------------------------------------------------------------------------- service
class VoiceDesk:
    def __init__(self, db: Database, redis: Redis, clock: Clock, settings: VoiceSettings, audio_dir: Path,
                 stt: Transcriber, tts: Speaker, *, namespace: str = "voice") -> None:
        self._db, self._redis, self._clock, self._s = db, redis, clock, settings
        self._dir = audio_dir
        self._stt, self._tts = stt, tts
        self._ns = namespace
        self._limits = FixedWindowLimiter(redis, namespace)
        self._jobs: dict[int, _Job] = {}
        self._slot = asyncio.Semaphore(1)                         # one voice at a time: one GPU
        self._tasks: set[asyncio.Task[None]] = set()
        self._health: tuple[bool, float] = (False, 0.0)
        self._swept = 0.0

    # ---------------------------------------------------------------------------------------------- status
    async def status(self) -> VoiceStatusOut:
        listen = self._stt.enabled and await self._month_used() < self._s.per_month
        return VoiceStatusOut(listen=listen, speak=await self._speaker_up(), max_seconds=self._s.max_seconds)

    async def _speaker_up(self) -> bool:
        up, at = self._health
        if time.monotonic() - at > HEALTH_TTL_S:
            up = await self._tts.healthy()
            self._health = (up, time.monotonic())
        return up

    def _month_key(self) -> str:
        return f"{self._ns}:month:{self._clock.now_utc():%Y-%m}"

    async def _month_used(self) -> int:
        used = await self._redis.get(self._month_key())
        return int(used or 0)

    # ---------------------------------------------------------------------------------------------- listen
    async def transcribe(self, customer_id: uuid.UUID, wav: bytes) -> TranscriptOut:
        """Input: the customer (from the token) and their recording. Output: what they said.
        Refusals: VoiceUnavailable (no key / Cohere down), ValidationFailed / NoSpeech (the recording),
        RateLimited (their 15 an hour), VoiceBusy (the site's minute or month is used up)."""
        if not self._stt.enabled:
            raise VoiceUnavailable()
        seconds = wav_seconds(wav, self._s.max_seconds)              # a slip or silence costs nothing
        await self._limits.hit(f"customer:{customer_id}", self._s.per_customer_hour, 3600)
        try:
            await self._limits.hit("site:minute", self._s.per_minute, 60)
        except RateLimited as exc:
            raise VoiceBusy() from exc
        key = self._month_key()
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 40 * 86_400, nx=True)
            used, _ = await pipe.execute()
        if int(used) > self._s.per_month:
            raise VoiceBusy()
        text = await self._stt.transcribe(wav)
        if not text:
            raise NoSpeech()
        log.info("voice_transcribed", seconds=seconds, chars=len(text))
        return TranscriptOut(text=text, seconds=seconds)

    # ---------------------------------------------------------------------------------------------- speak
    async def request_speech(self, customer_id: uuid.UUID, message_id: int) -> SpeechOut:
        """Input: the customer and one of Daleel's replies in their chats. Output: the job's state (ready at once when
        the voice was made before). VoiceUnavailable: the voice service is down; VoiceBusy: too many waiting."""
        spoken = await self._message(customer_id, message_id)
        self._forget_old_jobs()
        if self._file(spoken.conversation_id, message_id).exists():
            return SpeechOut(message_id=message_id, state="ready")
        job = self._jobs.get(message_id)
        if job is not None and job.state in ("waiting", "working"):
            return SpeechOut(message_id=message_id, state=job.state)
        if not await self._speaker_up():
            raise VoiceUnavailable()
        waiting = sum(1 for j in self._jobs.values() if j.state == "waiting")
        if waiting >= self._s.tts_waiting and self._slot.locked():
            raise VoiceBusy()
        self._jobs[message_id] = _Job("waiting", time.monotonic())
        task = asyncio.create_task(self._make(message_id, spoken))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._sweep()
        return SpeechOut(message_id=message_id, state="waiting")

    async def speech(self, customer_id: uuid.UUID, message_id: int) -> SpeechOut:
        """The job's state now (the browser polls this)."""
        spoken = await self._message(customer_id, message_id)
        self._forget_old_jobs()
        if self._file(spoken.conversation_id, message_id).exists():
            return SpeechOut(message_id=message_id, state="ready")
        job = self._jobs.get(message_id)
        return SpeechOut(message_id=message_id, state=job.state if job else "none")

    async def audio(self, customer_id: uuid.UUID, message_id: int) -> Path:
        """The reply's WAV. NotFound when it isn't theirs or isn't made (yet / any more)."""
        spoken = await self._message(customer_id, message_id)
        path = self._file(spoken.conversation_id, message_id)
        if not path.exists():
            raise NotFound("الصوت ده مش موجود.", message_id=message_id)
        return path

    async def _make(self, message_id: int, spoken: _Spoken) -> None:
        try:
            async with self._slot:
                self._jobs[message_id] = _Job("working", time.monotonic())
                started = time.monotonic()
                wav = await self._tts.speak(speakable(spoken.text, self._s.speak_chars))
                path = self._file(spoken.conversation_id, message_id)
                path.parent.mkdir(parents=True, exist_ok=True)
                part = path.with_suffix(".part")
                part.write_bytes(wav)
                part.replace(path)                                    # never a half-written file served as ready
                await self._mark_spoken(message_id)
                self._jobs.pop(message_id, None)
                log.info("voice_spoken", message_id=message_id, seconds=round(time.monotonic() - started, 1))
        except Exception:
            log.exception("voice_speak_failed", message_id=message_id)
            self._jobs[message_id] = _Job("failed", time.monotonic())
            self._health = (False, 0.0)                               # ask the service again next time

    async def _mark_spoken(self, message_id: int) -> None:
        """display.spoken = true: the chat offers "اسمعه تاني" under this reply."""
        async with self._db.session() as s:
            m = await s.get(Message, message_id)
            if m is not None:
                m.display = {**(m.display or {}), "spoken": True}
                await s.commit()

    async def _message(self, customer_id: uuid.UUID, message_id: int) -> _Spoken:
        async with self._db.session() as s:
            row = (await s.execute(
                select(Message.conversation_id, Message.content, Message.role)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .join(Lead, Lead.id == Conversation.lead_id)
                .where(Message.id == message_id, Lead.customer_id == customer_id))).first()
        if row is None or row.role not in _SPOKEN_ROLES or not row.content.strip():
            raise NotFound("الرسالة دي مش موجودة.", message_id=message_id)
        return _Spoken(row.conversation_id, row.content)

    def _file(self, conversation_id: uuid.UUID, message_id: int) -> Path:
        return self._dir / conversation_id.hex / f"{message_id}.wav"

    def _forget_old_jobs(self) -> None:
        now = time.monotonic()
        for mid in [m for m, j in self._jobs.items() if j.state == "failed" and now - j.at > FAILED_TTL_S]:
            del self._jobs[mid]

    def _sweep(self) -> None:
        """Voice files older than keep_days are deleted (at most once an hour, on a new request)."""
        now = time.monotonic()
        if now - self._swept < SWEEP_EVERY_S or not self._dir.exists():
            return
        self._swept = now
        oldest = time.time() - self._s.keep_days * 86_400
        for path in self._dir.glob("*/*.wav"):
            try:
                if path.stat().st_mtime < oldest:
                    path.unlink()
            except OSError:
                continue
        for folder in self._dir.iterdir():
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()

    # ---------------------------------------------------------------------------------------------- erase
    async def forget(self, conversation_ids: tuple[uuid.UUID, ...]) -> None:
        """The erased customer's conversations: their voice files go too."""
        for cid in conversation_ids:
            folder = self._dir / cid.hex
            if folder.is_dir():
                for path in folder.iterdir():
                    path.unlink(missing_ok=True)
                folder.rmdir()

    async def drain(self, timeout_s: float) -> None:
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=timeout_s)
