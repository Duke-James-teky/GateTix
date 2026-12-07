# GateTix: Event Ticketing API

GateTix is the backend API for an event ticketing platform. Organisers create events with ticket tiers, attendees reserve and buy tickets, and staff check tickets in at the venue.

It is built around three hard problems: **never selling more tickets than exist** (even when buyers click at the same instant), **reservations that expire** and give their tickets back, and **single-use, unguessable ticket codes**. How each one is solved is explained below and proven by tests.

| | |
|---|---|
| **Live API** | `<LIVE_URL>` |
| **Swagger docs** | `<LIVE_URL>/docs` |
| **Health check** | `<LIVE_URL>/api/v1/health` |
| **Repository** | https://github.com/Duke-James-teky/GateTix |

## Tech stack

Python 3.12, FastAPI, PostgreSQL, SQLAlchemy 2.0, Alembic, Pydantic v2, JWT (PyJWT), Argon2 password hashing, pytest. Integrations: **Paystack (test mode)**, **Cloudinary** for media and **Brevo HTTPS API** for hosted transactional email (SMTP is retained for local development only).

SQLAlchemy is pinned to `>=2.0,<2.1` (see `requirements.txt`).

## Roles

| Role | How you get it | What you can do |
|---|---|---|
| **Visitor** | Not logged in | Browse events, register, log in |
| **Attendee** | Register (automatic) | Everything a visitor can, plus apply to become an organiser, reserve and buy tickets, view orders and tickets, request refunds |
| **Organiser** | Apply as an attendee, then an admin approves | Everything an attendee can, plus create, edit, publish and cancel their own events and tiers, check tickets in, view sales reports |
| **Promoter** | Apply as an attendee, then an admin approves | Use an individual promoter workspace and view event referral links, attributed orders and commission records |
| **Community administrator** | Invited by a community owner and accepts the invitation | Manage only that community's members, events and announcements |
| **Event crew** | Invited to a specific event and accepts the invitation | Access only assigned events and the permitted manager, check-in, finance, marketing or support tools |
| **Admin** | Provisioned by the project owner | Approve organiser/promoter applications, moderate platform activity, review refunds and audit platform operations |

A new account is always an attendee. There is no way to register as an organiser or admin.

## Demo data

Use the local-only demo seeder described in the development setup below. It generates fresh one-time passwords locally and follows the normal administrator approval process for organiser access. No shared or fixed demo credentials are published in this repository.

## Running it locally

**1. Get the code and a virtual environment**

```bash
git clone https://github.com/Duke-James-teky/GateTix.git
cd GateTix
python -m venv venv
source venv/Scripts/activate        # Windows Git Bash. On Mac/Linux: source venv/bin/activate
python -m pip install -r requirements.txt
```

**2. Create two PostgreSQL databases** (one for the app, one for tests)

```bash
psql -U postgres -c "CREATE DATABASE gatetix;"
psql -U postgres -c "CREATE DATABASE gatetix_test;"
```

**3. Configure the environment**

```bash
cp .env.example .env
```

Open `.env` and fill in your real database password (in both URLs) and a secret key (`python -c "import secrets; print(secrets.token_hex(32))"`). If your password has special characters such as `@` or `#`, URL-encode them (`@` becomes `%40`). If PostgreSQL does not run on port 5432 on your machine, change the port in both URLs too.

**4. Build the database tables**

```bash
python -m alembic upgrade head
```

**5. Start the server**

