"""prices_snapshot.py --refresh (Nov 23, 2026): rewrite prices/index.json only when a quote changed; publish.sh runs it."""
import copy, json, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prices_snapshot as ps

ROOT = os.path.dirname(HERE)


class PricesRefresh(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "prices", "index.json"), encoding="utf-8") as f:
            self.snap = json.load(f)
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "prices", "index.json")
        ps.write(self.snap, self.out)

    def _read(self):
        with open(self.out, encoding="utf-8") as f:
            return json.load(f)

    def test_same_quotes_new_time_keeps_file(self):
        new = copy.deepcopy(self.snap)
        new["as_of"], new["as_of_ct"] = "2030-01-01T00:00:00Z", "Jan 1, 2030 12:00 AM CST"
        self.assertFalse(ps.refresh(new, self.out))
        self.assertEqual(self._read()["as_of"], self.snap["as_of"])

    def test_xrp_amount_change_rewrites(self):
        new = copy.deepcopy(self.snap)
        new["as_of"] = "2030-01-01T00:00:00Z"
        xrp = next(o for o in new["paid"][0]["accepts"] if o["asset"] == "XRP")
        xrp["amount"] = "9.99"
        self.assertTrue(ps.refresh(new, self.out))
        self.assertEqual(self._read()["as_of"], "2030-01-01T00:00:00Z")

    def test_missing_file_writes(self):
        os.remove(self.out)
        self.assertTrue(ps.refresh(self.snap, self.out))

    def test_publish_sh_refreshes_before_build_and_keeps_on_failure(self):
        with open(os.path.join(HERE, "publish.sh"), encoding="utf-8") as f:
            sh = f.read()
        i, j = sh.find("prices_snapshot.py --refresh)"), sh.find("BUILD_REQUIRE_LIVE=1 python3 scripts/build_pages.py --paths")
        self.assertTrue(0 < i < j, "the prices refresh must run before the page build")
        self.assertIn("WARNING prices_snapshot.py --refresh failed; keeping prices/index.json", sh)

    def test_not_rendering_drift(self):
        import render_drift
        self.assertIn("scripts/prices_snapshot.py", render_drift.EXCLUDE)


class UnlistedNetworks(unittest.TestCase):
    """Dec 11, 2026: the API added Incentiv (eip155:24101, two schemes) to the vendor report's 402 quote. The snapshot
    used to read its raw 20000 as 20000 USDC and refuse, which would have frozen /prices/ at Dec 10."""
    BASE = {"scheme": "exact", "network": "eip155:8453", "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
            "amount": "20000", "payTo": "0xabc", "extra": {"decimals": 6, "symbol": "USDC"}}

    def _q(self, *extra):
        return {"accepts": [dict(self.BASE)] + list(extra)}

    def test_unlisted_network_left_out_not_fatal(self):
        inc = dict(self.BASE, network="eip155:24101", scheme="incentiv-eoa-tx")
        inc2 = dict(inc, scheme="incentiv-userop")
        opts = ps._accepts(self._q(inc, inc2), "GET /v1/trust/vendors/{id}/report", "0.02")
        self.assertEqual([o["network"] for o in opts], ["eip155:8453"])
        self.assertEqual(opts[0]["amount"], "0.02")

    def test_listed_wrong_price_still_refuses(self):
        with self.assertRaises(SystemExit):
            ps._accepts(self._q(), "GET /v1/trust/vendors/{id}/report", "0.01")

    def test_same_option_two_schemes_is_one_row(self):
        opts = ps._accepts(self._q(dict(self.BASE, scheme="other")), "x", "0.02")
        self.assertEqual(len(opts), 1)

    def test_quote_decimals_used(self):
        o = ps._amount(dict(self.BASE, network="eip155:24101"))
        self.assertEqual(o["amount"], "0.02")
        xrpl_iou = {"network": "xrpl:0", "asset": "5553444300000000000000000000000000000000", "amount": "0.02",
                    "payTo": "r", "extra": {"symbol": "USDC", "decimals": 6}}
        self.assertEqual(ps._amount(xrpl_iou)["amount"], "0.02")


if __name__ == "__main__":
    unittest.main()


NOTE = ("High-value check: 0.5% of the stated payment amount (amount, USD), minimum $0.005, maximum $0.25; "
        "e.g. amount=10 costs $0.05. The basic check is free.")


