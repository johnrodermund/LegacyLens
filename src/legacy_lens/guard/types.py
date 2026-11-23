"""Types shared by the guardrail code: verdicts, discard reasons and a round's outcome."""

from dataclasses import dataclass
from enum import StrEnum


class Discard(StrEnum):
    """Why a test method was dropped. The strings appear in every report."""

    SOURCE_MODIFIED = "source_modified"
    NO_COMPILE = "no_compile"
    FAILING = "failing"
    FLAKY = "flaky"
    ASSERTS_NOTHING = "asserts_nothing"
    MISSES_TARGET = "misses_target"
    BANNED_API = "banned_api"


class RunVerdict(StrEnum):
    """What one method's runs add up to (G3)."""

    PASSED = "passed"
    FAILING = "failing"
    FLAKY = "flaky"


class SourceModified(Exception):
    """The OFBiz volume changed during a sandbox call (G1). Fails the whole run."""


class SandboxTimeout(Exception):
    """The sandbox ran out of time, so there is no verdict. A hanging test does not do this: its run is stopped."""


@dataclass(frozen=True)
class GuardOutcome:
    """Result of one round. A whole-file discard uses the key "*" in `discarded`.

    `compiler_output` holds the errors when the round ended because the source did not
    compile (or parse), so a repair can see them; otherwise it is empty."""

    kept_source: str | None
    kept: list[str]
    discarded: dict[str, Discard]
    compiler_output: str = ""