```bash
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs.

For local end-to-end testing, keep `ENVIRONMENT=development` and `PAYMENT_MODE=simulated` in `.env`. The simulated checkout issues real GateTix test tickets in your local database, but it never moves money. For the Paystack test checkout, set `PAYMENT_MODE=test` and provide valid Paystack **test** keys.

**6. Seed local demo accounts (optional)**

Run this only against your local PostgreSQL database:

```powershell
$env:GATETIX_ALLOW_DEMO_SEED = "yes"
python -m scripts.seed_demo
```

Type `SEED LOCAL DEMO DATA` at the confirmation prompt. The script prints one-time passwords for newly created local demo users. It does not create or promote an administrator. First approve the pending organiser application in the admin dashboard, then run the script again to create the draft event, ticket tiers, sample community and pending community-admin invitation. Sign in to each account and accept its invitation before testing that workspace. The script refuses remote database hosts and production mode.

**7. Make an admin (local only)**

Register a normal account, then promote it in the database:

```bash
psql -U postgres -d gatetix -c "UPDATE users SET role = 'admin' WHERE email = 'you@example.com';"
```

## Environment variables

Listed in `.env.example`. Nothing secret is committed to Git.

| Variable | Meaning | Example |
|---|---|---|
| `APP_NAME` | Name shown by the app | `GateTix` |
| `ENVIRONMENT` | `development` or `production` | `development` |
| `DATABASE_URL` | PostgreSQL connection string for the app | `postgresql+psycopg2://postgres:pw@localhost:5432/gatetix` |
| `TEST_DATABASE_URL` | A separate PostgreSQL database used only by the tests | `postgresql+psycopg2://postgres:pw@localhost:5432/gatetix_test` |
| `SECRET_KEY` | Private value used to sign JWTs. Keep it secret | 64 random hex characters |
| `ALGORITHM` | JWT signing algorithm | `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | How long a login token lasts | `60` |
| `RESERVATION_HOLD_MINUTES` | How long a reservation holds tickets | `10` |
| `WAITLIST_OFFER_MINUTES` | How long a released seat stays offered to the next person in a waitlist | `30` |
| `FRONTEND_BASE_URL` | Where the React app runs; used for CORS and the payment callback | `http://localhost:5173` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated browser origins allowed to call the API | `http://localhost:5173` |
| `PAYMENT_MODE` | `test` for Paystack test mode, `simulated` for the development-only fake payment | `test` |
| `PAYSTACK_SECRET_KEY` | Paystack **test** secret key. Never commit it | `sk_test_...` |
| `PAYSTACK_PUBLIC_KEY` | Paystack **test** public key (safe for the browser) | `pk_test_...` |
| `PAYSTACK_WEBHOOK_SECRET` | Signing secret Paystack shows for the webhook URL. **Leave empty until you generate it** | `whsec_...` |
| `PAYSTACK_BASE_URL` | Paystack API base URL | `https://api.paystack.co` |
| `PAYSTACK_TIMEOUT` | Paystack HTTP timeout in seconds | `20` |
| `GATETIX_SERVICE_FEE_BPS` | GateTix service fee in basis points (100 bps = 1%) | `0` until a fee schedule is approved |
| `PAYMENT_PROCESSING_FEE_BPS` | Configured estimated processing fee in basis points | `0` until verified with the provider |
| `PAYMENT_PROCESSING_FEE_FIXED_MINOR` | Fixed processing fee in the order currency's minor unit | `0` until verified with the provider |
| `CLOUDINARY_CLOUD_NAME` | Cloudinary cloud name | `your-cloud` |
| `CLOUDINARY_API_KEY` | Cloudinary API key | `123456789012345` |
| `CLOUDINARY_API_SECRET` | Cloudinary API secret. Server-side only | `...` |
| `CLOUDINARY_FOLDER` | Root folder for uploads (`events`, `organisers`, `communities` are added under it) | `gatetix` |
| `MEDIA_MAX_UPLOAD_BYTES` | Largest accepted image, in bytes | `5242880` |
| `BREVO_API_KEY` | Brevo transactional email API key (server-side only) | `xkeysib-...` |
| `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME` | Verified sender address and display name | `tickets@example.com`, `GateTix` |
| `BREVO_REPLY_TO_EMAIL` | Optional address for replies | `support@example.com` |
| `RATE_LIMIT_ENABLED` | Per-process fixed-window limiting on auth, uploads and payments | `true` |

## Running the tests

```bash
python -m pytest -v
```

The suite has **272 tests**. It uses a real PostgreSQL database named by `TEST_DATABASE_URL`, rebuilt from the Alembic migrations at the start of every run (so it also proves the migrations build the whole schema from empty). Every table is emptied before each test. The test setup refuses to run if the test database is the same as the real one, or if its name does not contain `test`.

