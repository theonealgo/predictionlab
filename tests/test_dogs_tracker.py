"""Dogs tracker: unit stake math + idempotent insert key."""
import unittest

from dogs_tracker import money


class DogsMoneyTests(unittest.TestCase):
    def test_plus_odds_profit(self):
        self.assertEqual(money.settle_profit("win", 150, 10000), 15000)
        self.assertEqual(money.settle_profit("loss", 150, 10000), -10000)
        self.assertEqual(money.settle_profit("push", 150, 10000), 0)
        self.assertIsNone(money.settle_profit("win", None, 10000))

    def test_minus_odds_profit(self):
        self.assertEqual(money.settle_profit("win", -110, 10000), 9091)

    def test_parse_american(self):
        self.assertEqual(money.parse_american("+124"), 124)
        self.assertEqual(money.parse_american("-110"), -110)
        self.assertIsNone(money.parse_american(None))


if __name__ == "__main__":
    unittest.main()