def _opts(usd, base=True):
    o = []
    if base:
        o.append({"scheme": "exact", "network": "eip155:8453", "asset": "0x8335", "amount": str(int(round(usd * 1e6))),
                  "payTo": "0xabc", "extra": {"decimals": 6, "symbol": "USDC"}})
    o += [{"scheme": "exact", "network": "xrpl:0", "asset": "XRP", "amount": "6600", "payTo": "rX"},
          {"scheme": "exact", "network": "xrpl:0", "asset": "524C", "amount": f"{usd:g}", "payTo": "rX",
           "extra": {"symbol": "RLUSD"}},
          {"scheme": "exact", "network": "stellar:pubnet", "asset": "CCW6", "amount": str(int(round(usd * 1e7))),
           "payTo": "GX", "extra": {"decimals": 7, "symbol": "USDC"}}]
    return o


class AddedRoutes(unittest.TestCase):
    """Dec 28, 2026: high-value check (variable price) and wallet pattern check appended to prices/index.json."""
    HV = {"1": 0.005, "10": 0.05, "100": 0.25}

    def fake(self, hv=None, note=NOTE, fleet=0.0005, fleet_desc=None, status=402):
        hv = hv or self.HV

        def _get(url):
            path = url[len(ps.API):]
            if path.startswith("/v1/trust/check/high-value"):
                amount = path.split("amount=")[1]
                return status, {"accepts": _opts(hv[amount]), "note": note}
            if path.startswith("/v1/fleet/check"):
                n = 2 if "," in path else 1
                price = fleet * n if self.two_scales else fleet
                desc = fleet_desc if fleet_desc is not None else f"Lumi wallet pattern check: dated pattern-match label for {n} identifier(s), {fleet:g} USD per call, cache 1h."
                return status, {"accepts": _opts(price, base=False), "resource": {"description": desc},
                                "note": "Per-call x402 payment: XRPL or Stellar."}
            raise AssertionError(url)
        return _get

    two_scales = True

    def setUp(self):
        self.real = ps._get

    def tearDown(self):
        ps._get = self.real

    def test_high_value_rule_copied_from_note(self):
        ps._get = self.fake()
        e = ps.high_value_entry({})
        self.assertEqual((e["price_rule"], e["price_min_usd"], e["price_max_usd"], e["price_percent"]),
                         ("0.5% of the stated payment amount (amount, USD), minimum $0.005, maximum $0.25", "0.005", "0.25", "0.5"))
        self.assertTrue(e["price_varies"])
        self.assertEqual(e["price_usd"], "0.005")
        self.assertTrue(e["quote_url"].endswith("&amount=1"))

    def test_high_value_quote_off_rule_refuses(self):
        ps._get = self.fake(hv={"1": 0.005, "10": 0.06, "100": 0.25})   # amount=10 should be $0.05
        with self.assertRaises(SystemExit):
            ps.high_value_entry({})

    def test_high_value_cap_off_rule_refuses(self):
        ps._get = self.fake(hv={"1": 0.005, "10": 0.05, "100": 0.5})
        with self.assertRaises(SystemExit):
            ps.high_value_entry({})

    def test_high_value_unknown_note_refuses(self):
        ps._get = self.fake(note="High-value check: see docs.")
        with self.assertRaises(SystemExit):
            ps.high_value_entry({})

    def test_high_value_non_402_refuses(self):
        ps._get = self.fake(status=200)
        with self.assertRaises(SystemExit):
            ps.high_value_entry({})

    def test_fleet_price_from_quote(self):
        ps._get = self.fake()
        e = ps.fleet_entry({})
        self.assertEqual(e["price_usd"], "0.0005")
        self.assertEqual([o["network"] for o in e["accepts"]], ["xrpl:0", "xrpl:0", "stellar:pubnet"])
        self.assertIn("networks_note", e)

    def test_fleet_per_identifier_rule_recorded(self):
        ps._get = self.fake()
        e = ps.fleet_entry({})
        self.assertEqual(e["price_per"], "identifier")
        self.assertEqual(e["price_rule"], "$0.0005 per identifier checked; a request with n identifiers costs n x $0.0005.")
        self.assertIn("2 identifiers $0.001", e["price_rule_checked"])

    def test_fleet_two_identifiers_not_double_refuses(self):
        self.two_scales = False   # two identifiers quoted at the one-identifier price
        ps._get = self.fake()
        with self.assertRaises(SystemExit):
            ps.fleet_entry({})

    def test_fleet_description_disagrees_refuses(self):
        ps._get = self.fake(fleet_desc="dated pattern-match label, 0.001 USD per call")
        with self.assertRaises(SystemExit):
            ps.fleet_entry({})

    def test_existing_entries_unchanged_shape(self):
        with open(os.path.join(ROOT, "prices", "index.json"), encoding="utf-8") as f:
            snap = json.load(f)
        keys = ["route", "endpoint", "price_usd", "quote_url", "accepts", "xrp_note"]
        for p in snap["paid"][:4]:
            self.assertEqual(list(p), keys, p["route"])
        self.assertEqual([p["route"] for p in snap["paid"][:4]], ["verdict", "vendor_report", "receipts", "batch_check"])
