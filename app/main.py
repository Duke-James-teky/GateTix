from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers

from app.routes import (
    admin,
    auth,
    checkin,
    community,
    devices,
    events,
    health,
    insights,
    notifications,
    orders,
    organisers,
    payments,
    promoters,
    refunds,
    reports,
    series,
    subscriptions,
    tickets,
    tiers,
    users,
    waitlist,
)

from app.routes.crew import router as crew_router


API_PREFIX = "/api/v1"

settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="GateTix API",
    debug=settings.environment.strip().lower() in {"development", "test"},
    # FastAPI 0.165.x currently passes the OpenTelemetry logger provider
    # positionally, while OpenTelemetry API 1.46+ makes it keyword-only.
    # Disable only FastAPI's OpenTelemetry log recording to avoid the
    # resulting get_logger() TypeError on every request.
    telemetry={"logs": False},
    description=(
        "Backend API for an event ticketing platform. Organisers create events "
        "with ticket tiers, attendees reserve and buy tickets, and staff check "
        "tickets in at the venue.\n\n"
        "**Payments** run on Paystack in **test mode only**. Paid tickets are "
        "issued only after a payment has been verified directly with Paystack.\n\n"
        "**To use protected endpoints:** register, log in, click "
        "**Authorize**, and paste the access token."
    ),
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=[
        {"name": "Auth", "description": "Registration, login, sessions and email verification."},
        {"name": "Users", "description": "Your own profile, avatar and account."},
        {"name": "Events", "description": "Browsing, creating and managing events."},
        {"name": "Ticket tiers", "description": "Prices, inventory and sales windows."},
        {"name": "Orders", "description": "Reservations, Paystack payment and refunds."},
        {"name": "Payments", "description": "Paystack webhook (test mode)."},
        {"name": "Refunds", "description": "Refund requests and administrator decisions."},
        {"name": "Tickets", "description": "Your tickets."},
        {"name": "Check-in", "description": "Gate check-in."},
        {"name": "Check-in devices", "description": "Devices and offline scan sync."},
        {"name": "Waitlist", "description": "Sold-out tiers and released tickets."},
        {"name": "GateTix Repeat", "description": "Recurring event series."},
        {"name": "GateTix Insights", "description": "Organiser and platform analytics."},
        {"name": "GateTix Agents", "description": "Promoter referrals and commissions."},
        {"name": "GateTix Crew", "description": "Event teams and permissions."},
        {"name": "Community", "description": "Communities, membership and announcements."},
        {"name": "Notifications", "description": "In-app notifications."},
        {"name": "Admin", "description": "Platform administration."},
        {"name": "Subscriptions", "description": "Membership, organiser plans and AI credits."},
        {"name": "Admin subscriptions", "description": "Subscription plans, revenue and credit administration."},
    ],
)


register_exception_handlers(app)


# Only the configured browser origins (plus Cloudflare Pages preview builds of
# the configured frontend host) may call the API with credentials. A wildcard
# origin is deliberately never combined with credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["WWW-Authenticate"],
)


# Core application routes
app.include_router(health.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(organisers.router, prefix=API_PREFIX)
app.include_router(events.router, prefix=API_PREFIX)
app.include_router(checkin.router, prefix=API_PREFIX)
app.include_router(devices.router, prefix=API_PREFIX)
app.include_router(reports.router, prefix=API_PREFIX)
app.include_router(tiers.router, prefix=API_PREFIX)
app.include_router(orders.router, prefix=API_PREFIX)
app.include_router(payments.router, prefix=API_PREFIX)
app.include_router(refunds.router, prefix=API_PREFIX)
app.include_router(tickets.router, prefix=API_PREFIX)
app.include_router(waitlist.router, prefix=API_PREFIX)
app.include_router(admin.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(insights.router, prefix=API_PREFIX)
app.include_router(subscriptions.router, prefix=API_PREFIX)
app.include_router(subscriptions.admin_router, prefix=API_PREFIX)



# Community module
app.include_router(community.router, prefix=API_PREFIX)


# GateTix Crew module
app.include_router(crew_router, prefix=API_PREFIX)


# GateTix Agents module
app.include_router(promoters.router, prefix=API_PREFIX)


# GateTix Repeat module
app.include_router(series.router, prefix=API_PREFIX)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")
