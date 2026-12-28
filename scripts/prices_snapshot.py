#!/usr/bin/env python3
"""Refresh prices/index.json (the machine-readable /prices/ page) from the LIVE x402 402 quotes. stdlib only.

Every paid route is requested once WITHOUT a payment header (an unpaid GET: the API answers 402 with its quote and
nothing is ever paid or settled). The snapshot records each accepted asset's exact amount and payTo, and fails if a
USD-pegged amount differs from the site's price table (site_pages.TRUST_PRICES): the page can never show a price the
live 402 does not quote.
  python3 scripts/prices_snapshot.py            # write prices/index.json
  python3 scripts/prices_snapshot.py --check    # compare the checked-in snapshot with the live quotes, write nothing
  python3 scripts/prices_snapshot.py --refresh  # publish.sh: rewrite only if a quote changed; prints the path if written

--refresh (Nov 23, 2026) keeps /prices/ current: until then the snapshot was only rewritten by hand, so the page said
"checked Oct 29" and showed Oct 29 XRP amounts for weeks. publish.sh runs it before every page build. It rewrites the
file only when an amount, asset, chain or payTo in a live quote differs from the snapshot (XRP moves with the XRP/USD
rate, so in practice about once a day), and never on a USD-pegged mismatch with the site table or a non-402 answer:
those exit 1 and the old snapshot stays (publish.sh only warns).

Dec 28, 2026: two more paid routes from the live /.well-known/x402 are appended after the four fixed routes:
GET /v1/trust/check/high-value (price depends on the stated amount: the 402 quote's own note gives the rule, the minimum
and the maximum; checked against live quotes at several amounts) and GET /v1/fleet/check (fixed, per call on the XRP
Ledger or Stellar). The four existing entries keep their fields unchanged; the new entries add fields only.
"""
import datetime as dt, json, os, re, sys, urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_pages as sp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "prices", "index.json")
API = "https://api.lumitrades.io"
EX = "https%3A%2F%2Fapi.example.com%2Fv1%2Fdata"
# route, path template (as in TRUST_PRICES), the unpaid URL that returns the 402 quote
ROUTES = [
    ("verdict", "GET /v1/verdict?url=", f"/v1/verdict?url={EX}"),
    ("vendor_report", "GET /v1/trust/vendors/{id}/report", "/v1/trust/vendors/{id}/report"),
    ("receipts", "GET /v1/trust/receipts?seller=", "/v1/trust/receipts"),   # bare path: the live 402 quote, no seller named
    ("batch_check", "GET /v1/check/batch?urls=", f"/v1/check/batch?urls={EX},data.example.org"),
]
# Routes added Dec 28, 2026 (after the four above, so existing entries keep their place).
HV_PATH = f"/v1/trust/check/high-value?url={EX}&amount=1"   # amount=1 quotes the minimum; the price depends on amount
HV_PROBE_AMOUNTS = ("1", "10", "100")   # floor, the note's own example, and the cap
FLEET_PATH = "/v1/fleet/check?subject=api.example.com"
FLEET_PATH_TWO = "/v1/fleet/check?subject=api.example.com,data.example.org"   # two identifiers: checks the per-identifier price
DECIMALS = {"eip155:8453": 6, "stellar:pubnet": 7}   # atomic units; XRP is in drops (6); XRPL IOUs are decimal strings
CHAIN = {"eip155:8453": "Base", "xrpl:0": "XRP Ledger", "stellar:pubnet": "Stellar"}
FREE = [
    ("Pay check: allow / warn / block with reasons (100 a day per IP and per key)", "GET /v1/trust/check?url="),
    ("Signed check from Lumi's record (same label as /v1/verdict)", "GET /v1/check?url="),
    ("Seller lookup and vendor trust list", "GET /v1/trust/vendors"),
    ("Verify a signed test-buy receipt", "POST /v1/trust/receipts/verify"),
    # Dec 28, 2026: free wallet pattern check, one identifier per call; cap from the API source
    # (fleet_guard.ts FLEET_GUARD.free: 10 a day per network and per wallet header, 5 a minute).
    ("Wallet pattern check, free version, one identifier per call (10 a day per network and per wallet header, 5 a minute)",
     "GET /v1/fleet/check/free?subject="),
]
PROOF = {
    "test_buy_wallets": f"{API}/v1/check/wallets",
    "signing_keys": f"{API}/v1/check/keys",
    "verify_receipt": f"{API}/v1/trust/receipts/verify",
    "dated_test_buys": "https://lumitrades.io/trust/",
    "how_tested": "https://lumitrades.io/how-it-works/",
    "sample_previews": f"{API}/v1/samples",
    "x402_discovery": f"{API}/.well-known/x402",
}