| File | What it covers |
|---|---|
| `test_concurrency.py` | Core challenge: 12 buyers racing for 5 tickets, two buyers for the last ticket, double payment, five scanners on one ticket |
| `test_expiry.py` | Core challenge: expired holds are released, late payment is refused |
| `test_reservations.py` | Sales window, max per order, one pending reservation per event, free tiers |
| `test_checkin.py` | Check-in rules, double scan, refunded tickets, sales report |
| `test_payments.py`, `test_refunds.py` | Payment, refunds, event cancellation |
| `test_events.py`, `test_tiers.py` | Events, publishing, browsing and filters, tier rules |
| `test_organisers.py`, `test_admin.py`, `test_auth.py`, `test_tickets.py` | Applications, admin tools, login, own-data lists |
| `test_paystack_payments.py` | Checkout creation, server-side verification, amount mismatch, valid/invalid/duplicate webhooks, fail-closed secret, simulated mode refusal, late charge refund |
| `test_refund_workflow.py` | Provider refunds, provider failure, request/approve/reject, duplicate requests, used and unpaid orders |
| `test_waitlist.py` | Queue order, duplicate and available-ticket rules, release and offer, claim, expiry |
| `test_devices.py` | Device registration, one-time key, offline sync, idempotent re-upload, conflict on a used ticket, revocation, foreign device |
| `test_series.py` | Weekly and daily generation, idempotency, per-occurrence edits, propagation, cancellation, ownership |
| `test_insights.py` | Organiser totals, per-currency revenue, event filtering, platform analytics, permissions |
| `test_media.py` | Image validation, poster ownership, safe failure without Cloudinary, delete, avatar |
| `test_notifications.py` | In-app inbox, unread counts, read and read-all, privacy, email outbox |
| `test_accounts.py` | Profile updates, password change and revocation, deactivation |
| `test_admin_platform.py` | User search, deactivation, self-protection, audit log, admin-only listings |
| `test_rate_limit.py` | Login and registration limiting |

## API overview

