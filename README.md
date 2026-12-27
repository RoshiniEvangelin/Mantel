# Mantel

*One-of-a-kind pieces for your home. (Project codename: ReserveX.)*

**A home-interiors marketplace for one-of-a-kind pieces (art, woodwork, ceramics, lighting, textiles), built so that one piece can never be sold twice, even when a thousand people click "buy" in the same second.**

Every listing exists exactly once. A buyer presses **Reserve** and the item is held for them for 15 minutes, with a live countdown. Nobody else can reserve or buy it during that time. They pay (simulated, or Stripe in test mode) and the item is marked sold. If they walk away, the hold expires by itself and the item goes back on the market.

![Mantel home page](docs/screenshots/home.png)

![Item held for a buyer with a live countdown](docs/screenshots/held.png)

## Results

| What was tested | Result |
|---|---|
| **Flash sale: 1,000 buyers reserve one item at the same instant** | **1** got it, **999** turned away cleanly, **0** errors. Winner paid; the item sold exactly once. |
| Automated tests (real Postgres 16 + Redis 7, not mocks) | **49 passing**, including 5 concurrency tests using real threads |
| Double-clicking Pay 10× at once | 1 sale, 0 server errors |
| 40 database connections racing to mark one item sold | exactly 1 wins |

> Load test numbers came from a 2-core cloud sandbox running a **single** worker process, where the
> burst took 9.8 s (about 100 requests/s, p95 9.2 s, mostly queueing). Run `scripts/load_test.py` on
> your own machine with more workers for representative latency. The correctness result (1 winner,
> 0 errors) is the point.

**A bug the load test caught:** the first run had **135 timeouts**. Each request grabbed a database
connection while checking the login token, then held it while waiting for a worker thread. With
1,000 requests in flight, all 60 pooled connections were held by requests that were only waiting.
Releasing the connection right after the login check (`app/core/auth.py`) took it to **0 errors**.

## Features

- **Holds with automatic expiry:** Redis `SET NX EX`. The first click wins atomically; the hold deletes itself after 15 minutes.
- **Three layers against double-selling:** an atomic `UPDATE ... WHERE sold = false`, a row lock on the order, and a **partial unique index** in Postgres (one `PAID` order per item). See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- **Stripe Checkout (test mode)** with **signature-verified webhooks**, automatic **refunds** for payments that arrive after an item is gone, and holds that are stretched to outlive the payment page.
- **JWT auth**, Argon2 password hashing, buyer/seller roles, ownership checks, private orders.
- **Search** by title or story, category and price filters, pagination.
- **Photo uploads** checked by their actual bytes (a script renamed `photo.png` is rejected), stored in Postgres so they survive redeploys.
- **Public seller pages** with bios, **saved items** (hearts), and homepage stats.
- **React frontend:** home page, market with filters, item page with live countdown, "more from this seller", holds, saved, orders, account, seller studio with photo upload, "How it works", a mobile menu, loading placeholders and notifications.
- **Production setup:** Alembic migrations, Docker (backend + nginx frontend), health checks, structured JSON logs, GitHub Actions CI.

## Tech stack

| Layer | Tools |
|---|---|
| API | Python 3.13, FastAPI, Pydantic, SQLAlchemy 2.0, Alembic |
| Data | PostgreSQL 16 (orders, items, users), Redis 7 (holds) |
| Payments | Stripe Checkout + webhooks (test mode) |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, React Router |
| Ops | Docker, Docker Compose, nginx, GitHub Actions, pytest, Render (blueprint in `render.yaml`) |

## Run it

### Option A: everything in Docker (one command)

```bash
docker compose up --build
```
App: http://localhost:5173 · API docs: http://localhost:8000/docs

Add demo data (28 home pieces from 4 sellers, e.g. `hollowoak@example.com`, plus `buyer@example.com`; password `password123`):
```bash
python scripts/seed.py
```

### Option B: run the pieces yourself (best for development)

