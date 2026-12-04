"""Talking to Daleel over HTTP (batch V1): what the voice screen may offer, a recording turned into text (fake Cohere),
every refusal and limit, a reply's voice made as a job (fake voice service) and played again, the "صوت" label in the
customer's chat and the team's view, and the voice files erased with the customer. Real MySQL + Redis."""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from daleel.agent.chat import ChatService
from daleel.agent.runner import TurnRunner
from daleel.api.app import create_app
from daleel.api.container import Container, build_container
from daleel.core.config import ApiSettings, AuthSettings, VoiceSettings, get_settings
from daleel.db.models import Conversation, Message
from daleel.db.session import Database
from daleel.domain.enums import MessageRole, SessionSubject
from daleel.services.leads import ProjectDirectory, ensure_lead
from tests.integration.agent.support import make_customer
from tests.integration.api.test_customers_desk_api import rep
from tests.unit.services.test_voice import make_wav

CHAT = "/api/v1/chat"
HEARD = "عاوز شقة تلات أوض في حدود ستة مليون"
REPLY = "عندي ليك **شقة** في عمارة B-418، مساحتها 145 متر.\n- تلات أوض\n- حمامين"


@dataclass
class FakeEars:
    """Cohere, recorded: what it "heard" and how many times it was called."""
    heard: str = HEARD
    enabled: bool = True
    calls: int = 0

    async def transcribe(self, wav: bytes) -> str:
        self.calls += 1
        return self.heard


@dataclass
class FakeVoice:
    """The voice service, recorded. `gate` holds a voice until the test lets it finish."""
    up: bool = True
    fail: bool = False
    said: list[str] = field(default_factory=list)
    gate: asyncio.Event | None = None

    async def healthy(self) -> bool:
        return self.up

    async def speak(self, text: str) -> bytes:
        self.said.append(text)
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("the GPU ran out of memory")
        return make_wav(0.6)


class NoTurns:
    """The history needs no agent; erasing a customer asks it to forget their chats' memory."""
    async def forget(self, thread_ids: tuple[str, ...]) -> None:
        return None


@dataclass
class VoiceApi:
    http: AsyncClient
    container: Container
    db: Database
    ears: FakeEars
    voice: FakeVoice
    audio_dir: Path

    async def customer(self, n: int) -> tuple[uuid.UUID, dict[str, str]]:
        customer_id = await make_customer(self.db, "سلمى", n)
        issued = await self.container.sessions.open(SessionSubject.CUSTOMER, customer_id, None, "pytest", None)
        return customer_id, {"Authorization": f"Bearer {issued.access.token}"}

    async def chat_with_reply(self, customer_id: uuid.UUID) -> tuple[uuid.UUID, int, int]:
        """A conversation: the customer's message, then Daleel's reply → (conversation, customer msg, reply)."""
        project_id = await ProjectDirectory(self.db, self.container.settings.app.project_code).project_id()
        lead_id = await ensure_lead(self.db, customer_id, project_id)
        now = datetime.now(UTC)
        async with self.db.session() as s:
            chat = Conversation(lead_id=lead_id, thread_id=uuid.uuid4().hex, last_message_at=now)
            s.add(chat)
            await s.flush()
            asked = Message(conversation_id=chat.id, role=MessageRole.CUSTOMER, content=HEARD, created_at=now)
            answered = Message(conversation_id=chat.id, role=MessageRole.ASSISTANT, content=REPLY, created_at=now,
                               display={"cards": [], "suggestions": [], "awaiting_confirmation": False})
            s.add_all([asked, answered])
            await s.commit()
            return chat.id, asked.id, answered.id

    async def transcribe(self, headers: dict[str, str], wav: bytes) -> Any:
        return await self.http.post(f"{CHAT}/voice/transcribe", headers={**headers, "Content-Type": "audio/wav"},
                                    content=wav)

    async def wait_for(self, headers: dict[str, str], message_id: int, state: str) -> None:
        for _ in range(100):
            r = await self.http.get(f"{CHAT}/messages/{message_id}/speech", headers=headers)
            if r.json()["state"] == state:
                return
            await asyncio.sleep(0.02)
        raise AssertionError(f"speech never became {state}: {r.json()}")


