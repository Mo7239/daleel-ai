"""Every closed set of values in the business, defined ONCE.

The same enum is used by the DB column, the Pydantic schema, the service and the MCP tool, so a value can't be
spelled differently in two places. Stored as their string value (VARCHAR), so adding a value never needs a
MySQL ENUM ALTER — only a code change.
"""
from __future__ import annotations

from enum import StrEnum


# ---------------------------------------------------------------- catalog
class ConstructionStatus(StrEnum):
    READY = "ready"
    UNDER_CONSTRUCTION = "under_construction"
    OFF_PLAN = "off_plan"


class UnitTypeCode(StrEnum):
    APARTMENT_2BR = "apartment_2br"
    APARTMENT_3BR = "apartment_3br"
    DUPLEX = "duplex"
    TOWNHOUSE = "townhouse"
    LAND_PLOT = "land_plot"                 # a plot in a land project (batch L1): its own facts in land_plot




class ViewType(StrEnum):
    GARDEN = "garden"
    POOL = "pool"
    INTERNAL = "internal"
    STREET = "street"


class Finishing(StrEnum):
    FULLY_FINISHED = "fully_finished"
    SEMI_FINISHED = "semi_finished"


class UnitStatus(StrEnum):
    AVAILABLE = "available"
    RESERVED = "reserved"
    SOLD = "sold"


class MediaKind(StrEnum):
    PHOTO = "photo"
    FLOOR_PLAN = "floor_plan"
    VIDEO = "video"


# ---------------------------------------------------------------- pricing & content approval
class ApprovalStatus(StrEnum):
    """Lifecycle of anything the owner must approve before the AI may use it (price lists, documents)."""
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"        # owner approved; waiting for ingestion before it goes live (documents)
    ACTIVE = "active"            # the AI may use it
    REJECTED = "rejected"
    EXPIRED = "expired"          # was active, validity ended or superseded
    UNVERIFIED = "unverified"    # exists in the world (e.g. a circulated addendum) but must never be quoted


class PriceListKind(StrEnum):
    BASE = "base"
    ADDENDUM = "addendum"


class PriceRequestStatus(StrEnum):
    """A price change the team prepared ("الأسعار", batch S5): a staff member's waits for an admin; an admin's own
    goes live after their final review."""
    PENDING = "pending"          # waiting for an admin
    APPROVED = "approved"        # live (a new price list version holds it)
    REJECTED = "rejected"
    CANCELLED = "cancelled"      # withdrawn by whoever prepared it
    STALE = "stale"              # a price it started from changed meanwhile: prepare it again


class PriceMethod(StrEnum):
    PERCENT = "percent"          # +5% / -3% on the units chosen, to the nearest 1,000 EGP
    FIXED = "fixed"              # a price typed for each unit
    RENEW = "renew"              # the same price, a new validity
    NEW_UNIT = "new_unit"        # the first price of a unit just added (it is hidden until this goes live)


class InstallmentFrequency(StrEnum):
    NONE = "none"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"


class FeeRecurrence(StrEnum):
    ONCE = "once"
    YEARLY = "yearly"


# ---------------------------------------------------------------- knowledge
class DocumentAudience(StrEnum):
    EXTERNAL = "external"        # may be quoted to customers
    INTERNAL = "internal"        # staff only, never retrieved for customers


class IngestionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


# ---------------------------------------------------------------- staff & audit
class StaffRole(StrEnum):
    STAFF = "staff"              # sales team: tickets, units, projects, price-list drafts
    ADMIN = "admin"              # everything except tickets: staff accounts, documents, approvals


# ---------------------------------------------------------------- accounts
class ContactKind(StrEnum):
    """A way to reach a customer that can be VERIFIED (a code sent to it). SMS and WhatsApp both reach a phone."""
    PHONE = "phone"
    EMAIL = "email"


class NotifyChannel(StrEnum):
    """Where a customer wants reminders (and, with consent, offers). Must be a VERIFIED contact."""
    EMAIL = "email"
    SMS = "sms"
    WHATSAPP = "whatsapp"        # reserved: needs a paid WhatsApp Business account

    @property
    def contact(self) -> ContactKind:
        return ContactKind.EMAIL if self is NotifyChannel.EMAIL else ContactKind.PHONE


class SessionSubject(StrEnum):
    """Who a login session belongs to."""
    CUSTOMER = "customer"
    STAFF = "staff"


class RevokeReason(StrEnum):
    """Why a session ended before it expired (shown on the 'devices' page, kept for the audit trail)."""
    LOGOUT = "logout"                        # this device logged out
    LOGOUT_ALL = "logout_all"                # "log out of every device"
    PASSWORD_CHANGED = "password_changed"    # a reset or change ends every other session
    TOKEN_REUSE = "token_reuse"              # an already-used refresh token came back: stolen → kill the session
    DISABLED = "disabled"                    # an admin disabled the staff account


