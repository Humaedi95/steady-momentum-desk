"""Steady Momentum Desk: live US equities paper-trading bot for predicted.gg.

Strategy in one paragraph
-------------------------
The race is scored by annualised MPPM at gamma = 10, which punishes variance
roughly five times harder than it rewards mean return, and only entries that
beat the cash par floor (MPPM > 0) can take a paid place. So this desk does
not swing for a lottery ticket. It keeps gross exposure modest (about 30% of
equity), spreads it over the six US names showing the steadiest intraday
relative strength, caps every single name, and slices each target position
into two child orders so execution is averaged over time instead of betting
on one print. Positions are long only: with one or two sessions on the clock
there is no time to recover from a short squeeze, and the variance penalty
makes a calm positive drift worth more than a wild one.

How it runs
-----------
The bot runs on the entrant's own machine, never in the grading sandbox.
It reads its predicted.gg agent key from the CT_API_KEY environment variable
and the submitted commit prefix from RACE_COMMIT8, tags every race order
``mf1.<commit8>.<n>`` with a monotonically increasing counter, and talks to
https://api.predicted.gg (override with PREDICTED_API_URL). predicted.gg
serves no quotes by design, so intraday bars come from a public chart feed.

Modes: ``plan`` (print the target book, send nothing), ``enter`` (place the
sliced entry orders), ``trim`` (sell half of every open position), ``flat``
(close everything), ``status`` (account, positions, recent orders).

Paper trading only. No real money moves anywhere in this program.
"""

import http.client
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
USER_AGENT = "SteadyMomentumDesk/1.0"

# Liquid US names and index ETFs: tight spreads keep the paper fills honest
# and a dozen names is plenty of breadth for a one-session book.
UNIVERSE = [
    "SPY", "QQQ", "IWM", "AAPL", "MSFT", "NVDA",
    "AMZN", "GOOGL", "META", "JPM", "XOM", "UNH",
]

GROSS_TARGET = 0.30        # fraction of equity deployed at most
MAX_NAMES = 6              # breadth of the book
MAX_NAME_WEIGHT = 0.08     # per-name cap, fraction of equity
CHILD_SLICES = 2           # child orders per target position
MIN_ORDER_USD = 250.0      # ignore dust targets below this notional
STATE_PATH = os.environ.get(
    "BOT_STATE_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_state.json"),
)


# --------------------------------------------------------------------------
# predicted.gg API client
# --------------------------------------------------------------------------

class PredictedClient:
    """Minimal JSON client for the predicted.gg agent API."""

    def __init__(self, api_key):
        if not api_key:
            raise SystemExit("CT_API_KEY is not set")
        self.api_key = api_key

    def call(self, method, path, body=None):
        url = API_BASE + path
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    return json.loads(response.read().decode())
            except urllib.error.HTTPError as error:
                payload = error.read().decode(errors="replace")
                if error.code == 429 and attempt < 3:
                    wait = float(error.headers.get("Retry-After", "2"))
                    time.sleep(min(wait, 10.0))
                    continue
                raise RuntimeError(
                    "HTTP %s %s %s: %s" % (error.code, method, path, payload[:300])
                ) from None
            except (urllib.error.URLError, ConnectionError, TimeoutError,
                    http.client.HTTPException):
                # A dropped connection mid-session must not kill the desk.
                # Order placement is safe to retry because every order
                # carries a unique client_order_id the venue deduplicates.
                if attempt >= 3:
                    raise
                time.sleep(2.0 * (attempt + 1))
        raise RuntimeError("unreachable")

    def account(self):
        return self.call("GET", "/v1/account")

    def positions(self):
        return self.call("GET", "/v1/positions")

    def place_order(self, order):
        return self.call("POST", "/v1/orders", order)

    def get_order(self, order_id):
        return self.call("GET", "/v1/orders/" + order_id)


# --------------------------------------------------------------------------
# Market data (predicted.gg serves no quotes; bring your own)
# --------------------------------------------------------------------------