@pytest.fixture
async def voice_api(seeded_db: Database, tmp_path: Path) -> AsyncIterator[VoiceApi]:
    base = get_settings()
    settings = base.model_copy(update={
        "auth": AuthSettings(jwt_secret=SecretStr("v" * 48)),
        "api": ApiSettings(allowed_origins=["http://localhost:5173"], cookie_secure=False),
        "app": base.app.model_copy(update={"data_dir": tmp_path}),
        "voice": VoiceSettings(max_seconds=10, per_customer_hour=4, per_minute=100, per_month=6, tts_waiting=1)})
    redis = Redis.from_url(settings.redis.url(settings.redis.cache_db))
    try:
        await redis.ping()
    except (RedisConnectionError, OSError):
        await redis.aclose()
        pytest.skip("Redis is not running")
    ns = f"test-voice-{uuid.uuid4().hex[:8]}"
    ears, voice = FakeEars(), FakeVoice()
    container = build_container(settings, db=seeded_db, redis=redis, namespace=ns, voice=(ears, voice))
    history = ChatService(cast(TurnRunner, NoTurns()), container.cards, seeded_db, redis, namespace=f"{ns}:chat")
    async with AsyncClient(transport=ASGITransport(app=create_app(settings, container, history)),
                           base_url="http://test") as client:
        yield VoiceApi(client, container, seeded_db, ears, voice, tmp_path / "voice")
    await container.voice.drain(2)
    async for key in redis.scan_iter(f"{ns}:*"):
        await redis.delete(key)
    await container.http.aclose()
    await redis.aclose()


# ------------------------------------------------------------------------------------------------ listen
async def test_a_recording_becomes_text(voice_api: VoiceApi) -> None:
    _, salma = await voice_api.customer(1)
    assert (await voice_api.http.get(f"{CHAT}/voice")).status_code == 401                  # signed-in customers only
    status = (await voice_api.http.get(f"{CHAT}/voice", headers=salma)).json()
    assert status == {"listen": True, "speak": True, "max_seconds": 10}

    r = await voice_api.transcribe(salma, make_wav(2.0))
    assert r.status_code == 200, r.text
    assert r.json() == {"text": HEARD, "seconds": 2.0} and voice_api.ears.calls == 1
    assert not voice_api.audio_dir.exists()                                                 # the recording isn't kept


async def test_slips_silence_and_bad_files_never_reach_cohere(voice_api: VoiceApi) -> None:
    _, salma = await voice_api.customer(1)
    for wav, code in ((make_wav(0.2), "no_speech"), (make_wav(2.0, loud=False), "no_speech"),
                      (b"not a wav", "validation_failed"), (make_wav(12.0), "validation_failed")):
        r = await voice_api.transcribe(salma, wav)
        assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
    assert (await voice_api.transcribe(salma, b"")).status_code == 422
    assert voice_api.ears.calls == 0                                                        # nothing was spent

    voice_api.ears.heard = ""                                                               # Cohere heard nothing
    r = await voice_api.transcribe(salma, make_wav(1.0))
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_speech"


async def test_the_limits_per_customer_and_per_month(voice_api: VoiceApi) -> None:
    _, salma = await voice_api.customer(1)
    _, nour = await voice_api.customer(2)
    for _ in range(4):
        assert (await voice_api.transcribe(salma, make_wav(1.0))).status_code == 200
    r = await voice_api.transcribe(salma, make_wav(1.0))
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"   # her 4 an hour (test)

    for _ in range(2):                                                                      # the site's 5th, 6th
        assert (await voice_api.transcribe(nour, make_wav(1.0))).status_code == 200
    r = await voice_api.transcribe(nour, make_wav(1.0))
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_busy"     # the month is used up
    assert (await voice_api.http.get(f"{CHAT}/voice", headers=nour)).json()["listen"] is False


async def test_no_cohere_key_means_no_microphone(voice_api: VoiceApi) -> None:
    _, salma = await voice_api.customer(1)
    voice_api.ears.enabled = False
    assert (await voice_api.http.get(f"{CHAT}/voice", headers=salma)).json()["listen"] is False
    r = await voice_api.transcribe(salma, make_wav(1.0))
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_unavailable"


# ------------------------------------------------------------------------------------------------ speak
async def test_a_reply_is_spoken_once_and_played_again(voice_api: VoiceApi) -> None:
    salma_id, salma = await voice_api.customer(1)
    chat_id, _, reply_id = await voice_api.chat_with_reply(salma_id)
    speech = f"{CHAT}/messages/{reply_id}/speech"
    assert (await voice_api.http.get(speech, headers=salma)).json() == {"message_id": reply_id, "state": "none"}

    voice_api.voice.gate = asyncio.Event()
    r = await voice_api.http.post(speech, headers=salma)
    assert r.status_code == 200 and r.json()["state"] == "waiting"
    await voice_api.wait_for(salma, reply_id, "working")
    assert (await voice_api.http.post(speech, headers=salma)).json()["state"] == "working"  # asked twice: one job
    voice_api.voice.gate.set()
    await voice_api.wait_for(salma, reply_id, "ready")
    assert voice_api.voice.said == ["عندي ليك شقة في عمارة B 418، مساحتها 145 متر. تلات أوض، حمامين"]

    audio = await voice_api.http.get(f"{speech}/audio", headers=salma)
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert audio.content.startswith(b"RIFF")
    assert (voice_api.audio_dir / chat_id.hex / f"{reply_id}.wav").exists()
    assert (await voice_api.http.post(speech, headers=salma)).json()["state"] == "ready"    # made once
    assert len(voice_api.voice.said) == 1

    page = (await voice_api.http.get(f"{CHAT}/conversations/{chat_id}/messages", headers=salma)).json()
    assert [m["spoken"] for m in page["messages"] if m["role"] == "assistant"] == [True]   # "اسمعه تاني"