class ActorType(StrEnum):
    STAFF = "staff"
    CUSTOMER = "customer"
    AGENT = "agent"              # the AI assistant
    SYSTEM = "system"            # workers, schedulers


# ---------------------------------------------------------------- CRM
class LeadStage(StrEnum):
    NEW = "new"
    CONTACTED = "contacted"
    QUALIFIED = "qualified"
    RECOMMENDED = "recommended"
    VIEWING_BOOKED = "viewing_booked"
    NEGOTIATION = "negotiation"
    WON = "won"
    LOST = "lost"


class PreferenceField(StrEnum):
    BUDGET_TOTAL = "budget_total"
    DOWN_PAYMENT_MAX = "down_payment_max"
    INSTALLMENT_QUARTERLY_MAX = "installment_quarterly_max"
    UNIT_TYPE = "unit_type"
    READY_NOW = "ready_now"
    DELIVERY_BY = "delivery_by"
    PHASE = "phase"
    VIEW = "view"
    FLOOR_PREF = "floor_pref"
    GARDEN_REQUIRED = "garden_required"
    PURPOSE = "purpose"
    AREA_MIN = "area_min"
    PURCHASE_TIMELINE = "purchase_timeline"   # months until the customer plans to buy (hot-lead signal)
    PROJECT = "project"                       # project code the customer limited the search to (or dont_care)
    GOVERNORATE = "governorate"               # the governorate the customer limited the search to (agent phase)


class PreferenceStatus(StrEnum):
    STATED = "stated"
    INFERRED = "inferred"
    INFERRED_LOW_CONF = "inferred_low_conf"   # must be confirmed before relying on it
    DONT_CARE = "dont_care"                   # never ask again
    DECLINED = "declined"                     # refused to say — never ask again
    NEEDS_CHOICE = "needs_choice"             # contradictory pair (garden + upper floor): ask, don't filter


class UnitFeedback(StrEnum):
    SHOWN = "shown"
    LIKED = "liked"
    REJECTED = "rejected"


class FeedbackReason(StrEnum):
    PRICE = "price"
    AREA = "area"
    VIEW = "view"
    FLOOR = "floor"
    DELIVERY = "delivery"
    FINISHING = "finishing"
    LOCATION = "location"
    OTHER = "other"
    NONE = "none"


class Channel(StrEnum):
    WEB = "web"
    WHATSAPP = "whatsapp"
    EMAIL = "email"
    VOICE = "voice"


class MessageRole(StrEnum):
    CUSTOMER = "customer"
    ASSISTANT = "assistant"
    STAFF = "staff"
    SYSTEM = "system"


class ActivityKind(StrEnum):
    MESSAGE = "message"
    STAGE_CHANGE = "stage_change"
    PREFERENCE_CHANGE = "preference_change"
    BOOKING = "booking"
    HANDOFF = "handoff"
    MARKETING_CONSENT = "marketing_consent"
    FOLLOWUP_SENT = "followup_sent"
    NOTE = "note"


class HandoffReason(StrEnum):
    HOT_LEAD = "hot_lead"
    HUMAN_REQUESTED = "human_requested"
    COMPLAINT = "complaint"
    DISCOUNT_REQUEST = "discount_request"
    LEGAL_QUESTION = "legal_question"
    PRICE_CONFLICT = "price_conflict"
    NO_SOURCE = "no_source"
    DATA_DELETION = "data_deletion"


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class TicketStatus(StrEnum):
    OPEN = "open"
    ASSIGNED = "assigned"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"


class TicketOutcome(StrEnum):
    """How the rep closed a request (the team dashboard's "اقفل الطلب")."""
    AGREED = "agreed"                    # اتفقنا / اتحل
    FOLLOW_UP = "follow_up"              # محتاج متابعة
    NOT_INTERESTED = "not_interested"    # العميل مش مهتم
    UNREACHABLE = "unreachable"          # مقدرناش نوصله


class ReminderStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    CANCELLED = "cancelled"


class StaffCancelReason(StrEnum):
    """Why the team cancelled a viewing (kept internal: the customer's email says only that it was cancelled)."""
    NO_STAFF = "no_staff"                # مفيش حد فاضي
    UNIT_GONE = "unit_gone"              # الوحدة اتباعت أو اتحجزت
    CUSTOMER_ASKED = "customer_asked"    # العميل طلب يلغي
    DUPLICATE = "duplicate"              # حجز مكرر
    OTHER = "other"                      # سبب تاني


class BookingStatus(StrEnum):
    BOOKED = "booked"
    RESCHEDULED = "rescheduled"   # replaced by a newer booking (kept for history)
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


# ---------------------------------------------------------------- engagement & ML
class InteractionKind(StrEnum):
    VIEW = "view"
    DWELL = "dwell"
    FAVORITE = "favorite"
    UNFAVORITE = "unfavorite"
    ASK_DALEEL = "ask_daleel"
    SHARE = "share"
    IMPRESSION = "impression"       # a card was on screen (half of it, a second) — with where and at which position
    CLICK = "click"                 # a card was opened from a surface (home row, units page, similar, chat)
    FILTER = "filter"               # filters applied on the units page (context = the filters)
    SEARCH = "search"               # Daleel searched a market for the customer in the chat (context = {"market": ..})


