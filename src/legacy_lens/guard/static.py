"""G4, G5, G6: discards decided from lens-guard's report, before any test runs."""

import json

from legacy_lens.guard.types import Discard

# Worst first. A method that breaks several rules is discarded for the first one here.
_PRECEDENCE = (Discard.BANNED_API, Discard.ASSERTS_NOTHING, Discard.MISSES_TARGET)


def static_discards(inspect_json: str) -> tuple[list[str], dict[str, Discard]]:
    """All test method names, in source order, and the reason for each one to drop.

    Methods are pruned by name, so overloads count as one method with their worst reason.
    """
    broken: dict[str, set[Discard]] = {}
    for m in json.loads(inspect_json)["methods"]:
        broken.setdefault(m["name"], set()).update(_broken_rules(m))
    discards = {name: next(r for r in _PRECEDENCE if r in rules) for name, rules in broken.items() if rules}
    return list(broken), discards


def _broken_rules(m: dict) -> set[Discard]:
    rules = set()
    if m["bannedApis"]:
        rules.add(Discard.BANNED_API)
    if not m["asserts"]:
        rules.add(Discard.ASSERTS_NOTHING)
    if not m["callsTarget"]:
        rules.add(Discard.MISSES_TARGET)
    return rules
