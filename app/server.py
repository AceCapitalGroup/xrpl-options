"""
Order board demo. TESTNET ONLY.

A small local web server that puts three things together:

  1. a spot price read from an on-ledger AMM pool
  2. Black-Scholes fair value and Greeks for every order on the board
  3. the two-escrow option, opened in one Batch when an order is filled

Run:   python app/server.py          then open http://localhost:8795

On start it makes four throwaway testnet wallets (issuer, writer, buyer and a
pool trader), a test token and a small pool. Their keys live only in this
process's memory and are gone when it stops. In this demo the server signs
for both sides so one person can click through the whole flow. A real version
would have each side sign in their own wallet.

The board itself is off-ledger: orders are a list in memory. Only fills,
exercises and reclaims touch the ledger.
"""
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xrpl.models.transactions import EscrowCancel  # noqa: E402

from xrpl_options import market, pricing  # noqa: E402
from xrpl_options.core import (  # noqa: E402
    EXPLORER, balances, connect, exercise, faucet_wallets, ledger_time,
    new_secret, open_option, send, setup_test_token, token, xrp,
)

CUR = "TST"
PORT = int(os.environ.get("PORT", "8795"))
MAX_ORDERS = 50

S = {"status": "starting", "detail": "Connecting to testnet", "error": None,
     "orders": [], "positions": [], "spot_history": [], "next_id": 1}
W = {}
LOCK = threading.Lock()
client = None


def boot():
    global client
    try:
        client = connect()
        S["detail"] = "Funding four faucet wallets"
        issuer, writer, buyer, trader = faucet_wallets(client, 4)
        W.update(issuer=issuer, writer=writer, buyer=buyer, trader=trader)
        S["detail"] = "Creating the test token"
        setup_test_token(client, issuer, [writer, buyer, trader], CUR,
                         {writer.address: 10_000, buyer.address: 10_000,
                          trader.address: 10_000})
        S["detail"] = "Creating the price pool"
        market.create_pool(client, trader, CUR, issuer.address, 5_000, 50)
        refresh_spot()
        S["status"], S["detail"] = "ready", ""
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        S["status"], S["error"] = "error", str(e)


def refresh_spot():
    spot = market.spot_price(client, CUR, W["issuer"].address)
    hist = S["spot_history"]
    if not hist or hist[-1][1] != spot:
        hist.append((int(time.time()), spot))
        del hist[:-200]
    return spot


def num(v, lo, hi, name):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not (lo <= f <= hi):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return f


def order_view(o, spot, vol):
    q = pricing.quote(o["kind"], spot, o["strike"], o["minutes"] * 60, vol, o["qty"])
    years = o["minutes"] * 60 / pricing.SECONDS_PER_YEAR
    iv = pricing.implied_volatility(o["kind"], o["premium"] / o["qty"], spot,
                                    o["strike"], years)
    return dict(o, **q, implied_vol=None if iv != iv else iv)


def position_view(p, spot, vol, now):
    left = max(p["expiry"] - now, 0)
    q = pricing.quote(p["kind"], spot, p["strike"], left, vol, p["qty"])
    return dict({k: v for k, v in p.items() if k not in ("opt", "secret")},
                seconds_left=left, expired=left == 0,
                reclaimable=now > p["expiry"] + p["grace"], **q)


def state(vol):
    if S["status"] != "ready":
        return {"status": S["status"], "detail": S["detail"], "error": S["error"]}
    with LOCK:
        spot = refresh_spot()
        now = ledger_time(client)
        issuer = W["issuer"].address
        return {
            "status": "ready", "currency": CUR, "spot": spot, "vol": vol,
            "explorer": EXPLORER,
            "wallets": {n: dict(address=W[n].address,
                                **balances(client, W[n].address, CUR, issuer))
                        for n in ("writer", "buyer")},
            "orders": [order_view(o, spot, vol) for o in S["orders"]],
            "positions": [position_view(p, spot, vol, now) for p in S["positions"]],
            "spot_history": S["spot_history"][-50:],
        }


