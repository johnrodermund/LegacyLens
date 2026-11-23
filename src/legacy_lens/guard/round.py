"""One guardrail round: a generated test file in, the methods worth keeping out."""

from legacy_lens.guard.runs import classify_runs
from legacy_lens.guard.static import static_discards
from legacy_lens.guard.types import Discard, GuardOutcome, RunVerdict, SandboxTimeout, SourceModified
from legacy_lens.sandbox.client import Runner
from legacy_lens.sandbox.models import InspectRequest, PruneRequest, TestRequest

# Picked by search, not by hand. Each set swaps every pair of methods in classes of up to 7, and
# both together up to 12 (tests/test_seeds.py). Small seeds such as 1, 2, 3 hardly change the order.
FIRST_SEEDS = [717175380, 450931487, 262913891]
COMBINED_SEEDS = [833453931, 310389057, 260580624]
MAX_COMBINED_RETRIES = 2
ATTEMPTS = 2  # per sandbox call, when it runs out of time


def guard_round(source: str, test_class: str, target: str, runner: Runner) -> GuardOutcome:
    """Runs the guardrails over one test file.

    `kept_source` is always a source that passed a whole combined run as it stands, or None.
    Raises SourceModified if the OFBiz volume changed during any sandbox call, and SandboxTimeout
    if one kept running out of time: a slow machine must not turn into a verdict.
    """
    inspected = call_sandbox(runner.inspect, InspectRequest(source=source, test_class=test_class, target=target))
    if inspected.inspect_json is None:
        return GuardOutcome(None, [], {"*": Discard.NO_COMPILE}, inspected.compiler_output)
    names, discarded = static_discards(inspected.inspect_json)
    to_prune = list(discarded)

    # The first check sorts the methods. Whatever it drops changes what the rest run with, so the
    # survivors must then pass together: one combined run, plus retries as more methods drop out.
    for seeds in [FIRST_SEEDS] + [COMBINED_SEEDS] * (1 + MAX_COMBINED_RETRIES):
        remaining = [n for n in names if n not in discarded]
        if not remaining:
            return GuardOutcome(None, [], discarded)
        if to_prune:
            source = call_sandbox(runner.prune,
                                  PruneRequest(source=source, test_class=test_class, drop=to_prune)).source
        result = call_sandbox(runner.test,
                              TestRequest(source=source, test_class=test_class, target=target, seeds=seeds))
        if not result.compiled:
            return GuardOutcome(None, [], discarded | dict.fromkeys(remaining, Discard.NO_COMPILE),
                                result.compiler_output)

        verdicts = classify_runs(result.junit_reports, remaining)
        unstable = {n: Discard(v.value) for n, v in verdicts.items() if v is not RunVerdict.PASSED}
        if not unstable and seeds == COMBINED_SEEDS:
            return GuardOutcome(source, remaining, discarded)
        discarded = discarded | unstable
        to_prune = list(unstable)

    # Still unstable after the last retry: no version of this class was ever seen to pass whole.
    return GuardOutcome(None, [], dict.fromkeys(names, Discard.FLAKY) | discarded)


def call_sandbox(fn, req):
    """Makes one sandbox call and checks that OFBiz is untouched (G1). Every call goes through here."""
    for _ in range(ATTEMPTS):
        result = fn(req)
        if result.manifest_before != result.manifest_after:
            raise SourceModified(f"OFBiz changed during {fn.__name__}: "
                                 f"{result.manifest_before} -> {result.manifest_after}")
        if not getattr(result, "timed_out", False):  # a PruneResult has none: the runner answers 500
            return result
    raise SandboxTimeout(f"{fn.__name__} ran out of time {ATTEMPTS} times")
