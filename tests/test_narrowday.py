import unittest

from _load import load

narrowday = load("trader-scanner", "narrowday")


def day(high, low):
    return {"h": [high], "l": [low]}


class NarrowDay(unittest.TestCase):
    def test_nr7_needs_the_smallest_range_of_seven(self):
        wide = [day(110, 100)] * 6
        self.assertTrue(narrowday.nr7(wide + [day(105, 100)]))
        self.assertFalse(narrowday.nr7(wide + [day(110, 100)]))
        self.assertFalse(narrowday.nr7(wide[:5] + [day(105, 100)]))

    def test_inside_day(self):
        self.assertTrue(narrowday.inside([day(110, 100), day(108, 101)]))
        self.assertFalse(narrowday.inside([day(110, 100), day(111, 101)]))


if __name__ == "__main__":
    unittest.main()