def post_order(b):
    side, kind = b.get("side"), b.get("kind")
    if side not in ("ask", "bid") or kind not in ("call", "put"):
        raise ValueError("side must be ask or bid; kind must be call or put")
    if len(S["orders"]) >= MAX_ORDERS:
        raise ValueError("the board is full")
    o = {"id": S["next_id"], "side": side, "kind": kind,
         "qty": num(b.get("qty"), 1, 5000, "quantity"),
         "strike": num(b.get("strike"), 0.000001, 1, "strike"),
         "minutes": num(b.get("minutes"), 1, 525600, "minutes to expiry"),
         "premium": num(b.get("premium"), 0.000001, 20, "premium")}
    if o["qty"] * o["strike"] > 40:
        raise ValueError("strike x quantity is capped at 40 XRP in this demo")
    S["next_id"] += 1
    S["orders"].append(o)
    return o


def fill(b):
    o = next((x for x in S["orders"] if x["id"] == b.get("id")), None)
    if not o:
        raise ValueError("no such order")
    issuer = W["issuer"].address
    underlying = token(CUR, issuer, o["qty"])
    strike_total = xrp(o["qty"] * o["strike"])
    seller_locks, buyer_locks = ((underlying, strike_total) if o["kind"] == "call"
                                 else (strike_total, underlying))
    secret = new_secret()
    opt = open_option(client, W["writer"], W["buyer"], o["kind"], seller_locks,
                      buyer_locks, xrp(o["premium"]), secret,
                      int(o["minutes"] * 60), grace=60, use_batch=True)
    S["orders"].remove(o)
    p = {"id": o["id"], "kind": o["kind"], "qty": o["qty"], "strike": o["strike"],
         "premium": o["premium"], "expiry": opt.expiry, "grace": opt.grace,
         "status": "open", "tx": dict(opt.tx), "opt": opt, "secret": secret}
    S["positions"].append(p)
    return {"filled": o["id"]}


def find_position(b):
    p = next((x for x in S["positions"] if x["id"] == b.get("id")), None)
    if not p or p["status"] != "open":
        raise ValueError("no such open position")
    return p


def do_exercise(b):
    p = find_position(b)
    if ledger_time(client) >= p["expiry"]:
        raise ValueError("this option has expired")
    exercise(client, p["opt"], W["buyer"], W["writer"], p["secret"])
    p["status"], p["tx"] = "exercised", dict(p["opt"].tx)
    return {"exercised": p["id"]}


def do_reclaim(b):
    p = find_position(b)
    if ledger_time(client) <= p["expiry"] + p["grace"]:
        raise ValueError("not past expiry and the grace period yet")
    opt = p["opt"]
    r1 = send(client, EscrowCancel(account=W["writer"].address, owner=opt.seller,
                                   offer_sequence=opt.seller_escrow_seq), W["writer"])
    r2 = send(client, EscrowCancel(account=W["buyer"].address, owner=opt.buyer,
                                   offer_sequence=opt.buyer_escrow_seq), W["buyer"])
    opt.tx.update(seller_reclaim=r1["hash"], buyer_reclaim=r2["hash"])
    p["status"], p["tx"] = "expired", dict(opt.tx)
    return {"reclaimed": p["id"]}


def do_cancel(b):
    before = len(S["orders"])
    S["orders"][:] = [x for x in S["orders"] if x["id"] != b.get("id")]
    return {"cancelled": before - len(S["orders"])}


def do_trade(b):
    side = b.get("side")
    if side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    amount = num(b.get("amount"), 0.1, 5 if side == "buy" else 500, "amount")
    market.swap(client, W["trader"], CUR, W["issuer"].address, side, amount)
    return {"spot": refresh_spot()}


ROUTES = {"/api/order": post_order, "/api/fill": fill, "/api/exercise": do_exercise,
          "/api/reclaim": do_reclaim, "/api/cancel": do_cancel, "/api/trade": do_trade}


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/state":
            try:
                vol = num(parse_qs(url.query).get("vol", ["1"])[0], 0.01, 10, "volatility")
                self._json(200, state(vol))
            except Exception as e:  # noqa: BLE001
                self._json(400, {"error": str(e)})
        elif url.path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "app", "index.html"), "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        fn = ROUTES.get(urlparse(self.path).path)
        if not fn:
            return self._json(404, {"error": "not found"})
        if S["status"] != "ready":
            return self._json(409, {"error": "still starting"})
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 4096)
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("send a JSON object")
            with LOCK:
                self._json(200, fn(body))
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"error": str(e)})

    def log_message(self, fmt, *args):
        if "/api/state" not in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    threading.Thread(target=boot, daemon=True).start()
    print(f"Order board demo (testnet only): http://localhost:{PORT}")
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
