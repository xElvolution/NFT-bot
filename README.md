# NFT Spread Arbitrage Bot

Trades the spread between collection-wide offers and floor listings across
Reservoir-supported NFT marketplaces (OpenSea, Blur, LooksRare, X2Y2, etc.).
Built to the 15-module spec in `Plan.txt`.

> **Status:** ships with `TRADING_MODE=paper` by default. The full strategy
> pipeline (scanner → scoring → offer/listing engines → repricing → risk
> engine → inventory → dashboard → Telegram alerts) runs against real
> marketplace data, but no real orders are submitted until you explicitly
> flip to live mode.

---

## Architecture

```
                +---------------------------+
                |  Reservoir API + WS feed  |
                +-------------+-------------+
                              |
                              v
+---------------------------------------------------------------+
| Scanner (mod 1)  -> Filters -> Scoring (mod 2) -> watchlist   |
| Floor reference (mod 8): median_top_n + panic + ridiculous    |
+-----------------+--------------------------+------------------+
                  |                          |
                  v                          v
       +----------------------+    +-----------------------+
       |  Offer Engine        |    |  Risk Engine (mod 11) |
       |  - outbid (mod 3)    |    |  - volume / sales     |
       |  - abnormal filter   |    |    collapse           |
       |  - max_offer_ratio   |    |  - thin book          |
       |    cap (mod 4)       |    |  - floor crash        |
       +----------+-----------+    |  - wash heuristic     |
                  |                +-----------+-----------+
                  | offer placed               |
                  v                            v
       +----------------------+    +-----------------------+
       |  Event Bus + WS      |    |  Inventory (mod 12)   |
       |  -> Purchase         |    |  caps + PnL + holding |
       |     detector (mod 5) |    +-----------+-----------+
       +----------+-----------+                ^
                  | NFT acquired               |
                  v                            |
       +----------------------+                |
       |  Listing Engine      |                |
       |  - instant (mod 6)   +----------------+
       |  - panic guard (7)   |
       |  - ridiculous (10)   |
       |  - reprice (mod 9)   |
       +----------+-----------+
                  |
                  v
       +----------------------+      +------------------------+
       |  FastAPI dashboard   |      |  Telegram (mod 14)     |
       |  (mod 13) /api/v1/*  |      |  per-event toggles     |
       +----------------------+      +------------------------+
```

Persistence is PostgreSQL through SQLAlchemy + Alembic. Redis is reserved
for shared rate-limit / dedup state across processes if you scale horizontally.

## Repo layout

```
app/
  api/            FastAPI router + Pydantic schemas
  config/         YAML loader, validator, packaged config.yaml
  database/       Models, session, repositories (+ alembic migrations)
  events/         In-process bus, Reservoir websocket listener, purchase detector
  inventory/      Caps, PnL, sale reconciliation
  listings/       Instant + reprice managers, profit-floor calculation
  marketplaces/   Base interface, Reservoir/OpenSea/Blur clients, Executor (paper/live)
  notifications/  Telegram dispatcher
  offers/         Manager + irregular-offer filter
  pricing/        Scoring engine + floor reference (median + panic + ridiculous)
  risk/           Risk engine + wash heuristic
  scanner/        Discovery + filter rules
  scheduler/      Async loops & supervisor
  utils/          Shared logger
  main.py         FastAPI entrypoint
alembic/          Schema migrations
tests/            Pure-logic unit tests
Dockerfile        Bot image
docker-compose.yml  Postgres + Redis + bot
pyproject.toml    Dependencies
Plan.txt          Original spec
```

## Setup

### 1. Local (recommended for development)

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

cp .env.example .env                 # fill in API keys
# Edit app/config/config.yaml to taste — every threshold from the spec lives there.

