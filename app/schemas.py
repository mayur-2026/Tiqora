from pydantic import BaseModel, Field, model_validator


class UserProfileOut(BaseModel):
    id: str
    displayName: str
    email: str
    phone: str
    avatarUrl: str
    role: str


class AuthTokenOut(BaseModel):
    accessToken: str
    user: UserProfileOut


class LoginIn(BaseModel):
    email: str
    password: str = Field(min_length=8)


class RegisterIn(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)
    displayName: str | None = None
    phone: str | None = None


class SeatOut(BaseModel):
    id: str
    row: str
    number: int
    section: str
    price: int
    status: str


class TicketTypeOut(BaseModel):
    id: str
    name: str
    description: str
    price: int
    totalQuantity: int
    soldQuantity: int
    heldQuantity: int
    perCustomerLimit: int


class TicketTypeIn(BaseModel):
    id: str | None = None
    name: str
    description: str = ""
    price: int = Field(ge=0)
    totalQuantity: int = Field(ge=1)
    soldQuantity: int = Field(default=0, ge=0)
    heldQuantity: int = Field(default=0, ge=0)
    perCustomerLimit: int = Field(default=6, ge=1)


class SeatIn(BaseModel):
    id: str
    row: str
    number: int
    section: str = "Classic"
    price: int = Field(ge=0)
    status: str = "AVAILABLE"


class VenueOut(BaseModel):
    id: str
    name: str
    city: str
    address: str
    kind: str
    timezone: str
    capacity: int
    active: bool


class VenueSaveIn(BaseModel):
    id: str | None = None
    name: str = Field(min_length=2, max_length=160)
    city: str = Field(min_length=2, max_length=80)
    address: str = "Address to be confirmed"
    kind: str = "Cinema"
    timezone: str = "America/New_York"
    capacity: int = Field(default=100, ge=1)
    active: bool = True


class EventOut(BaseModel):
    id: str
    title: str
    category: str
    categoryLabel: str
    imageUrl: str
    city: str
    venueNames: list[str]
    rating: float | None
    language: str
    durationMinutes: int | None
    description: str
    startsOn: str
    priceFrom: int
    format: str
    artists: list[str]
    featured: bool
    status: str


class EventSaveIn(BaseModel):
    id: str | None = None
    title: str = Field(min_length=2, max_length=200)
    category: str
    categoryLabel: str | None = None
    imageUrl: str = "/images/city-colors.png"
    city: str
    venueNames: list[str] = []
    rating: float | None = None
    language: str = "English"
    durationMinutes: int | None = None
    description: str = ""
    startsOn: str = "2026-12-15"
    priceFrom: int = Field(default=25, ge=0)
    format: str = "2D"
    artists: list[str] = []
    featured: bool = False
    status: str = "draft"


class ShowOut(BaseModel):
    id: str
    eventId: str
    venueId: str
    date: str
    startTime: str
    endTime: str
    format: str
    inventoryModel: str
    seatMap: list[SeatOut]
    ticketTypes: list[TicketTypeOut]
    status: str


class ShowSaveIn(BaseModel):
    id: str | None = None
    eventId: str
    venueId: str
    date: str
    startTime: str
    endTime: str = "23:00"
    format: str = "2D"
    inventoryModel: str = "assigned"
    seatMap: list[SeatIn] = []
    ticketTypes: list[TicketTypeIn] = []
    status: str = "draft"


class HoldSelectionSchema(BaseModel):
    seatIds: list[str] = []
    quantities: dict[str, int] = {}


class HoldCreateIn(BaseModel):
    showId: str
    selection: HoldSelectionSchema


class PriceBreakdownOut(BaseModel):
    subtotal: int
    convenienceFee: int
    gst: int
    discount: int
    total: int


class HoldOut(BaseModel):
    id: str
    showId: str
    eventId: str
    venueId: str
    selection: HoldSelectionSchema
    status: str
    expiresAt: str
    price: PriceBreakdownOut
    demo: bool = False


class TicketOut(BaseModel):
    id: str
    qrToken: str
    label: str
    status: str


class TicketLineOut(BaseModel):
    name: str
    quantity: int
    unitPrice: int


class BookingOut(BaseModel):
    id: str
    reference: str
    userId: str
    showId: str
    eventId: str
    eventTitle: str
    eventImage: str
    venueName: str
    venueAddress: str
    city: str
    showDate: str
    showTime: str
    format: str
    seatLabels: list[str]
    ticketLines: list[TicketLineOut]
    price: PriceBreakdownOut
    total_cents: int = 0
    currency: str = "USD"
    status: str
    paymentStatus: str
    tickets: list[TicketOut]
    createdAt: str
    demo: bool = False


class CreateOrderIn(BaseModel):
    holdId: str


class StripeSessionOut(BaseModel):
    sessionId: str
    checkoutUrl: str
    publishableKey: str
    amount: int
    currency: str
    bookingId: str


class PaymentVerifyIn(BaseModel):
    bookingId: str
    sessionId: str


class PartnerBookingConfirmIn(BaseModel):
    holdId: str | None = None
    showId: str | None = None
    eventId: str | None = None
    selection: HoldSelectionSchema | None = None
    quantity: int = Field(default=1, ge=1, le=10)
    idempotencyKey: str | None = None
    customerEmail: str | None = None
    paymentReference: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        alias_map = {
            "holdId": ("hold_id", "quoteId", "quote_id"),
            "showId": ("show_id",),
            "eventId": ("event_id",),
            "idempotencyKey": ("idempotency_key",),
            "customerEmail": ("customer_email",),
            "paymentReference": ("payment_reference",),
        }
        for canonical, aliases in alias_map.items():
            if not normalized.get(canonical):
                for alias in aliases:
                    if normalized.get(alias):
                        normalized[canonical] = normalized[alias]
                        break
        return normalized


class QrValidateIn(BaseModel):
    qrToken: str
    markUsed: bool = False


class DashboardSummaryOut(BaseModel):
    events: int
    shows: int
    ticketsSold: int
    bookings: int
    revenue: int
    occupancy: int