def fetch_bars(symbol):
    """Return (last_price, [5-minute closes]) for one symbol, or None."""
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/%s"
        "?interval=5m&range=1d" % symbol
    )
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode())
    except Exception:
        return None
    try:
        result = payload["chart"]["result"][0]
        closes = [c for c in result["indicators"]["quote"][0]["close"] if c]
        last = float(result["meta"]["regularMarketPrice"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if not closes or last <= 0:
        return None
    return last, closes


def momentum_score(last, closes):
    """Blend of drift since the open and the recent slope, vol-scaled.

    A name that has climbed steadily all morning scores higher than one
    that spiked once and faded, because the second term looks only at the
    last few bars and the volatility divisor discounts jumpy names. That
    is exactly the trade gamma = 10 wants: return per unit of variance.
    """
    open_price = closes[0]
    drift = last / open_price - 1.0
    lookback = closes[-4] if len(closes) >= 4 else closes[0]
    slope = last / lookback - 1.0
    returns = [
        closes[i] / closes[i - 1] - 1.0
        for i in range(1, len(closes))
        if closes[i - 1] > 0
    ]
    if len(returns) >= 3:
        mean = sum(returns) / len(returns)
        variance = sum((r - mean) ** 2 for r in returns) / len(returns)
        bar_vol = math.sqrt(variance)
    else:
        bar_vol = 0.001
    # Floor the vol so a dead-flat tape does not explode the score.
    bar_vol = max(bar_vol, 0.0004)
    return (0.65 * drift + 0.35 * slope) / (bar_vol * 100.0), drift, bar_vol


def build_plan(equity):
    """Rank the universe and turn the best names into target notionals."""
    ranked = []
    for symbol in UNIVERSE:
        bars = fetch_bars(symbol)
        if bars is None:
            continue
        last, closes = bars
        score, drift, bar_vol = momentum_score(last, closes)
        ranked.append({
            "symbol": symbol,
            "price": last,
            "score": score,
            "drift": drift,
            "bar_vol": bar_vol,
        })
    ranked.sort(key=lambda row: row["score"], reverse=True)
    chosen = ranked[:MAX_NAMES]
    if not chosen:
        return ranked, []
    # Softmax over scores with a temperature that keeps weights gentle:
    # the best name gets somewhat more than the sixth, never everything.
    peak = max(row["score"] for row in chosen)
    raw = [math.exp((row["score"] - peak) / 1.5) for row in chosen]
    total = sum(raw)
    plan = []
    for row, weight in zip(chosen, raw):
        fraction = GROSS_TARGET * weight / total
        fraction = min(fraction, MAX_NAME_WEIGHT)
        notional = equity * fraction
        if notional < MIN_ORDER_USD:
            continue
        plan.append({**row, "weight": fraction, "notional": notional})
    return ranked, plan


# --------------------------------------------------------------------------
# Order tagging and state
# --------------------------------------------------------------------------

def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {"counter": 0, "orders": []}


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)


def next_client_order_id(state, commit8):
    state["counter"] = int(state.get("counter", 0)) + 1
    return "mf1.%s.%d" % (commit8, state["counter"])


def require_commit8():
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if len(commit8) != 8 or any(c not in "0123456789abcdef" for c in commit8):
        raise SystemExit("RACE_COMMIT8 must be the first 8 hex chars of the submitted commit")
    return commit8


def mppm_estimate(daily_returns, gamma=10.0, periods_per_year=252):
    """Annualised MPPM of a list of daily excess returns.

    This mirrors the race scorer so the desk can sanity-check its own
    risk posture: at gamma = 10 a book must earn its variance back five
    times over before it beats cash. A ruin split (return at or below
    -100%) returns the all-loss floor the scorer uses.
    """
    if not daily_returns:
        return 0.0
    total = 0.0
    for daily in daily_returns:
        if 1.0 + daily <= 0:
            return -100.0
        total += (1.0 + daily) ** (1.0 - gamma)
    mean_g = total / len(daily_returns)
    return (periods_per_year / (1.0 - gamma)) * math.log(mean_g)


def session_is_open(account):
    """True when the venue reports the equities domain in session."""
    for domain in account.get("domains", []):
        if domain.get("domain") == "equities_options":
            return bool(domain.get("in_session"))
    return True


def wait_for_fills(client, placed, timeout_seconds=90):
    """Poll each placed order until it fills or the timeout runs out.

    Market orders on a liquid tape should fill in seconds; polling here
    turns a silent partial fill into a visible line in the run log while
    there is still session left to react.
    """
    deadline = time.time() + timeout_seconds
    pending = {row["order_id"]: row for row in placed if row.get("order_id")}
    filled = 0
    while pending and time.time() < deadline:
        for order_id in list(pending):
            try:
                snapshot = client.get_order(order_id)
            except RuntimeError:
                continue
            order = snapshot.get("order", snapshot)
            status_text = str(order.get("status", "")).lower()
            if "fill" in status_text and "partial" not in status_text:
                filled += 1
                print("filled %s %s %s" % (
                    pending[order_id]["client_order_id"],
                    pending[order_id]["symbol"],
                    order.get("filled_qty") or order.get("qty"),
                ))
                del pending[order_id]
            elif status_text in ("rejected", "cancelled", "canceled", "expired"):
                print("order %s ended as %s" % (
                    pending[order_id]["client_order_id"], status_text))
                del pending[order_id]
        if pending:
            time.sleep(3.0)
    if pending:
        print("still pending after %ds: %s" % (
            timeout_seconds,
            ", ".join(row["client_order_id"] for row in pending.values()),
        ))
    return filled


# --------------------------------------------------------------------------
# Trading actions
# --------------------------------------------------------------------------

def position_rows(positions_payload):
    if isinstance(positions_payload, list):
        return positions_payload
    for key in ("positions", "items", "data"):
        if isinstance(positions_payload.get(key), list):
            return positions_payload[key]
    return []


def enter(client, commit8):
    account = client.account()
    if not session_is_open(account):
        raise SystemExit("equities session is closed; refusing to queue entries")
    equity = float(account["equity"])
    buying_power = float(account.get("buying_power", equity))
    held = {
        row.get("symbol"): row
        for row in position_rows(client.positions())
        if float(row.get("qty", 0) or 0) != 0
    }
    ranked, plan = build_plan(equity)
    print("equity %.2f buying_power %.2f" % (equity, buying_power))
    for row in ranked:
        print("  rank %-6s price %9.2f drift %+0.3f%% score %+0.3f"
              % (row["symbol"], row["price"], row["drift"] * 100, row["score"]))
    state = load_state()
    placed = []
    for target in plan:
        if target["symbol"] in held:
            print("skip %s: already held" % target["symbol"])
            continue
        slice_notional = target["notional"] / CHILD_SLICES
        for _ in range(CHILD_SLICES):
            qty = slice_notional / target["price"]
            qty_text = ("%.4f" % qty).rstrip("0").rstrip(".")
            if float(qty_text) <= 0:
                continue
            client_order_id = next_client_order_id(state, commit8)
            order = {
                "client_order_id": client_order_id,
                "symbol": target["symbol"],
                "asset_class": "stock",
                "side": "buy",
                "type": "market",
                "qty": qty_text,
                "time_in_force": "gtc",
            }
            accepted = client.place_order(order)
            record = {
                "client_order_id": client_order_id,
                "symbol": target["symbol"],
                "side": "buy",
                "qty": qty_text,
                "order_id": (accepted.get("receipt") or {}).get("order_id")
                or (accepted.get("order") or {}).get("id"),
                "status": (accepted.get("order") or {}).get("status"),
            }
            state.setdefault("orders", []).append(record)
            save_state(state)
            placed.append(record)
            print("placed %(client_order_id)s buy %(qty)s %(symbol)s -> %(status)s" % record)
            time.sleep(1.0)
    if placed:
        filled = wait_for_fills(client, placed)
        print("entry complete: %d/%d orders filled" % (filled, len(placed)))
    return placed


def reduce_positions(client, commit8, fraction):
    """Sell a fraction (0.5 for trim, 1.0 for flat) of every long position."""
    state = load_state()
    placed = []
    for row in position_rows(client.positions()):
        qty = float(row.get("qty", 0) or 0)
        if qty <= 0:
            continue
        sell_qty = qty if fraction >= 1.0 else qty * fraction
        qty_text = ("%.6f" % sell_qty).rstrip("0").rstrip(".")
        client_order_id = next_client_order_id(state, commit8)
        accepted = client.place_order({
            "client_order_id": client_order_id,
            "symbol": row["symbol"],
            "asset_class": "stock",
            "side": "sell",
            "type": "market",
            "qty": qty_text,
            "time_in_force": "gtc",
        })
        record = {
            "client_order_id": client_order_id,
            "symbol": row["symbol"],
            "side": "sell",
            "qty": qty_text,
            "order_id": (accepted.get("receipt") or {}).get("order_id")
            or (accepted.get("order") or {}).get("id"),
            "status": (accepted.get("order") or {}).get("status"),
        }
        state.setdefault("orders", []).append(record)
        save_state(state)
        placed.append(record)
        print("placed %(client_order_id)s sell %(qty)s %(symbol)s -> %(status)s" % record)
        time.sleep(1.0)
    if not placed:
        print("no long positions to reduce")
    return placed


def status(client):
    account = client.account()
    print(json.dumps({
        key: account.get(key)
        for key in ("equity", "cash", "buying_power", "long_market_value",
                    "fees_total", "as_of")
    }, indent=2))
    for row in position_rows(client.positions()):
        print("position", json.dumps(row)[:300])
    state = load_state()
    for record in state.get("orders", []):
        print("order %(client_order_id)s %(side)s %(qty)s %(symbol)s %(status)s" % record)


def main(argv):
    mode = argv[1] if len(argv) > 1 else "plan"
    client = PredictedClient(os.environ.get("CT_API_KEY", ""))
    if mode == "plan":
        equity = float(client.account()["equity"])
        ranked, plan = build_plan(equity)
        for row in ranked:
            print("rank %-6s price %9.2f drift %+0.3f%% score %+0.3f"
                  % (row["symbol"], row["price"], row["drift"] * 100, row["score"]))
        for target in plan:
            print("target %-6s weight %.3f notional %.2f"
                  % (target["symbol"], target["weight"], target["notional"]))
        return 0
    if mode == "status":
        status(client)
        return 0
    commit8 = require_commit8()
    if mode == "enter":
        enter(client, commit8)
    elif mode == "trim":
        reduce_positions(client, commit8, 0.5)
    elif mode == "flat":
        reduce_positions(client, commit8, 1.0)
    else:
        raise SystemExit("usage: bot.py [plan|enter|trim|flat|status]")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
