import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import bot


class PaperTests(unittest.TestCase):
    def update(self, text, identity=123, kind="private"):
        return {"message": {"text": text, "date": int(time.time()),
                            "chat": {"type": kind, "id": identity},
                            "from": {"id": identity}}}

    def test_owner_and_pause(self):
        s = bot.initial()
        code = "q1E5j1K4uTh3j4ma4Qc8"
        self.assertIsNone(bot.command(s, self.update("/pair " + code, kind="group"), code))
        self.assertIsNone(bot.command(s, self.update("/pair wrong"), code))
        self.assertEqual(bot.command(s, self.update("/pair " + code), code)[0], 123)
        self.assertIsNone(bot.command(s, self.update("/on", 999), code))
        bot.command(s, self.update("/on"), code)
        self.assertTrue(s["enabled"])
        bot.command(s, self.update("/off"), code)
        self.assertFalse(s["enabled"])

    def test_both_touched_hits_stop_and_slippage(self):
        for side in [-1, 1]:
            with self.subTest(side=side):
                s = bot.initial()
                s["enabled"] = True
                self.assertIn("ДЕМО", bot.entry(s, "BTCUSDT", side, (0,100,101,99,100)))
                msg = bot.exit_position(s, "BTCUSDT", [(bot.INTERVAL,100,110,90,100)])
                self.assertIn("SL", msg)
                self.assertLess(s["cash"], 100)
                self.assertFalse(s["positions"])

    def test_gap_fails_closed(self):
        s = bot.initial()
        s["enabled"] = True
        bot.entry(s, "BTCUSDT", 1, (0,100,100,100,100))
        self.assertIn("пропуск", bot.exit_position(s, "BTCUSDT", [(2*bot.INTERVAL,100,110,90,100)]))
        self.assertIn("BTCUSDT", s["positions"])

    def test_risk_limits(self):
        s = bot.initial()
        s["enabled"] = True
        bot.rotate_day(s)
        for sym in ["A", "B"]:
            self.assertIsNotNone(bot.entry(s, sym, 1, (0,100,100,100,100)))
        self.assertIsNone(bot.entry(s, "C", 1, (0,100,100,100,100)))
        s["positions"].clear()
        s["cash"] = 98.
        self.assertIsNone(bot.entry(s, "A", 1, (0,100,100,100,100)))

    def test_strategy(self):
        prev = [(i,100,101,99,100) for i in range(21)]
        self.assertEqual(bot.signal(prev+[(21,100,104,100,104)]), 1)
        self.assertEqual(bot.signal(prev+[(21,100,100,96,96)]), -1)
        self.assertEqual(bot.signal(prev+[(21,100,101,99,100)]), 0)

    def test_scan_from_signal_to_notification_and_reboot(self):
        with tempfile.TemporaryDirectory() as p, ThreadPoolExecutor(max_workers=1) as pool:
            path = os.path.join(p, "test.sqlite3")
            store = bot.Store(path)
            store.s.update(owner=123, enabled=True)
            stamp = (100-1)*bot.INTERVAL
            candles = [(stamp - i*bot.INTERVAL,100,101,99,100) for i in range(21,0,-1)]
            candles.append((stamp,100,104,99,104))
            with patch.object(bot, "universe", return_value=["BTCUSDT"]), \
                 patch.object(bot, "candles", return_value=candles), \
                 patch.object(bot.time, "time", return_value=(stamp+bot.INTERVAL+20_000)/1000), \
                 patch.object(bot, "telegram") as tg:
                bot.scan(store, "dummy", pool)
                tg.assert_called_once()
                self.assertIn("LONG", tg.call_args.kwargs["text"])
            store.db.close()
            reopened = bot.Store(path)
            self.assertFalse(reopened.s["enabled"])
            self.assertIn("BTCUSDT", reopened.s["positions"])
            self.assertEqual(reopened.s["owner"], 123)
            reopened.db.close()


if __name__ == "__main__":
    unittest.main()