class ModelKind(StrEnum):
    LEAD_SCORE = "lead_score"
    RECSYS = "recsys"


class LeadBand(StrEnum):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"


class OfferKind(StrEnum):
    """An offer from "العروض" (batch S6): each kind has its own fixed email (no free text ever goes in one)."""
    DISCOUNT = "discount"          # خصم لفترة: a percentage off until a day
    NEW_UNITS = "new_units"        # وحدات جديدة
    PRICE_DROP = "price_drop"      # السعر نزل
    PAYMENT_PLAN = "payment_plan"  # نظام سداد


class OfferAudience(StrEnum):
    ALL = "all"                    # every customer who agreed to marketing messages
    FAVORITES = "favorites"        # …and saved one of the offer's units
    MATCHING = "matching"          # …and looks for the same type within the budget


class OfferStatus(StrEnum):
    PENDING = "pending"            # waiting for an admin
    LIVE = "live"                  # approved: on the site and sent (ends on its day, or when stopped)
    REJECTED = "rejected"
    CANCELLED = "cancelled"        # withdrawn by whoever prepared it
    STOPPED = "stopped"            # an admin ended it early


class OfferDelivery(StrEnum):
    QUEUED = "queued"              # chosen, not sent yet (waiting for approval)
    SENT = "sent"
    WAITING_CHANNEL = "waiting_channel"  # they chose WhatsApp / SMS: sent when that channel works
    FAILED = "failed"
    REMOVED = "removed"            # taken off the list by the team before sending
    NO_CONSENT = "no_consent"      # turned marketing off between preparing and sending


class OfferAction(StrEnum):
    """What a price change does to the unit's live offer (chosen when preparing it)."""
    KEEP = "keep"                  # the same terms on the new price
    DROP = "drop"                  # the unit leaves the offer
    REPLACE = "replace"            # a new discount for this unit (a percentage or a price)


class FollowupStatus(StrEnum):
    SCHEDULED = "scheduled"
    SENT = "sent"
    SKIPPED = "skipped"
    FAILED = "failed"


class SupportStatus(StrEnum):
    """A customer's support chat (batch S1): open while it goes on; closed when the team marks it solved (a new
    message from the customer opens it again)."""
    OPEN = "open"
    CLOSED = "closed"


class SupportAuthor(StrEnum):
    CUSTOMER = "customer"
    STAFF = "staff"


class Market(StrEnum):
    """What a project offers (batch P1). One project = one market: a compound with flats for sale and for rent is two
    projects, so their PDFs, listings and prices never mix."""
    SALE = "sale"
    RENT = "rent"
    LAND = "land"


class Furnishing(StrEnum):
    """A flat for rent (batch R1): empty, partly furnished (the kitchen and the AC, say) or ready to live in."""
    UNFURNISHED = "unfurnished"
    SEMI_FURNISHED = "semi_furnished"
    FURNISHED = "furnished"


class LandUse(StrEnum):
    """What a plot may be built for (batch L1)."""
    RESIDENTIAL = "residential"
    COMMERCIAL = "commercial"
    ADMINISTRATIVE = "administrative"
    MIXED = "mixed"                          # residential + commercial


class Utilities(StrEnum):
    """Water, power and sewage reaching a plot."""
    FULL = "full"
    PARTIAL = "partial"
    NONE = "none"


class LandPapers(StrEnum):
    """The plot's ownership papers."""
    REGISTERED = "registered"                # مسجلة (شهر عقاري)
    PRELIMINARY = "preliminary"              # عقد ابتدائي
    ALLOCATION = "allocation"                # تخصيص


class Governorate(StrEnum):
    """Egypt's 27 governorates (a fixed list, so "المنصورة" and "الدقهلية" are never two spellings of one place)."""
    CAIRO = "cairo"
    GIZA = "giza"
    ALEXANDRIA = "alexandria"
    QALYUBIA = "qalyubia"
    DAKAHLIA = "dakahlia"
    SHARQIA = "sharqia"
    GHARBIA = "gharbia"
    MONUFIA = "monufia"
    KAFR_EL_SHEIKH = "kafr_el_sheikh"
    BEHEIRA = "beheira"
    DAMIETTA = "damietta"
    PORT_SAID = "port_said"
    ISMAILIA = "ismailia"
    SUEZ = "suez"
    FAYOUM = "fayoum"
    BENI_SUEF = "beni_suef"
    MINYA = "minya"
    ASSIUT = "assiut"
    SOHAG = "sohag"
    QENA = "qena"
    LUXOR = "luxor"
    ASWAN = "aswan"
    RED_SEA = "red_sea"
    NEW_VALLEY = "new_valley"
    MATROUH = "matrouh"
    NORTH_SINAI = "north_sinai"
    SOUTH_SINAI = "south_sinai"
