import datetime
import unittest

from _load import load

btst = load("trader-scanner", "btst")


class Btst(unittest.TestCase):
    def test_delivery_charges_match_upstox(self):
        # Upstox quoted 47.28 to buy and 45.78 to sell Rs 10,000, plus Rs 20 + GST depository
        self.assertAlmostEqual(btst.charges(10000, 10000), 47.28 + 45.78 + 23.6, delta=0.1)
        self.assertAlmostEqual(btst.charges(100000, 100000), 154.14 + 139.14 + 23.6, delta=0.5)

    def test_sale_is_the_next_open_or_a_later_close(self):
        t = [datetime.datetime(2026, 12, 11, 9, 15) + datetime.timedelta(minutes=5 * k) for k in range(8)]
        s = {"t": t, "o": [100 + k for k in range(8)], "c": [101 + k for k in range(8)]}
        self.assertEqual(btst.sale(s, 0), 100)
        self.assertEqual(btst.sale(s, 30), 106)
        self.assertIsNone(btst.sale(None, 0))

    def test_a_loss_includes_charges_and_slippage(self):
        r = btst.trade("A", 100.0, 100.0, 20000)
        self.assertLess(r["net"], -130)
        self.assertAlmostEqual(r["net"] - r["net_slip"], 40.0, delta=0.01)


if __name__ == "__main__":
    unittest.main()