Every path is under `/api/v1`. Full details, examples and error responses are in Swagger at `/docs`.

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/health` | Anyone | API and database health |
| POST | `/auth/register` | Anyone | Create an attendee account |
| POST | `/auth/login` | Anyone | Get a JWT access token |
| GET | `/auth/me` | Logged in | Show the current account *(added)* |
| POST | `/organisers/apply` | Attendee | Apply to become an organiser |
| GET | `/events` | Anyone | Browse upcoming published events (paginated, filters) |
| GET | `/events/{event_id}` | Anyone | Event with its tiers and remaining tickets |
| POST | `/events` | Organiser | Create a draft event |
| PATCH | `/events/{event_id}` | Owning organiser | Update an event |
| POST | `/events/{event_id}/publish` | Owning organiser | Publish an event |
| POST | `/events/{event_id}/cancel` | Owning organiser | Cancel and refund every paid order |
| POST | `/events/{event_id}/tiers` | Owning organiser | Add a ticket tier |
| PATCH | `/tiers/{tier_id}` | Owning organiser | Update a tier within the rules |
| GET | `/events/{event_id}/report` | Owning organiser | Sales per tier |
| POST | `/events/{event_id}/check-in` | Owning organiser | Check in a ticket by code |
| POST | `/orders` | Attendee, organiser | Reserve tickets for 10 minutes |
| GET | `/orders` | Attendee, organiser | Own orders (paginated) |
| POST | `/orders/{order_id}/pay` | Order's owner | Simulated payment, issues tickets |
| POST | `/orders/{order_id}/refund` | Order's owner | Refund a paid order |
| GET | `/tickets` | Attendee, organiser | Own tickets with codes (paginated) |
| GET | `/admin/organisers` | Admin | List organiser applications (paginated) *(added)* |
| PATCH | `/admin/organisers/{application_id}` | Admin | Approve or reject an application |
| PATCH | `/admin/events/{event_id}` | Admin | Suspend or restore an event |
| GET | `/admin/stats` | Admin | Platform statistics |
| POST | `/events/{event_id}/unpublish` | Owning organiser | Move a published event back to draft |
| PUT | `/events/{event_id}/poster` | Owning organiser | Upload a poster to Cloudinary |
| DELETE | `/events/{event_id}/poster` | Owning organiser | Remove the poster |
| POST | `/orders/{order_id}/payment` | Order's owner | Start a Paystack test checkout |
| GET | `/orders/{order_id}` | Order's owner | Order with its tickets and latest payment |
| GET | `/orders/{order_id}/payment` | Order's owner | Latest payment attempt |
| POST | `/orders/{order_id}/verify-payment` | Order's owner | Verify with Paystack, then issue tickets |
| POST | `/payments/webhook/paystack` | Paystack | Signed webhook: verified, de-duplicated, idempotent |
| POST | `/refunds` | Buyer or organiser | Request a refund for a paid order |
| GET | `/refunds` | Buyer or organiser | Own refund requests |
| PATCH | `/refunds/{refund_id}` | Admin | Approve or reject a refund |
| POST | `/events/{event_id}/waitlist` | Attendee, organiser | Join a sold-out tier's waitlist |
| GET | `/waitlist/me` | Attendee, organiser | Own waitlist entries and queue positions |
| POST | `/waitlist/{entry_id}/claim` | Attendee, organiser | Claim an offered seat |
| DELETE | `/waitlist/{entry_id}` | Attendee, organiser | Leave a waitlist |
| GET | `/events/{event_id}/waitlist` | Owning organiser | The queue, in order |
| POST | `/events/{event_id}/check-in/devices` | Organiser, Manager | Register an offline check-in device |
| GET | `/events/{event_id}/check-in/devices` | Organiser, Manager | List devices |
| DELETE | `/events/{event_id}/check-in/devices/{device_id}` | Organiser, Manager | Revoke a device |
| POST | `/events/{event_id}/check-in/sync` | Organiser, Manager, Check-in | Upload offline scans |
| GET | `/events/{event_id}/check-in/scans` | Organiser, Manager, Finance | Scan history |
| POST | `/events/{event_id}/series` | Owning organiser | Repeat an event daily, weekly or monthly |
| GET | `/series`, `/series/{series_id}` | Owner, or anyone for a public series | Series and its occurrences |
| PATCH | `/series/{series_id}` | Owning organiser | Update a series (optionally propagate) |
| POST | `/series/{series_id}/generate` | Owning organiser | Generate missing occurrences |
| POST | `/series/{series_id}/cancel-future` | Owning organiser | Cancel future draft occurrences |
| GET | `/insights/organiser` | Organiser | Sales, revenue per currency, refunds, check-ins, commissions |
| GET | `/insights/admin` | Admin | Platform-wide analytics |
| GET | `/admin/users` | Admin | List and search accounts |
| PATCH | `/admin/users/{user_id}` | Admin | Activate or deactivate an account |
| GET | `/admin/events`, `/admin/orders` | Admin | Moderation views |
| GET | `/admin/refunds`, `PATCH /admin/refunds/{refund_id}` | Admin | Refund review |
| GET | `/admin/activity` | Admin | Administrative audit log |
| GET | `/admin/insights` | Admin | Same report as `/insights/admin` |
| GET | `/notifications` | Logged in | In-app notifications |
| GET | `/notifications/unread-count`, `PATCH /notifications/{id}/read`, `POST /notifications/read-all` | Logged in | In-app inbox |
| PATCH | `/users/me` | Logged in | Change your name or password |
| PUT | `/users/me/avatar` | Logged in | Upload a profile image |
| DELETE | `/users/me` | Logged in | Deactivate your own account |
| — | `/community/...` | See Swagger | Communities, members, announcements, follows, invitations |
| — | `/promoters/...` | See Swagger | Promoter links, attribution and the commission ledger |
| — | `/crew/...` | See Swagger | Event teams, invitations and roles |

Errors are JSON with a clear message, for example `{"detail": "Sold out"}`. Status codes used: 400 (a business rule is broken), 401 (not logged in), 403 (not allowed), 404 (not found), 409 (conflicts with the current state), 422 (invalid input).

## Project structure

```
app/
  main.py              app entrypoint, router registration
  core/                config, security (hashing + JWT), dependencies, exceptions
  database/            engine, session, declarative base
  models/              SQLAlchemy models and enums
  schemas/             Pydantic request and response shapes
  services/            business logic (auth, events, tiers, reservations, payments,
                       refunds, tickets, check-in, reports, organisers, admin)
  routes/              thin HTTP layer
  utils/               ticket codes, pagination