```bash
# 1. Databases
docker compose up -d postgres redis

# 2. Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # then edit JWT_SECRET_KEY
alembic upgrade head              # create the tables
uvicorn app.main:app --reload     # http://localhost:8000/docs

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                       # http://localhost:5173

# 4. Demo data (new terminal, from the project root)
python scripts/seed.py
```

### Tests and load test

```bash
# Tests need Postgres + Redis running and a test database:
docker exec reservex_postgres createdb -U postgres reservex_test
cd backend && pytest -q

# Flash-sale load test (API running, PAYMENT_PROVIDER=fake):
python scripts/load_test.py --buyers 1000
```

### Putting it online

Free deploy on Render with one blueprint file: see **[docs/DEPLOY.md](docs/DEPLOY.md)**.

### Turning on Stripe (test mode, no real money)

1. Make a free Stripe account and copy your **test** secret key (`sk_test_...`) from the dashboard.
2. Install the Stripe CLI and run: `stripe listen --forward-to localhost:8000/payments/webhook`.
   It prints a webhook secret (`whsec_...`).
3. In `backend/.env`: `PAYMENT_PROVIDER=stripe`, `STRIPE_SECRET_KEY=sk_test_...`, `STRIPE_WEBHOOK_SECRET=whsec_...`, then restart the API.
4. Buy something and pay with test card `4242 4242 4242 4242`, any future date, any CVC.

## API overview

| Method | Path | What it does |
|---|---|---|
| POST | `/auth/register`, `/auth/login` | Sign up (optionally as a seller), get a token |
| GET | `/me` · POST `/me/become-seller` | Your account · turn on selling |
| GET | `/items/` | Search and filter, with live hold status |
| POST/PUT/DELETE | `/items/{id}` | Sellers manage their own listings |
| POST/DELETE | `/reservations/{item_id}` | Hold or release an item |
| GET | `/reservations/mine` | Your active holds with time left |
| POST | `/orders` | Order an item you're holding |
| POST | `/orders/{id}/checkout` | Start payment (returns the Stripe URL in Stripe mode) |
| POST | `/orders/{id}/pay` · `/cancel` | Simulated payment · cancel |
| POST | `/payments/webhook` | Stripe calls this; signature verified |
| GET | `/seller/items`, `/seller/orders` | Seller dashboard data |
| GET | `/users/{username}` · PUT `/me` | Public seller page · edit your bio |
| GET/PUT/DELETE | `/me/saved`, `/me/saved/{item_id}` | Saved items |
| POST | `/images` · GET `/images/{id}` | Upload a photo (sellers) · serve it |
| GET | `/stats` | Homepage numbers |
| GET | `/health` | Database + Redis status |

Full interactive docs at `/docs` when the API is running.

## Project layout

```
backend/
  app/api/            HTTP routes (thin: validate input, call a service)
  app/services/       business rules: reservations, orders, payments, items, auth
  app/repositories/   database queries
  app/models/         SQLAlchemy tables (with the safety-net indexes)
  app/schemas/        request/response shapes (Pydantic)
  app/core/           settings, auth, Redis, security
  migrations/         Alembic migrations
  tests/              49 tests incl. concurrency, Stripe webhooks and uploads
frontend/src/
  pages/              Home, Market, ItemPage, SellerProfile, Saved, Holds, Orders, Account, Studio, HowItWorks, Auth
  components/         layout and shared UI (hold badge, countdown, cards)
  lib/                API client, auth state, formatting
scripts/              seed.py (demo data), load_test.py (flash sale)
docs/                 ARCHITECTURE.md (design decisions), DEPLOY.md, screenshots
render.yaml           one-file deploy for Render
```

## Known limitations and next steps

- Photos live in Postgres (fine for a demo; a large production app would use S3 + a CDN).
- One currency (USD); no shipping or addresses.
- Sellers aren't paid out (would need Stripe Connect).
- Login tokens can't be revoked before they expire (would need refresh tokens or a denylist).
- Deploy config is ready (`render.yaml`); live URL: _add yours here after deploying_.
