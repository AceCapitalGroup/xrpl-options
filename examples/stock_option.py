"""
A stock-style option on the XRPL testnet, start to finish.

  - a test stock (TSTK) and a test dollar (TDOL), both lockable in escrow
  - a reference price published on the ledger by two price publishers
  - a buyer's signed request, two competing sellers, and the checks that
    throw out a forged request, an overpriced quote and a tampered quote

Path 6: call on 10 TSTK, strike 190 TDOL a share, requested, quoted by two
        sellers, cheapest accepted, price rises, exercised.
Path 7: put on 10 TSTK, strike 185 TDOL a share, requested, one quote,
        left to expire.

Nothing here is a real share, a real dollar or a real price.

Usage:  python examples/stock_option.py          # both paths
        python examples/stock_option.py 6        # only the one you name
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xrpl_options import oracle, pricing, rfq  # noqa: E402
from xrpl_options.core import (  # noqa: E402
    EXPLORER, connect, exercise, expire, faucet_wallets, new_secret, save_result, token,
)
from xrpl_options.stock import DOLLAR, STOCK, setup_stock_and_dollar  # noqa: E402
from xrpl.models.requests import AccountLines  # noqa: E402

VOL = 0.35          # typed in; the ledger cannot supply it
SHARES = 10


def holdings(client, issuer, codes, **wallets):
    out = {}
    for name, w in wallets.items():
        lines = client.request(AccountLines(account=w.address, peer=issuer.address,
                                            ledger_index="validated")).result["lines"]
        bal = {l["currency"]: l["balance"] for l in lines}
        out[name] = {STOCK: bal.get(codes["stock"], "0"), DOLLAR: bal.get(codes["dollar"], "0")}
    return out


def show(label, h):
    print(f"  {label:11} " + "   ".join(f"{k} {v}" for k, v in h.items()))


def expect_refusal(label, exc, fn):
    try:
        fn()
    except exc as e:
        print(f"  refused, as it should be: {label}: {e}")
        return {"check": label, "refused": True, "reason": str(e)}
    raise SystemExit(f"FAILED: {label} was not refused")


def main(which):
    client = connect()
    print("Connected to testnet. Funding six faucet wallets...")
    issuer, pub_a, pub_b, seller_a, seller_b, buyer = faucet_wallets(client, 6)
    people = dict(seller_a=seller_a, seller_b=seller_b, buyer=buyer)
    codes = setup_stock_and_dollar(
        client, issuer, [seller_a, seller_b, buyer],
        shares={w.address: 100 for w in (seller_a, seller_b, buyer)},
        dollars={w.address: 50_000 for w in (seller_a, seller_b, buyer)})
    S = lambda v: token(codes["stock"], issuer.address, v)      # noqa: E731
    D = lambda v: token(codes["dollar"], issuer.address, v)     # noqa: E731
    sources = [{"account": pub_a.address, "document_id": 1},
               {"account": pub_b.address, "document_id": 1}]

    def set_price(a, b):
        oracle.publish(client, pub_a, 1, STOCK, a)
        oracle.publish(client, pub_b, 1, STOCK, b)
        m = oracle.median(client, sources, STOCK)
        print(f"  on-ledger price: {a} and {b} published, median {m['median']}")
        return m

    if 6 in which:
        print("\n== 6_stock_call_requested_quoted_exercised")
        strike, seconds = 190.0, 600
        p0 = set_price(187.40, 187.60)
        fair = pricing.price("call", p0["median"], strike, seconds / pricing.SECONDS_PER_YEAR,
                             VOL) * SHARES
        # A ten-minute option is worth almost nothing, so the demo quotes a
        # floor of 5 TDOL to keep the amounts readable.
        fair = max(fair, 5.0)
        secret = new_secret()
        before = holdings(client, issuer, codes, **people)
        request = rfq.make_request(client, buyer, "call", S(SHARES), D(strike * SHARES),
                                   D(round(fair * 1.5, 2)), secret, seconds)
        checks = []
        forged = copy.deepcopy(request)
        forged["body"]["max_premium"]["value"] = "0.01"
        checks.append(expect_refusal("request altered after signing", rfq.BadRequest,
                                     lambda: rfq.quote(client, seller_a, forged, D(0.01))))
        checks.append(expect_refusal("quote above the buyer's maximum", rfq.BadQuote,
                                     lambda: rfq.quote(client, seller_a, request, D(fair * 2))))
        q_a = rfq.quote(client, seller_a, request, D(round(fair * 1.2, 2)))
        q_b = rfq.quote(client, seller_b, request, D(round(fair * 0.9, 2)))
        short = copy.deepcopy(q_a)
        short["batch"]["RawTransactions"][0]["RawTransaction"]["Amount"]["value"] = "9"
        checks.append(expect_refusal("quote that locks 9 shares, not 10", rfq.BadQuote,
                                     lambda: rfq.check_quote(request, short)))
        chosen = rfq.best([q_a, q_b])
        print(f"  quotes: seller A {q_a['premium']['value']} TDOL, "
              f"seller B {q_b['premium']['value']} TDOL -> taking the lower")
        opt = rfq.accept(client, buyer, request, chosen)
        after_open = holdings(client, issuer, codes, **people)
        checks.append(expect_refusal("the losing quote, tried afterwards", Exception,
                                     lambda: rfq.accept(client, buyer, request, q_a)))
        p1 = set_price(196.10, 195.90)
        seller = seller_b if chosen["seller"] == seller_b.address else seller_a
        exercise(client, opt, buyer, seller, secret)
        after_end = holdings(client, issuer, codes, **people)
        for label, h in (("before", before), ("after open", after_open), ("after end", after_end)):
            show(label, h)
        path = save_result("6_stock_call_requested_quoted_exercised", {
            "path": "6_stock_call_requested_quoted_exercised",
            "note": "TSTK and TDOL are test tokens. Prices are made up.",
            "price_at_open": p0, "price_at_exercise": p1, "volatility_typed_in": VOL,
            "request": request, "quotes": {"seller_a": q_a["premium"], "seller_b": q_b["premium"]},
            "accepted_seller": chosen["seller"], "checks": checks, "option": opt.to_dict(),
            "balances": {"before": before, "after_open": after_open, "after_end": after_end},
            "links": {k: EXPLORER + v for k, v in opt.tx.items()}})
        print("  saved", path)

    if 7 in which:
        print("\n== 7_stock_put_requested_expired")
        strike, seconds = 185.0, 25
        p0 = set_price(187.40, 187.60)
        secret = new_secret()
        before = holdings(client, issuer, codes, **people)
        request = rfq.make_request(client, buyer, "put", S(SHARES), D(strike * SHARES),
                                   D(6), secret, seconds, grace=10)
        q = rfq.quote(client, seller_a, request, D(4))
        opt = rfq.accept(client, buyer, request, q)
        after_open = holdings(client, issuer, codes, **people)
        expire(client, opt, seller_a, buyer)
        after_end = holdings(client, issuer, codes, **people)
        for label, h in (("before", before), ("after open", after_open), ("after end", after_end)):
            show(label, h)
        path = save_result("7_stock_put_requested_expired", {
            "path": "7_stock_put_requested_expired",
            "note": "TSTK and TDOL are test tokens. Prices are made up.",
            "price_at_open": p0, "request": request, "quote": q["premium"],
            "option": opt.to_dict(),
            "balances": {"before": before, "after_open": after_open, "after_end": after_end},
            "links": {k: EXPLORER + v for k, v in opt.tx.items()}})
        print("  saved", path)


if __name__ == "__main__":
    main({int(a) for a in sys.argv[1:]} or {6, 7})