def _get(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "lumi-site-prices/1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def _amount(a):
    sym = (a.get("extra") or {}).get("symbol") or ("XRP" if a["asset"] == "XRP" else "USDC")
    raw = str(a["amount"])
    if a["asset"] == "XRP":
        val = f"{int(raw) / 1e6:.6f}".rstrip("0").rstrip(".")
    elif a["network"] in DECIMALS or (raw.isdigit() and "decimals" in (a.get("extra") or {})):
        dec = int((a.get("extra") or {}).get("decimals", DECIMALS.get(a["network"], 0)))
        val = f"{int(raw) / 10 ** dec:.7f}".rstrip("0").rstrip(".")
    else:
        val = raw
    return {"network": a["network"], "chain": CHAIN.get(a["network"], a["network"]), "asset": sym, "amount": val,
            "amount_raw": raw, "pay_to": a["payTo"], "usd_pegged": sym != "XRP"}


def _accepts(q, ep, usd):
    """The quote's payment options for the networks the site lists (CHAIN), one row per network/asset/amount/payTo.
    A network the site does not list yet (Dec 11, 2026: the API added Incentiv, eip155:24101, on the vendor report)
    is left out of prices/index.json and the /prices/ page instead of failing the whole refresh; listing a new chain
    is a copy decision. A USD-pegged option that disagrees with the site table still stops the refresh."""
    opts, seen, skipped = [], set(), {}
    for a in q.get("accepts", []):
        if a.get("network") not in CHAIN:
            skipped[a.get("network")] = skipped.get(a.get("network"), 0) + 1
            continue
        o = _amount(a)
        if o["usd_pegged"] and float(o["amount"]) != float(usd):
            raise SystemExit(f"prices_snapshot: {ep} quotes {o['amount']} {o['asset']} on {o['chain']}, the site table says ${usd}")
        key = (o["network"], o["asset"], o["amount"], o["pay_to"])
        if key not in seen:   # the same option offered under two schemes is one row on the page
            seen.add(key)
            opts.append(o)
    for net, n in skipped.items():
        print(f"prices_snapshot: {ep}: left out {n} option(s) on {net} (network not listed on the site)", file=sys.stderr)
    return opts


def _quote(path):
    status, q = _get(API + path)
    if status != 402:
        raise SystemExit(f"prices_snapshot: {path} answered {status}, not a 402 quote")
    return q


def _usd_of(opts):
    """The one USD price a quote's USD-pegged options agree on, or refuse."""
    vals = {float(o["amount"]) for o in opts if o["usd_pegged"]}
    if len(vals) != 1:
        raise SystemExit(f"prices_snapshot: USD-pegged options disagree within one quote: {sorted(vals)}")
    return vals.pop()


def _num(v):
    return f"{v:.6f}".rstrip("0").rstrip(".")


def _accepts_rule(q, ep):
    """Like _accepts, but for a route with no fixed site-table price: listed networks only, one row per option."""
    opts, seen = [], set()
    for a in q.get("accepts", []):
        if a.get("network") not in CHAIN:
            print(f"prices_snapshot: {ep}: left out an option on {a.get('network')} (network not listed on the site)", file=sys.stderr)
            continue
        o = _amount(a)
        key = (o["network"], o["asset"], o["amount"], o["pay_to"])
        if key not in seen:
            seen.add(key)
            opts.append(o)
    if not opts:
        raise SystemExit(f"prices_snapshot: {ep}: the live 402 quote has no option on a listed network")
    return opts


HV_NOTE = re.compile(r"(\d+(?:\.\d+)?)% of the stated payment amount \(amount, USD\), minimum \$(\d+(?:\.\d+)?), "
                     r"maximum \$(\d+(?:\.\d+)?)")
HV_EXAMPLE = re.compile(r"amount=(\d+(?:\.\d+)?) costs \$(\d+(?:\.\d+)?)")


def _hv_price(amount, pct, lo, hi):
    return min(max(amount * pct / 100, lo), hi)


def high_value_entry(wallets):
    """The high-value check: priced as a share of the stated amount, with a floor and a cap. The rule, minimum and
    maximum are copied from the live 402 quote's note and checked against live quotes at several amounts (and the
    note's own example); any disagreement stops the refresh, like a fixed price that disagrees with the site table."""
    ep = "GET /v1/trust/check/high-value?url=&amount="
    q = _quote(HV_PATH)
    note = q.get("note") or ""
    m = HV_NOTE.search(note)
    if not m:
        raise SystemExit(f"prices_snapshot: {ep}: the live 402 quote no longer states its price rule in the known form")
    pct, lo, hi = (float(x) for x in m.groups())
    rule = m.group(0)
    checks = [(a, None) for a in HV_PROBE_AMOUNTS]
    ex = HV_EXAMPLE.search(note)
    if ex and ex.group(1) not in HV_PROBE_AMOUNTS:
        checks.append((ex.group(1), float(ex.group(2))))
    elif ex:
        checks = [(a, float(ex.group(2)) if a == ex.group(1) else s) for a, s in checks]
    quotes = {"1": q}
    for amount, stated in checks:
        qa = quotes.get(amount) or _quote(f"/v1/trust/check/high-value?url={EX}&amount={amount}")
        if (qa.get("note") or "") != note:
            raise SystemExit(f"prices_snapshot: {ep}: the price rule differs between live quotes (amount={amount})")
        got = _usd_of(_accepts_rule(qa, f"{ep} (amount={amount})"))
        want = _hv_price(float(amount), pct, lo, hi)
        if abs(got - want) > 1e-9 or (stated is not None and abs(stated - got) > 1e-9):
            raise SystemExit(f"prices_snapshot: {ep}: amount={amount} quotes ${got}, the rule '{rule}' gives ${_num(want)}")
    opts = _accepts_rule(q, ep)
    for o in opts:
        wallets.setdefault(o["network"], o["pay_to"])
    return {"route": "high_value_check", "endpoint": ep, "price_usd": _num(lo), "quote_url": API + HV_PATH,
            "accepts": opts, "xrp_note": XRP_NOTE,
            "price_varies": True, "price_rule": rule, "price_min_usd": _num(lo), "price_max_usd": _num(hi),
            "price_percent": _num(pct), "quoted_amount_usd": "1",
            "price_note": "price_usd and accepts are the quote for amount=1 (the minimum); the price depends on the stated amount, see price_rule."}


FLEET_DESC = re.compile(r"(\d+(?:\.\d+)?) USD per call")


def fleet_entry(wallets):
    """The wallet pattern check: a fixed per-call price, copied from the live 402 quote and checked against the
    price the same quote's resource description states."""
    ep = "GET /v1/fleet/check?subject="
    q = _quote(FLEET_PATH)
    opts = _accepts_rule(q, ep)
    usd = _usd_of(opts)
    m = FLEET_DESC.search((q.get("resource") or {}).get("description") or "")
    if not m or abs(float(m.group(1)) - usd) > 1e-12:
        raise SystemExit(f"prices_snapshot: {ep}: the live 402 quote (${_num(usd)}) and its description ({m and m.group(1)}) disagree")
    for o in opts:
        wallets.setdefault(o["network"], o["pay_to"])
    # Per identifier (Dec 28, 2026): the live quote for two identifiers must be exactly twice the one-identifier quote.
    usd2 = _usd_of(_accepts_rule(_quote(FLEET_PATH_TWO), f"{ep} (two identifiers)"))
    if abs(usd2 - 2 * usd) > 1e-9:
        raise SystemExit(f"prices_snapshot: {ep}: two identifiers quote ${_num(usd2)}, not twice the one-identifier quote ${_num(usd)}")
    entry = {"route": "fleet_check", "endpoint": ep, "price_usd": _num(usd), "quote_url": API + FLEET_PATH,
             "accepts": opts, "xrp_note": XRP_NOTE,
             "price_per": "identifier",
             "price_rule": f"${_num(usd)} per identifier checked; a request with n identifiers costs n x ${_num(usd)}.",
             "price_rule_checked": f"live unpaid quotes: 1 identifier ${_num(usd)}, 2 identifiers ${_num(usd2)}"}
    if q.get("note"):
        entry["networks_note"] = q["note"]
    return entry


XRP_NOTE = "XRP is quoted at the live XRP/USD rate on every call; the XRP amount here is the quote at as_of."


def snapshot():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    table = {ep: pr for _, ep, pr in sp.TRUST_PRICES}
    paid, wallets = [], {}
    for route, ep, path in ROUTES:
        probe = path.replace("{id}", sp.BADGE_EXAMPLE)
        status, q = _get(API + probe)
        if status != 402:
            raise SystemExit(f"prices_snapshot: {probe} answered {status}, not a 402 quote")
        usd = table[ep].lstrip("$")
        opts = _accepts(q, ep, usd)
        for o in opts:
            wallets.setdefault(o["network"], o["pay_to"])
        paid.append({"route": route, "endpoint": ep, "price_usd": usd, "quote_url": API + path,
                     "accepts": opts, "xrp_note": XRP_NOTE})
    paid.append(high_value_entry(wallets))
    paid.append(fleet_entry(wallets))
    return {
        "kind": "lumi_prices",
        "name": "Lumi Trades: x402 seller trust you can verify",
        "as_of": now.isoformat().replace("+00:00", "Z"),
        "as_of_ct": now.astimezone(ZoneInfo("America/Chicago")).strftime("%b %-d, %Y %-I:%M %p %Z"),
        "method": "Each price is copied from the live x402 402 quote of an unpaid GET to quote_url at as_of. Request quote_url yourself to see the current quote; the quote you pay against is the one that applies.",
        "intent": {"check a seller before paying": f"{API}/v1/verdict?url=<x402 resource URL>"},
        "paid": paid,
        "free": [{"name": n, "endpoint": ep} for n, ep in FREE],
        "pay_to_rule": "Always take Lumi's payTo from the live 402 quote or /.well-known/x402, never from a past transfer.",
        "pay_to": [{"network": n, "chain": CHAIN.get(n, n), "address": a} for n, a in sorted(wallets.items())],
        "proof": PROOF,
        "never_charged": "Bad input is refused before any quote (4xx) and the API answers 503 'Not charged.' when it cannot answer.",
        "disclaimer": "Paying Lumi never changes a score or label. Observations, not a guarantee.",
    }


def _sans_time(d):
    """The snapshot minus its timestamp: every route, price, accepted amount, asset, chain, payTo and note."""
    return {k: v for k, v in d.items() if k not in ("as_of", "as_of_ct")}


def write(snap, out=None):
    out = out or OUT
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out + ".tmp", "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)
        f.write("\n")
    os.replace(out + ".tmp", out)


def refresh(snap, out=None):
    """Write snap only if something other than the timestamp changed (keeps as_of, the page and the commit from
    churning). Returns True if the file was written."""
    out = out or OUT
    try:
        with open(out, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    if old and _sans_time(old) == _sans_time(snap):
        return False
    write(snap, out)
    return True


if __name__ == "__main__":
    snap = snapshot()
    if "--refresh" in sys.argv:
        if refresh(snap):
            print(os.path.relpath(OUT, ROOT))
    elif "--check" in sys.argv:
        old = json.load(open(OUT))
        strip = lambda d: [(p["endpoint"], p["price_usd"], p.get("price_rule"), p.get("price_min_usd"), p.get("price_max_usd"),
                            [(o["network"], o["asset"], o["amount"], o["pay_to"]) for o in p["accepts"] if o["usd_pegged"]]) for p in d["paid"]]
        if strip(old) != strip(snap):
            raise SystemExit("prices_snapshot: prices/index.json no longer matches the live 402 quotes; rerun without --check")
        print("prices_snapshot: snapshot matches the live 402 quotes (USD-pegged assets)")
    else:
        write(snap)
        print(f"prices_snapshot: wrote {os.path.relpath(OUT, ROOT)} (as of {snap['as_of_ct']})")
