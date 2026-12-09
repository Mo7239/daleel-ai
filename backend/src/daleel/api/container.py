"""Everything the API needs, built once at startup from settings (and passed in ready-made by the tests)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis

from daleel.auth.captcha import CaptchaVerifier, NoCaptcha, Turnstile
from daleel.auth.codes import VerificationCodes
from daleel.auth.customers import CustomerAccounts
from daleel.auth.email import ResendSender
from daleel.auth.keys import Keys
from daleel.auth.passwords import Passwords
from daleel.auth.ratelimit import FixedWindowLimiter
from daleel.auth.senders import ConsoleSender, ContactSender, MailTransport, Senders
from daleel.auth.sessions import Sessions
from daleel.auth.signups import PendingSignups
from daleel.auth.staff import StaffAuth
from daleel.auth.tokens import AccessTokens
from daleel.core.clock import Clock, SystemClock
from daleel.core.config import Environment, Settings
from daleel.core.hours import WorkingHours
from daleel.db.session import Database
from daleel.domain.enums import ContactKind
from daleel.services.booking import BookingService
from daleel.services.cards import CardBuilder
from daleel.services.catalog import CatalogService
from daleel.services.crm import CrmService
from daleel.services.customers_desk import CustomersDesk
from daleel.services.data_eraser import DataEraser
from daleel.services.docs_desk import DocsDesk, RagParts
from daleel.services.events import EventLog
from daleel.services.favorites import FavoritesService
from daleel.services.guests import GuestPasses
from daleel.services.hot_lead import HotLeadEvaluator
from daleel.services.insights import InsightsDesk
from daleel.services.lead_score import LeadScoreDesk
from daleel.services.leads import ProjectDirectory
from daleel.services.live_model import LiveModelDesk
from daleel.services.masterplan import MasterplanDesk
from daleel.services.media import LocalMediaStore
from daleel.services.my_account import MyAccount
from daleel.services.my_requests import MyRequests
from daleel.services.my_viewings import MyViewings
from daleel.services.offer_desk import OfferDesk
from daleel.services.places import PlaceDesk
from daleel.services.price_desk import PriceDesk
from daleel.services.pricing import PricingService
from daleel.services.projects_desk import ProjectsDesk
from daleel.services.recommendations import RecommendationService
from daleel.services.reminders import Reminders
from daleel.services.request_desk import RequestDesk
from daleel.services.slots import SlotPlanner
from daleel.services.support import CustomerSupport, SupportDesk
from daleel.services.team import Team
from daleel.services.team_performance import TeamPerformance
from daleel.services.tickets import TicketDesk
from daleel.services.tours import TourDesk
from daleel.services.unit_profile import UnitProfiles
from daleel.services.units import UnitsService
from daleel.services.units_desk import UnitsDesk
from daleel.services.viewings import ViewingDesk
from daleel.services.viewings_board import ViewingsBoard
from daleel.services.voice import CohereTranscriber, LocalSpeaker, Speaker, Transcriber, VoiceDesk


@dataclass(frozen=True, slots=True)
class Container:
    settings: Settings
    db: Database
    redis: Redis
    clock: Clock
    http: httpx.AsyncClient                # one pool for every outgoing call (Resend, Turnstile, Cohere, voice)
    captcha: CaptchaVerifier
    sessions: Sessions
    customers: CustomerAccounts
    staff: StaffAuth
    media: LocalMediaStore                 # unit photos / videos: files + their URLs
    cards: CardBuilder                     # the one unit card (units page and chat)
    units: UnitsService                    # the units page
    unit_profiles: UnitProfiles            # one unit's page
    viewings: ViewingDesk                  # booking a viewing from the unit page
    guests: GuestPasses                    # a visitor's one chat message before signing up
    my_viewings: MyViewings                # the customer's bookings page (cancel / move)
    favorites: FavoritesService            # the heart on a unit card
    my_requests: MyRequests                # the customer's requests to the sales team
    my_account: MyAccount                  # بياناتي: marketing emails, asking to delete their data
    events: EventLog                       # what the site records about browsing (the recommender's input)
    recommendations: RecommendationService  # home rows, "الأنسب ليك", similar units
    team: Team                             # the admin's "الموظفين" page
    requests_desk: RequestDesk             # the team's "الطلبات"
    viewings_board: ViewingsBoard          # the team's "المعاينات"
    reminders: Reminders                   # a team member's own reminders ("تذكيراتي")
    customers_desk: CustomersDesk          # the team's "العملاء"
    units_desk: UnitsDesk                  # the team's "الوحدات"
    price_desk: PriceDesk                  # the team's "الأسعار"
    offer_desk: OfferDesk                  # the team's "العروض"
    docs_desk: DocsDesk                    # the admin's "المستندات" (RAG PDFs)
    data_eraser: DataEraser                # the admin's "امسح بيانات العميل"
    performance: TeamPerformance           # the admin's "أداء الفريق"
    voice: VoiceDesk                       # talking to Daleel: speech → text, replies read out loud
    support: CustomerSupport               # الدعم الفني: the customer's chat with the team
    support_desk: SupportDesk              # the team's "الدعم الفني" inbox
    projects_desk: ProjectsDesk            # the admin's "المشاريع" + the project picker (batch P1)
    places: PlaceDesk                      # pins on the map: projects and units (batch T1)
    tours: TourDesk                        # unit layouts ("نماذج") and the 3D tours (batch T1)
    masterplan: MasterplanDesk             # "المشاريع" on the site + each project's 3D model (batch M1)
    live: LiveModelDesk                    # each project's live 3D model (batch M3)
    insights: InsightsDesk                 # the admin's "المؤشرات" (batch D1)
    lead_score: LeadScoreDesk              # the ML lead score: versions, scoring, why (batch L2)

    async def close(self) -> None:
        await self.http.aclose()
        await self.redis.aclose()
        await self.db.dispose()


def build_container(settings: Settings, *, db: Database | None = None, redis: Redis | None = None,
                    clock: Clock | None = None, senders: dict[ContactKind, ContactSender] | None = None,
                    captcha: CaptchaVerifier | None = None, passwords: Passwords | None = None,
                    mail: MailTransport | None = None, namespace: str = "auth",
                    rag: RagParts | Callable[[], RagParts] | None = None,
                    voice: tuple[Transcriber, Speaker] | None = None) -> Container:
    """Production wiring. Tests pass their own db/redis/clock/senders/captcha/cheap passwords/mail and a namespace
    (and `rag`: an in-memory vector store; production builds the real one on first use; `voice`: fake engines)."""
    clock = clock or SystemClock(settings.app.tz)
    db = db or Database(settings.db)
    redis = redis or Redis.from_url(settings.redis.url(settings.redis.cache_db))
    http = httpx.AsyncClient()
    auth = settings.auth
    if senders is None:
        senders = _senders(settings, http)
    if captcha is None:
        captcha = Turnstile(settings.captcha, http) if settings.captcha.enabled else NoCaptcha()
    routed = Senders(senders, auth.verify_contacts)
    keys = Keys(auth.jwt_secret.get_secret_value())
    passwords = passwords or Passwords()
    sessions = Sessions(db, AccessTokens(auth, clock), auth, clock)
    codes = VerificationCodes(redis, keys, routed, auth, clock, namespace=namespace)
    customers = CustomerAccounts(db, passwords, codes, PendingSignups(redis, keys, auth, namespace=namespace),
                                 routed, sessions, auth, clock)
    staff = StaffAuth(db, passwords, sessions, auth, clock)
    media = LocalMediaStore(settings.media)
    pricing = PricingService(db, clock)
    projects = ProjectDirectory(db, settings.app.project_code)
    catalog = CatalogService(db, pricing, projects)
    cards = CardBuilder(catalog, db, media)
    live = LiveModelDesk(db, clock, media)
    desk = TicketDesk(clock, settings.crm, WorkingHours.of(settings.booking))
    hot_leads = HotLeadEvaluator(db, clock, settings.crm, desk)  # a booking is a hot-lead signal
    bookings = BookingService(db, clock, settings.booking, hot_leads=hot_leads)
    if mail is None:                        # the same email sender as the codes (Resend), or the log locally
        email_sender = senders.get(ContactKind.EMAIL)
        mail = email_sender if isinstance(email_sender, ResendSender | ConsoleSender) else ConsoleSender()
    planner = SlotPlanner(db, clock, settings.booking)
    reminders = Reminders(db, clock, projects)
    viewings = ViewingDesk(db, clock, bookings, planner, mail,
                           settings.email.site_url, FixedWindowLimiter(redis, f"{namespace}:booking"))
    crm = CrmService(db, clock, projects, desk, hot_leads)
    my_viewings = MyViewings(db, clock, bookings, cards, viewings, mail, settings.email.site_url,
                             FixedWindowLimiter(redis, f"{namespace}:booking"))
    offer_desk = OfferDesk(db, clock, pricing, mail, media, settings.email.site_url)
    price_desk = PriceDesk(db, clock, projects, offer_desk)
    board = ViewingsBoard(db, clock, planner, projects, settings.booking, mail, settings.email.site_url)
    projects_desk = ProjectsDesk(db, clock, projects)
    stt, tts = voice or (CohereTranscriber(settings.voice, http), LocalSpeaker(settings.voice, http))
    return Container(settings, db, redis, clock, http, captcha, sessions, customers, staff, media, cards,
                     UnitsService(catalog, cards), UnitProfiles(db, pricing, media, clock, bookings), viewings,
                     GuestPasses(db, redis, clock, captcha, namespace=f"{namespace}:guests"), my_viewings,
                     FavoritesService(db, clock, cards, crm), MyRequests(db, clock, crm), MyAccount(db, clock, crm),
                     EventLog(db, clock, FixedWindowLimiter(redis, f"{namespace}:events")),
                     RecommendationService(db, clock, catalog, cards, settings.reco), Team(db, staff, clock),
                     RequestDesk(db, clock, mail, settings.email.site_url),
                     board, reminders, CustomersDesk(db, clock, projects, reminders, viewings),
                     UnitsDesk(db, clock, media, settings.media, pricing, projects, board, price_desk, projects_desk),
                     price_desk,
                     offer_desk, DocsDesk(db, clock, projects, settings, rag),
                     DataEraser(db, clock, sessions, mail, settings.email.site_url), TeamPerformance(db, clock),
                     VoiceDesk(db, redis, clock, settings.voice, settings.app.data_dir / "voice", stt, tts,
                               namespace=f"{namespace}:voice"),
                     CustomerSupport(db, redis, clock, settings.support, namespace=f"{namespace}:support"),
                     SupportDesk(db, redis, clock, settings.support, mail, settings.email.site_url,
                                 namespace=f"{namespace}:support"),
                     projects_desk, PlaceDesk(db, clock), TourDesk(db, clock, media),
                     MasterplanDesk(db, clock, media, pricing, live), live,
                     InsightsDesk(db, clock, pricing), LeadScoreDesk(db, clock, settings.lead_score, redis))


def _senders(settings: Settings, http: httpx.AsyncClient) -> dict[ContactKind, ContactSender]:
    """Email through Resend when a key is set; otherwise the console — and the console never outside local/test."""
    deployed = settings.app.env in (Environment.STAGING, Environment.PRODUCTION)
    if not settings.email.enabled and deployed:
        raise RuntimeError("no real email sender configured — the console sender is for local development only")
    email: ContactSender = ResendSender(settings.email, http) if settings.email.enabled else ConsoleSender()
    return {ContactKind.EMAIL: email, ContactKind.PHONE: ConsoleSender()}   # no SMS provider yet (not live)
