import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fair_queue import REGION_ORDER, round_robin


class FairQueueTests(unittest.TestCase):
    def test_every_region_gets_first_pass_before_second(self):
        items = [(region, i) for region in ("OR", "WA", "CA", "West", "US", "PR", "MX", "ES", "FR")
                 for i in range(30 if region in ("OR", "WA") else 2)]
        result = list(round_robin(items, lambda item: item[0], REGION_ORDER))
        self.assertEqual([item[0] for item in result[:9]], list(REGION_ORDER))
        self.assertEqual([item[0] for item in result[9:18]], list(REGION_ORDER))
        self.assertEqual(len(result), len(items))
        self.assertCountEqual(result, items)

    def test_empty_and_unknown_groups(self):
        self.assertEqual(list(round_robin([], lambda x: x, REGION_ORDER)), [])
        self.assertEqual(list(round_robin(["XX", "WA", "FR", "XX"], lambda x: x, REGION_ORDER)),
                         ["WA", "FR", "XX", "XX"])