alembic/               database migrations
tests/                 pytest suite
```

Routes only receive requests and call services. Services hold every business rule. Access rules (login, role, ownership) are FastAPI dependencies in `app/core/dependencies.py`.

## Data model

| Table | Key fields |
|---|---|
| `users` | id, name, email (unique), hashed_password, role, is_active |
| `organiser_applications` | id, user_id, organisation_name, status, reviewed_by |
| `events` | id, organiser_id, title, description, venue, city, category, starts_at, ends_at, status |
| `ticket_tiers` | id, event_id, name, price_kobo, quantity, sold, reserved, sales_start, sales_end, max_per_order |
| `orders` | id, attendee_id, tier_id, **event_id**, quantity, total_kobo, status, expires_at, created_at |
| `tickets` | id, order_id, code (unique), status, checked_in_at |
| `payments` | id, order_id, provider, reference (unique), status, amount_minor, currency, access_code, verified_at |
| `refund_requests` | id, order_id, payment_id, requested_by, reason, status, provider_reference, provider_status |
| `payment_webhook_events` | provider, external_event_id (unique with provider), event_type, reference |
| `notifications` | id, user_id, notification_type, title, body, resource_type, resource_id, read_at |
| `waitlist_entries` | id, event_id, tier_id (unique with user), quantity, status, offered_until |
| `checkin_devices` | id, event_id, user_id, device_key_hash, label, is_active, last_synced_at |
| `offline_scans` | id, device_id (unique with client_scan_id), ticket_code_hash, ticket_id, result |
| `event_series` | id, organiser_id, title, timezone, recurrence, recurrence_interval, recurrence_until |
| `event_team_members` | id, event_id, user_id, role, status |
| `promoter_links`, `promoter_attributions`, `commission_ledger` | Referral attribution and the currency-aware commission ledger |
| `communities`, `community_memberships`, `community_announcements` | Community pages, membership and announcements |
| `admin_audit_logs` | actor_id, action, target_type, target_id, details |

Prices are whole **kobo** stored as `BIGINT`, never floats. Statuses and roles are stored as short text with a `CHECK` constraint. Every table change is an Alembic migration.

**Database constraints**

- `ticket_tiers`: `sold + reserved <= quantity`; no negative counters or price; positive quantity and max per order; `sales_end > sales_start`; unique tier name per event
- `events`: `ends_at > starts_at`
- `orders`: positive quantity; no negative total; a pending order always has an `expires_at`
- `tickets`: unique `code`; a `used` ticket always has `checked_in_at`
- Partial unique indexes: one pending application per user, and one pending order per attendee per event

### Changes and additions beyond the brief

- **`orders.event_id`** was added. The brief's rule "one pending reservation per attendee per event" cannot be enforced by the database without it. A partial unique index on `(attendee_id, event_id) WHERE status = 'pending'` makes the rule hold even when two requests race.
- Added endpoints: `GET /auth/me` and `GET /admin/organisers` (admins need a way to find application ids).
- Path parameters are named `{event_id}`, `{tier_id}`, `{order_id}` and `{application_id}`.
- Extra constraints listed above (unique tier name per event, one pending application per user).

## How the core challenges are solved

### 1. No overselling, even under simultaneous requests

Reserving locks the ticket tier's row with `SELECT ... FOR UPDATE` inside a transaction (`reservation_service.reserve_tickets`). Buyers of the same tier queue behind the lock, then read the up-to-date `sold` and `reserved` counts, check there is room, and only then reserve. Exactly one of two simultaneous buyers can take the last ticket, because the second one waits, then reads the new count and is refused.

A database `CHECK (sold + reserved <= quantity)` is a second safety net: even a bug in the code could not make the database store an oversold tier.

Other services that change tier counters (payment, refunds, event cancellation, tier updates) follow the same rule: lock first, then check, then write. Locks are always taken in the same order (tiers in id order, then orders) so two requests can never wait on each other forever.

**Proven by:** `test_two_buyers_racing_for_the_last_ticket_get_exactly_one` and `test_many_buyers_racing_never_sell_more_than_exists` (12 threads, 5 tickets, exactly 5 sold).

### 2. Reservations that expire

A reservation holds tickets for 10 minutes (`RESERVATION_HOLD_MINUTES`). If payment is not confirmed in time, the order becomes `expired` and its tickets return to the tier. Expiry is handled by **cleaning up expired orders before every new reservation** (`release_expired_reservations`), not by a background job.

I chose cleanup-on-reserve because it needs no scheduler or worker process, works on any hosting plan, and means an expired reservation can never block a buyer: it is released at the moment someone would be blocked by it. The event report also releases expired reservations first, so "remaining" counts are exact. Payment re-checks the expiry itself under the lock, so a late payment is refused and its seats are freed immediately.

**Proven by:** `test_expiry.py` (an expired hold is released for the next buyer, does not block the same attendee, and a late payment is refused and frees the seats).

### 3. Single-use, unguessable ticket codes

Codes are generated with Python's `secrets.token_urlsafe(16)` (128 random bits), never `random`, and the `code` column has a unique constraint. Check-in is one conditional statement:

```sql
UPDATE tickets SET status = 'used', checked_in_at = now()
WHERE code = :code AND status = 'valid' AND <ticket belongs to this event>
RETURNING id
```

If two gate staff scan the same ticket at the same instant, the database lets one statement change the row, and the other then finds the status is no longer `valid`, matches no row, and is rejected. There is no gap between the check and the change.

**Proven by:** `test_two_gate_staff_scanning_the_same_ticket_cannot_both_get_valid` (five scanners, one success), plus `test_checkin.py`.

## Business rules and decisions

- A free tier (price 0) skips payment: the order is created already paid, with its tickets.
- Tickets can be reserved only during the tier's sales window and before the event starts. An order cannot exceed the tier's max per order.
- Once a tier has sold a ticket, its price is frozen, and its quantity cannot drop below the tickets sold or currently held.
- An event cannot be published without a tier. Only published events are visible to the public.
- Refunds are allowed up to 48 hours before the event starts. A refund voids the order's tickets and returns the seats to the tier.
- Cancelling an event refunds every paid order and releases unpaid reservations, in a single transaction.
- Check-in is open only to the event's own organiser, only on the day of the event (a calendar day in Nigerian time, UTC+1), and only for published events. Refunded and used tickets never check in.
- Organisers can also reserve and buy tickets like attendees. A role is stored in the database and read on every request, so an approval takes effect immediately without logging in again.
- Suspending an event hides it and blocks new reservations and payments. Refunds are still allowed.

## GateTix Agents (promoters and commissions)

Every endpoint lives under `/api/v1/promoters` and is grouped in Swagger as **GateTix Agents**.

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/promoters/applications` | Logged in | Apply to become a promoter |
| GET | `/promoters/applications` | Admin | List applications |
| PATCH | `/promoters/applications/{application_id}` | Admin | Approve or reject (the applicant is notified) |
| GET | `/promoters/me` | Logged in | My standing: approved, latest application status, active links, attributed orders |
| POST | `/promoters/events/{event_id}/links` | Owning organiser | Create a referral link with a commission rate |
| GET | `/promoters/events/{event_id}/links` | Owning organiser | Referral links for the event |
| GET | `/promoters/events/{event_id}/performance` | Owning organiser | Per-link attributed and paid orders, revenue, commission and reversed commission |
| PATCH | `/promoters/links/{link_id}/deactivate` | Owning organiser | Turn a link off |
| PATCH | `/promoters/links/{link_id}/activate` | Owning organiser | Turn a link back on |
| GET | `/promoters/me/links` | Approved promoter | The links I promote |
| GET | `/promoters/me/attributed-orders` | Approved promoter | Orders my links brought in, with commission status |
| GET | `/promoters/me/commissions` | Approved promoter | My commission ledger |

