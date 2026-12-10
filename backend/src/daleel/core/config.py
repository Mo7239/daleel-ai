"""Typed application settings — the ONE place configuration is read.

Every other module receives settings through `get_settings()` (or dependency injection), never via os.environ.
Settings are grouped by concern; each group maps to an env prefix with "__" as the nested delimiter:
    DB__HOST=...   →  settings.db.host
"""
from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, SecretStr, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from daleel.domain.enums import ContactKind

BACKEND_DIR = Path(__file__).resolve().parents[3]          # .../backend


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class VectorProvider(StrEnum):
    QDRANT = "qdrant"
    PINECONE = "pinecone"


class LLMProvider(StrEnum):
    OPENAI = "openai"


class Fusion(StrEnum):
    """How the rankings of the query texts (rewrite + the customer's words) are merged into one order."""
    MAX = "max"                                           # by the best cosine any text reached
    RRF = "rrf"                                           # reciprocal rank fusion: by rank in each text's list


class Rerank(StrEnum):
    """Whether retrieved passages are re-graded before they are returned."""
    NONE = "none"                                         # the fused order as it is
    LLM = "llm"                                           # an LLM grades each passage 0-3 (see rag/rerank.py)


# ---------------------------------------------------------------- groups
class AppSettings(BaseModel):
    env: Environment = Environment.LOCAL
    name: str = "Daleel AI"
    debug: bool = False
    timezone: str = "Africa/Cairo"
    log_level: str = "INFO"
    log_json: bool = False
    data_dir: Path = BACKEND_DIR.parent / "data"          # master facts, documents (outside the code)
    project_code: str = "DALEEL"                          # the project this deployment sells

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:              # a KeyError → re-raise as ValueError so pydantic reports it
            raise ValueError(f"unknown timezone: {v}") from exc
        return v

    @field_validator("log_level")
    @classmethod
    def _valid_level(cls, v: str) -> str:
        v = v.upper()
        if v not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level: {v}")
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


class DatabaseSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = 3306
    name: str = "daleel"
    user: str = "daleel"
    password: SecretStr = SecretStr("")
    root_password: SecretStr = SecretStr("")              # only for docker-compose; the app never uses it
    pool_size: int = Field(10, ge=1, le=100)
    max_overflow: int = Field(20, ge=0, le=200)
    echo: bool = False

    @computed_field                                       # type: ignore[prop-decorator]
    @property
    def url(self) -> str:
        """Async SQLAlchemy URL (asyncmy driver). utf8mb4 is required for Arabic."""
        pwd = quote_plus(self.password.get_secret_value())
        return f"mysql+asyncmy://{self.user}:{pwd}@{self.host}:{self.port}/{self.name}?charset=utf8mb4"


class RedisSettings(BaseModel):
    """Redis 8 (JSON + Search built in). Conversation checkpoints MUST live in DB 0: Redis Search indexes only work
    there, and the LangGraph checkpointer finds checkpoints through those indexes."""
    host: str = "127.0.0.1"
    port: int = 6379
    password: SecretStr = SecretStr("")
    checkpoint_db: int = 0                                # fixed: see the docstring
    cache_db: int = 1
    broker_db: int = 2
    checkpoint_ttl_days: int = Field(30, ge=1, le=365)    # a conversation idle this long is forgotten by Redis

    def url(self, db: int) -> str:
        pwd = self.password.get_secret_value()
        auth = f":{quote_plus(pwd)}@" if pwd else ""
        return f"redis://{auth}{self.host}:{self.port}/{db}"

    @model_validator(mode="after")
    def _dbs(self) -> RedisSettings:
        if self.checkpoint_db != 0:
            raise ValueError("REDIS__CHECKPOINT_DB must be 0 (Redis Search indexes only work in DB 0)")
        if len({self.cache_db, self.checkpoint_db, self.broker_db}) != 3:
            raise ValueError("cache, checkpoint and broker must use different Redis DBs")
        return self


class VectorSettings(BaseModel):
    provider: VectorProvider = VectorProvider.QDRANT
    qdrant_url: str = "http://127.0.0.1:6333"
    # local mode: Qdrant runs embedded inside our process and stores vectors in this folder (no server needed).
    # Empty → use qdrant_url (a Qdrant server / Docker / Qdrant Cloud).
    qdrant_path: str = ""
    qdrant_api_key: SecretStr | None = None
    pinecone_api_key: SecretStr | None = None
    collection: str = "daleel_chunks"

    @model_validator(mode="after")
    def _provider_has_credentials(self) -> VectorSettings:
        if self.provider is VectorProvider.PINECONE and not (
            self.pinecone_api_key and self.pinecone_api_key.get_secret_value()
        ):
            raise ValueError("VECTOR__PINECONE_API_KEY is required when VECTOR__PROVIDER=pinecone")
        return self


