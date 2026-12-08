"""The run seeds must really change the method order.

JUnit's MethodOrderer.Random is Collections.shuffle(methods, new Random(seed)). Java's Random
starts almost the same for neighbouring small seeds: 1 to 4095 all order two methods alike, so
seeds 1, 2, 3 would never swap them and never catch one leaning on the other.
"""

from itertools import combinations

import pytest

from legacy_lens.guard.round import COMBINED_SEEDS, FIRST_SEEDS
from legacy_lens.sandbox.models import MeasureRequest, TestRequest

SMALL_CLASSES = range(2, 8)  # within three runs, every pair of methods must swap


class JavaRandom:
    """java.util.Random, as its documentation specifies it."""

    MASK = (1 << 48) - 1

    def __init__(self, seed: int):
        self._seed = (seed ^ 0x5DEECE66D) & self.MASK

    def _next31(self) -> int:
        self._seed = (self._seed * 0x5DEECE66D + 0xB) & self.MASK
        return self._seed >> 17

    def next_int(self, bound: int) -> int:
        r = self._next31()
        if bound & (bound - 1) == 0:
            return (bound * r) >> 31
        while r - r % bound + bound - 1 >= 1 << 31:
            r = self._next31()
        return r % bound


def order(n: int, seed: int) -> list[int]:
    """java.util.Collections.shuffle of 0..n-1."""
    rnd, items = JavaRandom(seed), list(range(n))
    for i in range(n, 1, -1):
        j = rnd.next_int(i)
        items[i - 1], items[j] = items[j], items[i - 1]
    return items


def unswapped(n: int, seeds: list[int]) -> list[tuple[int, int]]:
    """Pairs of methods that run in the same relative order under every seed."""
    orders = [order(n, s) for s in seeds]
    return [(a, b) for a, b in combinations(range(n), 2)
            if len({o.index(a) < o.index(b) for o in orders}) == 1]


def test_order_matches_java():
    # Printed by java.util.Collections.shuffle on JDK 17.
    def text(n, seed):
        return "".join("abcdef"[i] for i in order(n, seed))

    assert [text(3, s) for s in range(1, 7)] == ["bca", "cab", "abc", "abc", "bac", "cab"]
    assert [text(6, s) for s in range(1, 7)] == ["ecabfd", "fabdce", "fdbeac", "aebdfc", "bdeacf", "deacfb"]


def test_small_neighbouring_seeds_are_the_trap():
    assert unswapped(2, [1, 2, 3, 4, 5, 6]) == [(0, 1)]


@pytest.mark.parametrize("seeds", [FIRST_SEEDS, COMBINED_SEEDS], ids=["first", "combined"])
def test_every_pair_of_methods_swaps(seeds):
    assert {n: unswapped(n, seeds) for n in SMALL_CLASSES} == {n: [] for n in SMALL_CLASSES}


def test_larger_classes_are_covered_by_both_sets_together():
    assert {n: unswapped(n, FIRST_SEEDS + COMBINED_SEEDS) for n in range(2, 13)} == {n: [] for n in range(2, 13)}


def test_every_run_has_its_own_order():
    for n in range(4, 13):
        orders = [tuple(order(n, s)) for s in FIRST_SEEDS + COMBINED_SEEDS]
        assert len(set(orders)) == len(orders)


def test_request_defaults_shuffle_too():
    for model in (TestRequest, MeasureRequest):
        assert unswapped(2, model.model_fields["seeds"].default) == []