Rules: a buyer passes `referral_code` when reserving; the code must belong to the same event, an approved promoter and an active link; self-referrals are rejected and one order gets one attribution. The rate is snapshot in basis points and the commission uses integer minor units, so a free ticket earns nothing and nothing is earned before a *verified* payment. Refunds mark the commission `reversed` instead of deleting it, and deactivating a link never removes financial history.

## Payments (Paystack, test mode only)

Paid tickets are issued **only** after a payment has been verified directly with Paystack. The browser is never trusted.

1. `POST /orders` reserves the tickets and creates a pending order.
2. `POST /orders/{id}/payment` calculates the amount **from the database** and asks Paystack for a test checkout. It returns `authorization_url` (redirect the buyer there) and the `reference`.
3. Paystack sends the buyer back to `FRONTEND_BASE_URL` + `payment_callback_path`.
4. The frontend calls `POST /orders/{id}/verify-payment` with the reference.
5. The server verifies that reference with Paystack and checks the status, amount, currency and reference. Only then does it mark the order paid, issue one ticket per seat and notify the buyer.

`POST /payments/webhook/paystack` is the second, independent path. It accepts only a request whose `x-paystack-signature` header is an HMAC-SHA512 of the **raw body** using `PAYSTACK_WEBHOOK_SECRET` (compared with `hmac.compare_digest`). Events are stored in `payment_webhook_events` with a unique `(provider, external_event_id)`, so a repeated delivery is acknowledged and ignored. A charge is re-verified with Paystack before fulfilment. If the secret is missing, every event is rejected with `503` instead of being trusted.