class RagSettings(BaseModel):
    """Knowledge retrieval. Chunk sizes are tokens; `min_score` is calibrated by the evaluation script (3.A.4)."""
    poppler_bin: str = ""                                 # folder with pdftohtml/pdftotext; empty = use PATH
    chunk_target_tokens: int = Field(400, ge=100, le=2000)
    chunk_max_tokens: int = Field(600, ge=150, le=4000)   # a section is only split when longer than this
    chunk_overlap: float = Field(0.15, ge=0, le=0.5)
    retrieve_k: int = Field(8, ge=1, le=50)               # candidates fetched from the vector store
    return_k: int = Field(3, ge=1, le=10)                 # passages handed to the agent
    min_score: float = Field(0.0, ge=-1, le=1)            # below → no_source
    section_max_tokens: int = Field(1200, ge=200, le=8000)  # a split section up to this size is returned whole
    fusion: Fusion = Fusion.MAX                           # ORDER only; the score shown and gated stays cosine
    rrf_k: int = Field(60, ge=1, le=1000)                 # RRF damping: small = top ranks dominate
    rerank: Rerank = Rerank.NONE                          # ORDER and filter only; the score shown stays cosine
    rerank_model: str = "gpt-6-luna"
    rerank_pool: int = Field(8, ge=1, le=20)              # passages the reranker grades (return_k come out)
    rerank_min_relevance: int = Field(1, ge=0, le=3)      # graded below → dropped (never all: see apply_relevance)
    rerank_timeout_s: float = Field(4, gt=0, le=30)       # slower → the fused order is used

    @model_validator(mode="after")
    def _sizes(self) -> RagSettings:
        if self.chunk_target_tokens > self.chunk_max_tokens:
            raise ValueError("chunk_target_tokens must be <= chunk_max_tokens")
        if self.return_k > self.retrieve_k:
            raise ValueError("return_k must be <= retrieve_k")
        if self.rerank_pool < self.return_k:
            raise ValueError("rerank_pool must be >= return_k")
        if self.section_max_tokens < self.chunk_max_tokens:
            raise ValueError("section_max_tokens must be >= chunk_max_tokens")
        return self


class LLMSettings(BaseModel):
    provider: LLMProvider = LLMProvider.OPENAI
    api_key: SecretStr = SecretStr("")
    agent_model: str = "gpt-6.2-sol"                      # the sales agent (tools + replies)
    summary_model: str = "gpt-6-luna"                     # compacting long conversations: an easy job, cheap model
    embedding_model: str = "text-embedding-3-large"
    embedding_dims: int = Field(1024, ge=64, le=3072)
    timeout_s: float = Field(60, gt=0)                    # one model call (reasoning models think first)
    max_retries: int = Field(3, ge=0, le=10)


