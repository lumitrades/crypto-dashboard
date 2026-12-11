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
