import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from scanner import prices, scan


class PricesTest(unittest.TestCase):
    def setUp(self):
        self.day = pd.Timestamp("2025-11-28")  # NYSE early close
        self.raw = pd.DataFrame(
            dict(Open=[100.], High=[102.], Low=[99.], Close=[float("nan")], Volume=[1000]),
            index=pd.DatetimeIndex([self.day], tz="America/New_York"))
        self.meta = dict(symbol="T", regularMarketPrice=101.,
                         regularMarketTime=pd.Timestamp("2025-11-28 13:00:02-05:00"))

    @patch.object(prices.yf, "Ticker")
    def test_recover_only_missing_close(self, factory):
        factory.return_value.history.return_value = self.raw
        factory.return_value.history_metadata = self.meta
        self.assertEqual(prices.history("T", self.day).Close.iloc[-1], 101.)
        self.raw["Close"] = 100.
        self.assertEqual(prices.history("T", self.day).Close.iloc[-1], 100.)

    @patch.object(prices.yf, "Ticker")
    def test_reject_unconfirmed_quote(self, factory):
        factory.return_value.history.return_value = self.raw
        for changes in [dict(symbol="X"), dict(regularMarketTime=None),
                        dict(regularMarketPrice=105.), dict(regularMarketPrice=None),
                        dict(regularMarketTime=pd.Timestamp("2025-11-28 12:59-05:00")),
                        dict(regularMarketTime=pd.Timestamp("2025-11-28 16:00-05:00"))]:
            with self.subTest(changes=changes):
                factory.return_value.history_metadata = {**self.meta, **changes}
                with self.assertRaises(ValueError):
                    prices.history("T", self.day)

    @patch.object(prices, "sleep")
    @patch.object(prices, "history")
    def test_limit(self, fetch, sleep):
        fetch.side_effect = [prices.yf.exceptions.YFRateLimitError(), self.raw]
        self.assertIs(prices.load("T", self.day), self.raw)
        sleep.assert_called_once_with(30)


class RunTest(unittest.TestCase):
    def test_retry_failed_session_and_skip_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "runlog.csv"
            old = ("run_date,session,universe,buys,rejects,failed,lookback\n"
                   "2026-12-18,2026-12-17,550,0,0,550,0\n")
            log.write_text(old)
            with (patch.object(scan.cfg, "RUNLOG_CSV", str(log)),
                  patch.object(scan.engine, "last_complete_session", return_value=pd.Timestamp("2026-12-17")),
                  patch.object(scan.uni_mod, "build", return_value=pd.DataFrame({"Ticker":["T"],"Name":["Test"]})),
                  patch.object(scan.prices, "load") as fetch,
                  patch.object(scan.engine, "compute_signals", return_value=pd.DataFrame()),
                  patch.object(scan.notify, "send") as send, patch.object(scan, "sleep"),
                  patch("sys.argv", ["scan"])):
                fetch.side_effect = ValueError("missing")
                self.assertEqual(scan.main(), 3)
                self.assertEqual(log.read_text(), old)
                send.assert_not_called()
                fetch.side_effect = None
                with patch("sys.argv", ["scan", "--only", "T", "--no-email"]):
                    self.assertEqual(scan.main(), 0)
                    self.assertEqual(log.read_text(), old)
                self.assertEqual(scan.main(), 0)
                self.assertEqual(scan.main(), 0)
                send.assert_called_once()
                self.assertEqual(len(pd.read_csv(log)), 2)