async def test_only_the_owner_and_only_daleels_replies(voice_api: VoiceApi) -> None:
    salma_id, salma = await voice_api.customer(1)
    _, nour = await voice_api.customer(2)
    _, asked_id, reply_id = await voice_api.chat_with_reply(salma_id)
    for path in (f"{CHAT}/messages/{reply_id}/speech", f"{CHAT}/messages/{reply_id}/speech/audio"):
        assert (await voice_api.http.get(path, headers=nour)).status_code == 404            # not her chat
    assert (await voice_api.http.post(f"{CHAT}/messages/{reply_id}/speech", headers=nour)).status_code == 404
    assert (await voice_api.http.post(f"{CHAT}/messages/{asked_id}/speech", headers=salma)).status_code == 404
    assert (await voice_api.http.get(f"{CHAT}/messages/{reply_id}/speech/audio", headers=salma)).status_code == 404


async def test_a_busy_or_broken_voice_service(voice_api: VoiceApi) -> None:
    salma_id, salma = await voice_api.customer(1)
    replies = [(await voice_api.chat_with_reply(salma_id))[2] for _ in range(3)]

    voice_api.voice.gate = asyncio.Event()
    assert (await voice_api.http.post(f"{CHAT}/messages/{replies[0]}/speech", headers=salma)).status_code == 200
    await voice_api.wait_for(salma, replies[0], "working")
    assert (await voice_api.http.post(f"{CHAT}/messages/{replies[1]}/speech", headers=salma)).json()["state"] \
        == "waiting"                                                                        # 1 may wait (test)
    r = await voice_api.http.post(f"{CHAT}/messages/{replies[2]}/speech", headers=salma)
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_busy"

    voice_api.voice.fail = True
    voice_api.voice.gate.set()
    await voice_api.wait_for(salma, replies[0], "failed")
    await voice_api.wait_for(salma, replies[1], "failed")

    voice_api.voice.up = False
    r = await voice_api.http.post(f"{CHAT}/messages/{replies[2]}/speech", headers=salma)
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_unavailable"
    assert (await voice_api.http.get(f"{CHAT}/voice", headers=salma)).json()["speak"] is False


# ------------------------------------------------------------------------------------------------ the chat
async def test_a_spoken_message_is_labelled_for_the_customer_and_the_team(voice_api: VoiceApi) -> None:
    salma_id, salma = await voice_api.customer(1)
    chat_id, asked_id, reply_id = await voice_api.chat_with_reply(salma_id)
    service = cast(ChatService, voice_api.http._transport.app.state.chat)  # type: ignore[attr-defined]
    await service.mark_voice(chat_id, reply_id)

    page = (await voice_api.http.get(f"{CHAT}/conversations/{chat_id}/messages", headers=salma)).json()
    assert [(m["role"], m["voice"]) for m in page["messages"]] == [("customer", True), ("assistant", False)]

    _, nour = await rep(voice_api, "نور حسن", "01011111111")  # type: ignore[arg-type]
    lines = (await voice_api.http.get(f"/api/v1/staff/customers/{salma_id}/chats/{chat_id}", headers=nour)).json()
    assert [(line["role"], line["voice"]) for line in lines["lines"]] == [("customer", True), ("assistant", False)]
    async with voice_api.db.session() as s:
        asked = await s.get(Message, asked_id)
    assert asked is not None and asked.display == {"voice": True}


async def test_erasing_the_customer_deletes_daleels_voice(voice_api: VoiceApi) -> None:
    salma_id, salma = await voice_api.customer(1)
    chat_id, _, reply_id = await voice_api.chat_with_reply(salma_id)
    await voice_api.http.post(f"{CHAT}/messages/{reply_id}/speech", headers=salma)
    await voice_api.wait_for(salma, reply_id, "ready")
    assert (voice_api.audio_dir / chat_id.hex).is_dir()

    _, admin = await rep(voice_api, "محمد واصف", "01000000002", admin=True)  # type: ignore[arg-type]
    erase = f"/api/v1/staff/customers/{salma_id}/erase"
    phone = (await voice_api.http.get(erase, headers=admin)).json()["phone"]
    assert (await voice_api.http.post(erase, headers=admin, json={"confirm": phone})).status_code == 204
    assert not (voice_api.audio_dir / chat_id.hex).exists()