class ReasoningEffort(StrEnum):
    """How long a reasoning model thinks before answering: more = slower, usually more careful. OpenAI's guidance
    for the GPT-6 models: start with medium; `none` is rejected, and `minimal` should become `low`."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AgentSettings(BaseModel):
    """The sales agent's turn: what the model sees, how long it may work, how the memory is compacted."""
    keep_turns: int = Field(8, ge=2, le=30)               # turns the model sees verbatim (the rest = summary)
    compact_after_turns: int = Field(12, ge=3, le=60)     # turns kept in Redis before the oldest are summarised
    max_model_steps: int = Field(6, ge=2, le=15)          # model calls per turn (the last one may not use tools)
    max_tool_calls: int = Field(10, ge=1, le=30)          # tool calls per turn
    turn_timeout_s: float = Field(90, gt=0, le=300)
    max_message_chars: int = Field(2000, ge=100, le=10000)
    lock_ttl_s: int = Field(120, ge=10, le=600)           # one turn (or compaction) per conversation at a time
    lock_wait_s: float = Field(10, ge=0, le=60)           # a second message waits this long, then 409
    temperature: float = Field(0.2, ge=0, le=1)           # ignored by reasoning models
    reasoning_effort: ReasoningEffort | None = None       # reasoning models only; None = the model's default

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _empty_is_default(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v      # "AGENT__REASONING_EFFORT=" in .env

    @model_validator(mode="after")
    def _window(self) -> AgentSettings:
        if self.compact_after_turns <= self.keep_turns:
            raise ValueError("compact_after_turns must be greater than keep_turns")
        if self.lock_ttl_s <= self.turn_timeout_s:              # a lock must outlive the turn it protects
            raise ValueError("lock_ttl_s must be greater than turn_timeout_s")
        return self


class AuthSettings(BaseModel):
    """Logins, sessions and verification codes — customers and staff alike.

    A session is one login on one device. Its refresh token changes on every use (rotation); a used one coming back
    means it was copied, so the whole session ends. The access token lives minutes and names its session, so ending
    a session (logout, password change, disabled staff) locks it out at once, not when the token expires.
    """
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = Field(15, ge=5, le=60)
    refresh_token_days: int = Field(14, ge=1, le=60)      # a session unused this long ends (each refresh extends it)
    session_max_days: int = Field(90, ge=1, le=365)       # ... and no session outlives this, used or not
    refresh_reuse_grace_s: int = Field(20, ge=0, le=120)  # two tabs refreshing together: the loser is NOT a thief
    max_login_attempts: int = Field(5, ge=1, le=20)       # wrong passwords in a row → the account locks ...
    lockout_minutes: int = Field(15, ge=1, le=1440)       # ... for this long
    # verification codes (OTP)
    otp_ttl_minutes: int = Field(10, ge=1, le=60)
    otp_max_attempts: int = Field(5, ge=1, le=10)         # wrong codes → the code dies; a new one must be sent
    otp_resend_seconds: int = Field(60, ge=10, le=600)
    otp_per_destination_hourly: int = Field(5, ge=1, le=50)   # codes one phone/email may receive per hour
    otp_per_ip_hourly: int = Field(10, ge=1, le=200)          # codes one IP may request per hour (SMS pumping)
    signup_ttl_minutes: int = Field(30, ge=5, le=1440)    # an unconfirmed signup is forgotten after this
    # contacts we can actually send a code to. Demo: email only (free). Add "phone" once an SMS sender is live.
    verify_contacts: list[ContactKind] = [ContactKind.EMAIL]

    @model_validator(mode="after")
    def _consistent(self) -> AuthSettings:
        if not self.verify_contacts:
            raise ValueError("AUTH__VERIFY_CONTACTS needs at least one contact kind (nobody could sign up)")
        if self.session_max_days < self.refresh_token_days:
            raise ValueError("session_max_days must be >= refresh_token_days")
        if self.signup_ttl_minutes < self.otp_ttl_minutes:
            raise ValueError("signup_ttl_minutes must be >= otp_ttl_minutes (the code would outlive the signup)")
        return self


class ApiSettings(BaseModel):
    """The HTTP API. Cookies carry only the refresh token; the access token lives in the page's memory."""
    allowed_origins: list[str] = ["http://localhost:5173", "http://localhost:5174"]   # dev: customer site, team
    cookie_secure: bool = True                # HTTPS only. Set false ONLY for local http://localhost
    trust_proxy: bool = False                 # behind Cloudflare/a proxy: take the client IP from X-Forwarded-For
    docs: bool = True                         # /docs; always off in staging/production (see Settings guards)

    @field_validator("allowed_origins")
    @classmethod
    def _no_wildcard(cls, v: list[str]) -> list[str]:
        if not v or any(o == "*" or o.endswith("/") for o in v):
            raise ValueError("API__ALLOWED_ORIGINS: exact origins like https://daleel.example (no '*', no trailing /)")
        return v


class EmailSettings(BaseModel):
    """Transactional email through Resend (free tier). Empty key → codes are printed to the log (local only)."""
    resend_api_key: SecretStr = SecretStr("")
    from_address: str = "دليل <onboarding@resend.dev>"     # without a verified domain Resend only delivers to you
    site_url: str = "http://localhost:5173"                 # links inside emails ("sign in", "reset password")
    timeout_s: float = Field(10, gt=0, le=60)

    @property
    def enabled(self) -> bool:
        return bool(self.resend_api_key.get_secret_value())


class CaptchaSettings(BaseModel):
    """Cloudflare Turnstile in front of everything that sends a code or checks a password.

    Cloudflare's published TEST secrets: 1x0000000000000000000000000000000AA always passes,
    2x0000000000000000000000000000000AA always fails — fine for local work and the demo rehearsal."""
    enabled: bool = False
    turnstile_secret: SecretStr = SecretStr("")
    timeout_s: float = Field(5, gt=0, le=30)

    @model_validator(mode="after")
    def _secret_when_on(self) -> CaptchaSettings:
        if self.enabled and not self.turnstile_secret.get_secret_value():
            raise ValueError("CAPTCHA__TURNSTILE_SECRET is required when CAPTCHA__ENABLED=true")
        return self


class LangSmithSettings(BaseModel):
    enabled: bool = False
    api_key: SecretStr | None = None
    project: str = "daleel-local"


class BookingSettings(BaseModel):
    """Viewing-booking rules. Opening hours mirror the sales center in master_facts.json."""
    open_hour: int = Field(10, ge=0, le=23)               # first slot starts 10:00 (Cairo)
    close_hour: int = Field(18, ge=1, le=24)              # last slot ends 18:00
    slot_minutes: int = Field(60, ge=15, le=240)
    capacity_per_slot: int = Field(3, ge=1, le=50)        # parallel viewings (sales reps on duty)
    closed_weekdays: list[int] = [4]                      # Python weekday(): Monday=0 … Friday=4
    min_notice_hours: int = Field(2, ge=0, le=72)         # can't book a slot starting sooner than this
    horizon_days: int = Field(14, ge=1, le=60)            # how far ahead customers may book
    max_active_per_customer: int = Field(3, ge=1, le=20)  # upcoming viewings one customer may hold
    change_cutoff_hours: int = Field(2, ge=0, le=72)      # move a viewing only this long before it (cancel: any time)

    @model_validator(mode="after")
    def _hours(self) -> BookingSettings:
        if self.close_hour * 60 - self.open_hour * 60 < self.slot_minutes:
            raise ValueError("opening hours are shorter than one slot")
        if any(d not in range(7) for d in self.closed_weekdays):
            raise ValueError("closed_weekdays must be 0..6 (Monday=0)")
        return self


class CrmSettings(BaseModel):
    """Handoff SLAs and the hot-lead rule (master_facts: HL-2026-07). SLA hours are the sales center's WORKING
    hours (BookingSettings opening hours and days): a 4-hour ticket opened Friday night is due Saturday 14:00."""
    sla_high_hours: int = Field(2, ge=1, le=72)           # hot lead, complaint
    sla_normal_hours: int = Field(4, ge=1, le=72)         # human requested, discount, price conflict, no source
    sla_review_hours: int = Field(24, ge=1, le=168)       # legal question, data deletion (need a specialist)
    data_deletion_days: int = Field(30, ge=1, le=90)      # the specialised department deletes the data within this
    hot_lead_min_signals: int = Field(3, ge=1, le=5)
    hot_lead_timeline_months: int = Field(3, ge=1, le=24) # "buying within N months" counts as a signal
    hot_lead_recent_hours: int = Field(48, ge=1, le=720)  # "engaged recently" window
    hot_lead_rule_version: str = "HL-2026-07"


class LeadScoreSettings(BaseModel):
    """The ML lead score (batch L1): who is likely to reserve or buy soon. It ranks leads for the sales team; the
    hot-lead RULE above stays the company's commitment. The bands are a share of the active leads AND a floor on the
    probability: the team gets about as many hot leads as it can call, and never a "hot" lead that is not."""
    models_dir: str = "models/lead_score"                 # one folder per trained version (outside git)
    horizon_days: int = Field(30, ge=7, le=90)            # "will reserve or buy within N days"
    hot_share: float = Field(0.10, gt=0, lt=1)            # hot: the top 10% of active leads …
    hot_min_probability: float = Field(0.15, gt=0, lt=1)  # … whose probability is at least 15%
    warm_share: float = Field(0.30, gt=0, lt=1)           # warm: the next ones down to the top 30% …
    warm_min_probability: float = Field(0.05, gt=0, lt=1) # … with at least 5%
    active_days: int = Field(30, ge=7, le=365)            # a lead with no activity for longer is not scored
    every_minutes: int = Field(60, ge=0, le=1440)         # the API scores the active leads this often (0: never)


class MediaSettings(BaseModel):
    """Unit photos and videos. The database keeps a storage KEY (unit_media.uri), never a full URL: moving to cloud
    storage later changes the store, not the data. Photos are resized once, when they are added."""
    local_dir: Path = BACKEND_DIR / "media"               # where the files live (the demo: on this computer)
    public_path: str = "/media"                           # the API serves local_dir here (Vite forwards it)
    card_width: int = Field(640, ge=200, le=1200)         # the card's cover: light enough for a page of 12
    large_width: int = Field(1600, ge=800, le=3000)       # the unit page's gallery
    webp_quality: int = Field(82, ge=40, le=100)
    max_image_mb: int = Field(15, ge=1, le=50)
    max_video_mb: int = Field(300, ge=10, le=2000)
    max_video_seconds: int = Field(360, ge=10, le=3600)   # 6 minutes (the rule agreed for units)
    max_photos: int = Field(6, ge=1, le=12)
    max_tour_mb: int = Field(150, ge=10, le=1000)          # one layout's ZIP: its plan + a 360° per room (batch T1)


class VoiceSettings(BaseModel):
    """Talking to Daleel (batch V1). Speech → text: Cohere Transcribe Arabic through Cohere's API (a free trial key:
    5 a minute, 1,000 calls a month across all of Cohere). Text → speech: VoiceTut-TTS in the local voice service
    (voice_service/, its own Python environment with PyTorch). No Cohere key → the microphone isn't offered."""
    cohere_api_key: SecretStr = SecretStr("")
    stt_url: str = "https://api.cohere.com/v2/audio/transcriptions"
    stt_model: str = "cohere-transcribe-arabic-07-2026"
    stt_timeout_s: float = Field(30, gt=0, le=120)
    tts_url: str = "http://127.0.0.1:8100"                # the voice service (listens on this computer only)
    tts_key: SecretStr = SecretStr("")                    # the same VOICE_KEY the voice service was started with
    tts_timeout_s: float = Field(240, gt=0, le=900)       # a long reply on a laptop GPU takes ~1 minute
    max_seconds: int = Field(60, ge=5, le=300)            # one voice message
    per_customer_hour: int = Field(15, ge=1, le=500)
    per_minute: int = Field(5, ge=1, le=100)              # the whole site (Cohere's trial limit)
    per_month: int = Field(950, ge=1, le=1_000_000)       # the whole site: under Cohere's 1,000, with a margin
    tts_waiting: int = Field(3, ge=0, le=50)              # replies waiting for their voice behind the one being made
    speak_chars: int = Field(600, ge=100, le=2000)        # a longer reply is spoken up to its last sentence before this
    keep_days: int = Field(7, ge=1, le=90)                # Daleel's voice files ("اسمعه تاني"), then deleted

    @property
    def enabled(self) -> bool:
        return bool(self.cohere_api_key.get_secret_value())


class SupportSettings(BaseModel):
    """الدعم الفني (batch S1): when the team answers the support chat (Cairo time), and its limits."""
    open_hour: int = Field(9, ge=0, le=23)                # 9 AM
    close_hour: int = Field(18, ge=1, le=24)              # 6 PM
    closed_weekdays: list[int] = [4]                      # Python weekday(): Friday=4 (same as the sales center)
    max_chars: int = Field(2000, ge=100, le=10_000)       # one message
    per_customer: int = Field(20, ge=1, le=500)           # messages a customer may send …
    per_customer_window_s: int = Field(600, ge=10, le=86_400)   # … in this window
    typing_ttl_s: int = Field(6, ge=2, le=60)             # "بيكتب…" lasts this long after the last keystroke

    @model_validator(mode="after")
    def _hours(self) -> SupportSettings:
        if self.close_hour <= self.open_hour:
            raise ValueError("support closes before it opens")
        if any(d not in range(7) for d in self.closed_weekdays):
            raise ValueError("closed_weekdays must be 0..6 (Monday=0)")
        return self


class McpServer(StrEnum):
    PRICING = "pricing"
    CATALOG = "catalog"
    BOOKING = "booking"
    CRM = "crm"
    KNOWLEDGE = "knowledge"


class McpSettings(BaseModel):
    """The 5 MCP servers. Only the agent runtime may call them, with a short-lived signed token."""
    host: str = "127.0.0.1"
    base_port: int = Field(8101, ge=1024, le=65000)        # pricing=8101, catalog=8102, ... (enum order)
    service_secret: SecretStr = SecretStr("")             # NOT the customer JWT secret: separate trust boundary
    token_ttl_s: int = Field(300, ge=30, le=3600)
    audience: str = "daleel-mcp"
    call_timeout_s: float = Field(20, gt=0, le=120)       # one tool call (connect + run); slower → an error result

    def port(self, server: McpServer) -> int:
        return self.base_port + list(McpServer).index(server)

    def url(self, server: McpServer) -> str:
        return f"http://{self.host}:{self.port(server)}/mcp"


# ---------------------------------------------------------------- root
class RecoSettings(BaseModel):
    """The recommender (phase 1: a hybrid, explainable score — services/recommender.py). The five weights are each
    component's share of the score; a component with no data for this customer gives its share to the others."""
    w_stated: float = Field(0.45, ge=0, le=1)          # what the customer told Daleel (CRM preferences)
    w_implicit: float = Field(0.20, ge=0, le=1)        # what their behaviour says (views, dwell, favorites, filters)
    w_similar: float = Field(0.15, ge=0, le=1)         # close to units they liked / saved / booked
    w_cooccur: float = Field(0.10, ge=0, le=1)         # "customers who saved this also saved…"
    w_popular: float = Field(0.10, ge=0, le=1)         # most wanted in the last days
    half_life_days: float = Field(14, gt=0, le=365)    # a signal counts half as much after this many days
    history_days: int = Field(60, ge=1, le=365)        # behaviour older than this is ignored
    popular_days: int = Field(7, ge=1, le=90)          # "الأكتر مشاهدة الأسبوع ده"
    budget_slack: float = Field(0.05, ge=0, le=0.5)    # up to 5% over budget: lower, not removed
    row_size: int = Field(10, ge=3, le=30)             # cards per home row
    cache_s: int = Field(300, ge=0, le=3600)           # the shared numbers (popularity, co-occurrence) are reused
    market_half_life_days: float = Field(7, gt=0, le=90)   # which market they're after fades faster than their taste
    market_min_share: float = Field(0.20, gt=0, le=1)      # a market with this share of their attention is shown


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        extra="ignore",
        frozen=True,                                      # settings never change at runtime
    )

    app: AppSettings = AppSettings()
    db: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    vector: VectorSettings = VectorSettings()
    rag: RagSettings = RagSettings()
    llm: LLMSettings = LLMSettings()
    agent: AgentSettings = AgentSettings()
    auth: AuthSettings = AuthSettings()
    api: ApiSettings = ApiSettings()
    email: EmailSettings = EmailSettings()
    captcha: CaptchaSettings = CaptchaSettings()
    langsmith: LangSmithSettings = LangSmithSettings()
    mcp: McpSettings = McpSettings()
    booking: BookingSettings = BookingSettings()
    crm: CrmSettings = CrmSettings()
    lead_score: LeadScoreSettings = LeadScoreSettings()
    media: MediaSettings = MediaSettings()
    reco: RecoSettings = RecoSettings()
    voice: VoiceSettings = VoiceSettings()
    support: SupportSettings = SupportSettings()

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        """Fail fast at startup instead of failing on the first customer message."""
        if self.app.env in (Environment.STAGING, Environment.PRODUCTION):
            problems = []
            if self.app.debug:
                problems.append("APP__DEBUG must be false")
            jwt = self.auth.jwt_secret.get_secret_value()
            if len(jwt) < 32 or "change-me" in jwt:
                problems.append("AUTH__JWT_SECRET must be a real secret (≥32 chars)")
            mcp_secret = self.mcp.service_secret.get_secret_value()
            if len(mcp_secret) < 32 or "change-me" in mcp_secret or mcp_secret == jwt:
                problems.append("MCP__SERVICE_SECRET must be a real secret (≥32 chars) different from the JWT one")
            key = self.llm.api_key.get_secret_value()
            if not key.startswith("sk-") or key == "sk-...":
                problems.append("LLM__API_KEY is missing")
            if "change-me" in self.db.password.get_secret_value():
                problems.append("DB__PASSWORD is still the example value")
            if not self.api.cookie_secure:
                problems.append("API__COOKIE_SECURE must be true (cookies over HTTPS only)")
            if any(o.startswith("http://") for o in self.api.allowed_origins):
                problems.append("API__ALLOWED_ORIGINS must be https:// origins")
            if not self.email.enabled:
                problems.append("EMAIL__RESEND_API_KEY is missing (codes would only reach the log)")
            if not self.captcha.enabled:
                problems.append("CAPTCHA__ENABLED must be true")
            if problems:
                raise ValueError("unsafe settings for " + self.app.env + ": " + "; ".join(problems))
        if self.langsmith.enabled and not (self.langsmith.api_key and self.langsmith.api_key.get_secret_value()):
            raise ValueError("LANGSMITH__API_KEY is required when LANGSMITH__ENABLED=true")
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton. Tests call `get_settings.cache_clear()` after changing env."""
    return Settings()