alembic upgrade head
uvicorn app.main:app --reload
```

Dashboard at <http://localhost:8000/docs>.

### 2. Docker

```bash
cp .env.example .env
docker compose up --build
```

Postgres + Redis + bot are wired up; the bot runs migrations on boot.

## Configuration

Two layers — environment (secrets, hostnames) and YAML (all behaviour).

- `.env` — see `.env.example`. Holds API keys, DB URL, wallet (live-only),
  Telegram token, and the `TRADING_MODE` override.
- `app/config/config.yaml` — every tunable from the spec. There are **no
  hardcoded values** in the strategy code.

### Paper vs Live

- `TRADING_MODE=paper` (default) — the `Executor` short-circuits all
  marketplace writes, returns deterministic fake order IDs, and persists
  them like real orders. You get a full trace through the database without
  risking ETH.
- `TRADING_MODE=live` — `Executor.place_bid` calls Reservoir's
  `/execute/bid/v5`. **You must provide `WALLET_ADDRESS`, `WALLET_PRIVATE_KEY`,
  and `RPC_URL`** in `.env`, and you must wire the returned signing steps
  to `eth_account` (the hook is in `marketplaces/reservoir.py`). Live order
  cancellation and direct listing submission are stubbed at the executor
  level and intentionally refuse to act until you complete the signer.

The same flag controls the listing engine — paper mode produces paper
listing IDs; live mode requires a wired signer.

## API endpoints (dashboard, module 13)

All under `/api/v1`:

| Path                                        | Purpose                                |
|---------------------------------------------|----------------------------------------|
| `GET /health`                               | Status, trading mode, current counters |
| `GET /collections`                          | Active (non-paused, non-blacklisted)   |
| `GET /collections/{id}/metrics`             | Time-series of scanner snapshots       |
| `GET /opportunities?limit=25`               | Top scored opportunities right now     |
| `GET /offers?active_only=true`              | Our outstanding bids                   |
| `GET /inventory?open_only=true`             | Held NFTs + cost basis                 |
| `GET /listings?active_only=true`            | Our outstanding listings               |
| `GET /trades?limit=50`                      | Realised buys / sells                  |
| `GET /risk-events?limit=50`                 | Pause + risk log                       |
| `GET /pnl`                                  | Realised + unrealised PnL              |
| `POST /collections/{id}/blacklist`          | Manual blacklist                       |

OpenAPI/Swagger at `/docs`.

## Telegram alerts (module 14)

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`. Per-event toggles
and dedup window live in `notifications.telegram` of the YAML.

Supported events: offer placed, offer outbid, offer filled, NFT listed,
NFT sold, repricing event, risk pause, collection blacklisted.

## Running the strategy loops

`SchedulerSupervisor` (`app/scheduler/loops.py`) runs five interval loops
plus the websocket listener. Cadences are config-driven:

```yaml
scheduler:
  scanner_interval_seconds: 60      # rescan watchlist
  offer_loop_interval_seconds: 15   # re-bid where competitive
  listing_loop_interval_seconds: 20 # not used directly (event-driven)
  reprice_loop_interval_seconds: 45 # continuous repricing
  risk_loop_interval_seconds: 30    # pause triggers
  inventory_loop_interval_seconds: 60  # reconcile sales
```

The instant-list-after-buy flow is event-driven via the in-process bus
(`Events.NFT_ACQUIRED → ListingManager.list_one`), not a polling loop.

## Tests

```bash
pytest -q
```

Pure-logic coverage:

- `test_scoring.py` — score factor maths + clip-at-1 behaviour
- `test_floor.py` — median, panic-gap, ridiculous-gap branches (spec examples)
- `test_offer_validator.py` — abnormal-offer drop + best/next valid offer
- `test_listing_pricing.py` — fee + royalty floor, undercut, profit-floor clamp
- `test_filters.py` — eligibility, blacklist, spread, volume rejection
- `test_wash.py` — wash heuristic thresholds
- `test_config.py` — packaged YAML validates, cross-field rule enforced

## Going to live trading — checklist

1. Fund a dedicated wallet (treat it as throwaway capital).
2. Set `WALLET_ADDRESS`, `WALLET_PRIVATE_KEY`, `RPC_URL` in `.env`.
3. Wire the Reservoir execute-signing flow:
   `app/marketplaces/reservoir.py::execute_bid` posts the order; the
   returned `steps[]` must be signed with `eth_account.Account.sign_message`
   and the signed payload re-posted to Reservoir.
4. Implement `Executor.place_listing` and `Executor.cancel_*` in live mode
   the same way (currently they refuse to act and log a warning).
5. Set `TRADING_MODE=live` in `.env`. Verify in `/api/v1/health`.
6. Tighten `inventory.max_total_capital_eth` and risk thresholds before
   first live run — the defaults are conservative for paper but you should
   re-tune for your risk tolerance.

## Safety notes

- The bot will refuse to bid when:
  * The competing-offer book is thinner than `offers.min_competing_offers`
  * Computed target exceeds `floor * offers.max_offer_ratio`
  * The collection is paused or blacklisted
- Repricing will never set a price below `cost_basis + fee + royalty + min_profit`.
- Floor references run through panic-gap and ridiculous-gap protection
  before any pricing decision.
- Risk pauses persist in `collections.paused_until`; the cooldown clears
  automatically.

## License

Private. Use at your own risk; trading is not investment advice.