A charge that arrives after the reservation expired cannot be ticketed: the order stays expired and a pending refund request is opened for the money.

### Simulated mode

`PAYMENT_MODE=simulated` keeps the old development-only `POST /orders/{id}/pay`, which pretends the payment succeeded. It is refused when `PAYMENT_MODE=test`, and a simulated payment never creates a promoter commission. The test suite runs in `simulated` mode so it never calls Paystack.

## Media (Cloudinary)

Images are uploaded **by the backend** with signed requests. The Cloudinary API secret never reaches the browser and no unsigned upload preset is needed.

- `PUT /events/{id}/poster`, `PUT /users/me/avatar`, `PUT /community/communities/{id}/image`.
- JPEG, PNG and WebP are detected from the file contents, not just the declared content type, and the size limit is `MEDIA_MAX_UPLOAD_BYTES`.
- Only the owning organiser, the signed-in user or a community administrator can replace an image; replacing or deleting one removes the previous Cloudinary asset.
- Uploads are rate limited. If Cloudinary is not configured the endpoints answer `503` instead of silently dropping the image.

## Notifications and email

Every important event writes an in-app notification (`GET /notifications`) **and** queues an email. Emails are queued in the database session and sent only after the business transaction commits, so a failed email delivery can never roll back a committed business change. A failed send is logged; the current queue is in-process (not a durable database-backed outbox), so persistent retries are not yet implemented.

Notifications exist for registration and verification, organiser and promoter decisions, crew invitations, confirmed payments, ticket delivery, refunds, waitlist invitations and community announcements.

## Known limitations

- Paystack is used in **test mode only**. `PAYMENT_MODE=live` is rejected by configuration validation, and no real money moves.
- The webhook is fully implemented but can only be verified once `PAYSTACK_WEBHOOK_SECRET` is generated in the Paystack dashboard and added to `.env`. Until then it fails closed (`503`).
- Rate limiting keeps counters in process memory, so it protects a single Uvicorn worker. A multi-worker deployment should move those counters to Redis.
- Promoter commissions are recorded in a ledger only; real payouts are out of scope.
- Recurring occurrences are generated when the series is created, when `POST /series/{id}/generate` is called, or on demand; there is no background scheduler.
- Pagination uses offset and limit, which is fine at this scale.
- The check-in "event day" uses a fixed UTC+1 offset.

## Deployment

Deployed on `<HOSTING_PLATFORM>` with a hosted PostgreSQL database. The start command is:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Tables are created by running `python -m alembic upgrade head` against the production database.