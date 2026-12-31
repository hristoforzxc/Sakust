"""Ensure published comparison counts include losses and exclude ties."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BENCHMARKS = str(Path(__file__).resolve().parents[1] / 'benchmarks')
with patch.object(sys, 'path', [BENCHMARKS, *sys.path]):
    from compare_results import Pair, common, counts


class CompareResults(unittest.TestCase):
    def setUp(self):
        # The archive verifier loads the TCP drivers on demand.
        search = patch.object(sys, 'path', [BENCHMARKS, *sys.path])
        search.start()
        self.addCleanup(search.stop)

    def test_strict_savings_on_both_axes(self):
        rows = [Pair('tie', 20, 20, 100, 100), Pair('slow', 30, 20, 50, 100),
                Pair('large', 19, 20, 101, 100), Pair('both', 10, 20, 95, 100)]
        self.assertEqual(counts(rows), (4, 2, 2, 1))
        self.assertEqual(counts(rows, 5), (4, 1, 1, 0))
        for margin in (-1, 100, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                counts(rows, margin)

    def test_same_inputs_for_each_pair_and_platform(self):
        for system, left, right, expected in [
                ('linux', 'Sakust', 'Rust release', (50, 42, 50, 42)),
                ('windows', 'Sakust', 'C++17', (40, 34, 27, 24)),
                ('linux', 'Sakust musl', 'Rattle', (33, 27, 33, 27))]:
            with self.subTest(system=system, left=left, right=right):
                rev, pairs = common('be492b3', system, left, right)
                self.assertEqual(rev, 'be492b3')
                self.assertEqual(counts(pairs), expected)
                self.assertEqual(len(set(p.case for p in pairs)), len(pairs))

    def test_missing_pair_is_not_a_zero_score(self):
        with self.assertRaisesRegex(ValueError, 'No common inputs'):
            common('be492b3', 'windows', 'Sakust', 'Rattle')
        with self.assertRaises(ValueError):
            common('be492b3', 'linux', 'Sakust', 'Sakust')
