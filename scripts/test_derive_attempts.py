"""Tests for scripts/derive_attempts_all.py (the grey 'Test payment not accepted yet on XRPL' label input)."""
import io, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derive_attempts_all as d


def vendor(vid, paid=0, paid90=0, obs=None):
    return {"id": vid, "samples": {"paid_test_buys": paid, "paid_test_buys_90d": paid90}, "last_paid_observation": obs}


class DeriveAttempts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = os.path.join(self.tmp.name, "trust_attempts.json")
        self.log = os.path.join(self.tmp.name, "testbuys.log")
        with open(self.log, "w") as f:
            for vid, tx, ts in (("never-bought", "AA", "2026-11-01T10:00:00Z"), ("never-bought", "BB", "2026-11-08T10:00:00Z"),
                                ("bought-60d-ago", "CC", "2026-11-20T10:00:00Z"), ("bought-this-month", "DD", "2026-11-21T10:00:00Z")):
                f.write(json.dumps({"event": "buy_not_validated", "vendor": vid, "tx": tx, "ts": ts}) + "\n")
            f.write(json.dumps({"event": "buy_not_validated", "vendor": "no-tx"}) + "\n")
            f.write("not json\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, vendors, log=None):
        with mock.patch.object(d, "OUT", self.out), mock.patch.object(d, "LOG", self.log if log is None else log), \
                mock.patch.object(d, "vendors", lambda: vendors), redirect_stderr(io.StringIO()) as err, \
                mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(d.main(), 0)
        return err.getvalue()

    def test_label_only_for_sellers_never_bought(self):
        self.run_main([vendor("never-bought"), vendor("bought-60d-ago", paid90=1), vendor("bought-this-month", paid=1, paid90=1),
                       vendor("no-tx")])
        got = json.load(open(self.out))["vendors"]
        self.assertEqual(sorted(got), ["never-bought"])
        self.assertEqual(got["never-bought"]["count"], 2)
        self.assertEqual(got["never-bought"]["first_attempt"], "2026-11-01T10:00:00Z")

    def test_missing_log_keeps_file_and_says_why(self):
        with open(self.out, "w") as f:
            f.write('{"keep": true}')
        err = self.run_main([vendor("never-bought")], log="")
        self.assertIn("TRUST_TESTBUYS_LOG not set", err)
        self.assertEqual(open(self.out).read(), '{"keep": true}')
        err = self.run_main([vendor("never-bought")], log=os.path.join(self.tmp.name, "missing.log"))
        self.assertIn("test-buy log not found", err)
        err = self.run_main(None)
        self.assertIn("vendor list unavailable", err)
        self.assertEqual(open(self.out).read(), '{"keep": true}')

    def test_unchanged_result_does_not_rewrite(self):
        self.run_main([vendor("never-bought")])
        before = open(self.out).read()
        self.run_main([vendor("never-bought")])
        self.assertEqual(open(self.out).read(), before)


if __name__ == "__main__":
    unittest.main()
