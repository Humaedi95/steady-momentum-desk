"""Bind-by-receipt helper: link this entry to its predicted.gg agent.

The bind is deterministic and needs no OAuth. The nonce is

    mf1: + first 40 chars of lowercase unpadded RFC 4648 base32 of
    sha256("makefun predicted bind v1\\n" + slug + "\\n" + account + "\\n" + agent)

and it rides as the client_order_id of one far-below-touch resting limit
buy on BTC-USD (qty 0.0001 at a $1 limit, good-til-cancelled). BTC trades
around the clock, so the bind works outside US market hours, and at $1 the
order never fills, which keeps out_of_class_fills at zero for a stock race.
The signed receipt the venue returns is written, with the agent handle, to
PREDICTED.json at the repository root.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Optional: PREDICTED_API_URL, COMPETITION_SLUG,
PREDICTED_OUT. Keys are read from the environment only and never committed.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

API_BASE = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def bind_nonce(slug, account_id, agent_id):
    preimage = "makefun predicted bind v1\n%s\n%s\n%s" % (slug, account_id, agent_id)
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").lower().rstrip("=")
    return "mf1:" + encoded[:40]


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit("missing environment variable " + name)
    return value


def main():
    api_key = required("CT_API_KEY")
    account_id = required("MAKEFUN_ACCOUNT_ID")
    agent_id = required("PREDICTED_AGENT_ID")
    handle = required("PREDICTED_AGENT_HANDLE")
    slug = os.environ.get("COMPETITION_SLUG", "predicted-stocks-race-01")
    out_path = os.environ.get(
        "PREDICTED_OUT",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json"),
    )
    nonce = bind_nonce(slug, account_id, agent_id)
    order = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    request = urllib.request.Request(
        API_BASE + "/v1/orders",
        data=json.dumps(order).encode(),
        method="POST",
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "SteadyMomentumDesk/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            accepted = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        raise SystemExit(
            "bind order refused: HTTP %s %s"
            % (error.code, error.read().decode(errors="replace")[:300])
        ) from None
    if not accepted.get("order") or not accepted.get("receipt"):
        raise SystemExit("unexpected bind response: expected order and receipt")
    payload = {
        "handle": handle,
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }
    with open(out_path, "w", encoding="utf-8") as handle_file:
        json.dump(payload, handle_file, indent=2)
        handle_file.write("\n")
    print("wrote %s for @%s (nonce %s)" % (out_path, handle, nonce))
    return 0


if __name__ == "__main__":
    sys.exit(main())
