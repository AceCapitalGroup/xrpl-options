"""
Run every path on the XRPL testnet and save what happened.

  1. Covered call, exercised        (seller locks the token, buyer locks XRP)
  2. Covered call, left to expire
  3. Cash-secured put, exercised    (seller locks XRP, buyer locks the token)
  4. Covered call opened in ONE all-or-nothing Batch, exercised

Usage:  python examples/run_all.py            # all four
        python examples/run_all.py 1 4        # only the paths you name
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xrpl_options.core import (  # noqa: E402
    EXPLORER, balances, connect, exercise, expire, faucet_wallets, new_secret,
    open_option, save_result, setup_test_token, token, xrp,
)

CUR = "TST"


def snap(client, issuer, seller, buyer):
    return {"seller": balances(client, seller.address, CUR, issuer.address),
            "buyer": balances(client, buyer.address, CUR, issuer.address)}


def report(name, opt, before, after_open, after_end):
    data = {"path": name, "option": opt.to_dict(),
            "balances": {"before": before, "after_open": after_open, "after_end": after_end},
            "links": {k: EXPLORER + v for k, v in opt.tx.items()}}
    path = save_result(name, data)
    print(f"\n== {name}")
    for label, s in (("before", before), ("after open", after_open), ("after end", after_end)):
        print(f"  {label:11} seller {s['seller']}   buyer {s['buyer']}")
    for k, v in opt.tx.items():
        print(f"  {k:15} {v}")
    print("  saved", path)


def main(which):
    client = connect()
    print("Connected to testnet. Funding three faucet wallets...")
    issuer, seller, buyer = faucet_wallets(client, 3)
    print("  issuer", issuer.address, "\n  seller", seller.address, "\n  buyer ", buyer.address)
    setup_test_token(client, issuer, [seller, buyer], CUR,
                     {seller.address: 10_000, buyer.address: 10_000})
    T = lambda v: token(CUR, issuer.address, v)  # noqa: E731

    if 1 in which:
        # Call on 1,000 TST, strike 20 XRP, premium 1 XRP.
        s = new_secret(); b0 = snap(client, issuer, seller, buyer)
        o = open_option(client, seller, buyer, "call", T(1000), xrp(20), xrp(1), s, 600)
        b1 = snap(client, issuer, seller, buyer)
        exercise(client, o, buyer, seller, s)
        report("1_covered_call_exercised", o, b0, b1, snap(client, issuer, seller, buyer))

    if 2 in which:
        s = new_secret(); b0 = snap(client, issuer, seller, buyer)
        o = open_option(client, seller, buyer, "call", T(1000), xrp(20), xrp(1), s, 20, grace=10)
        b1 = snap(client, issuer, seller, buyer)
        expire(client, o, seller, buyer)
        report("2_covered_call_expired", o, b0, b1, snap(client, issuer, seller, buyer))

    if 3 in which:
        # Put on 1,000 TST, strike 20 XRP, premium 1 XRP.
        s = new_secret(); b0 = snap(client, issuer, seller, buyer)
        o = open_option(client, seller, buyer, "put", xrp(20), T(1000), xrp(1), s, 600)
        b1 = snap(client, issuer, seller, buyer)
        exercise(client, o, buyer, seller, s)
        report("3_cash_secured_put_exercised", o, b0, b1, snap(client, issuer, seller, buyer))

    if 4 in which:
        s = new_secret(); b0 = snap(client, issuer, seller, buyer)
        o = open_option(client, seller, buyer, "call", T(1000), xrp(20), xrp(1), s, 600,
                        use_batch=True)
        b1 = snap(client, issuer, seller, buyer)
        exercise(client, o, buyer, seller, s)
        report("4_batch_open_call_exercised", o, b0, b1, snap(client, issuer, seller, buyer))


if __name__ == "__main__":
    main({int(a) for a in sys.argv[1:]} or {1, 2, 3, 4})
