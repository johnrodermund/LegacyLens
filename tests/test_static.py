"""Static discards: what lens-guard's report alone rules out (G4, G5, G6)."""

import itertools

from fakes import inspect_json, method
from legacy_lens.guard.static import static_discards
from legacy_lens.guard.types import Discard


def test_clean_methods_are_not_discarded():
    assert static_discards(inspect_json(method("a"), method("b"))) == (["a", "b"], {})


def test_each_rule_has_its_reason():
    names, discards = static_discards(inspect_json(
        method("banned", banned=["System.exit"]),
        method("hollow", asserts=False),
        method("astray", calls_target=False),
        method("good"),
    ))
    assert names == ["banned", "hollow", "astray", "good"]
    assert discards == {"banned": Discard.BANNED_API, "hollow": Discard.ASSERTS_NOTHING,
                        "astray": Discard.MISSES_TARGET}


def test_static_precedence():
    _, discards = static_discards(inspect_json(
        method("all_three", banned=["URL"], asserts=False, calls_target=False),
        method("banned_and_hollow", banned=["URL"], asserts=False),
        method("banned_and_astray", banned=["URL"], calls_target=False),
        method("hollow_and_astray", asserts=False, calls_target=False),
    ))
    assert discards == {"all_three": Discard.BANNED_API, "banned_and_hollow": Discard.BANNED_API,
                        "banned_and_astray": Discard.BANNED_API, "hollow_and_astray": Discard.ASSERTS_NOTHING}


def test_same_named_methods_share_the_worst_reason():
    # Overloads are pruned by name, so one bad overload discards them all.
    variants = [method("foo"), method("foo", calls_target=False), method("foo", asserts=False)]
    for order in itertools.permutations(variants):
        assert static_discards(inspect_json(*order)) == (["foo"], {"foo": Discard.ASSERTS_NOTHING})


def test_no_methods():
    assert static_discards(inspect_json()) == ([], {})
