"""Screens the candidate target classes and draws the dev/holdout split.

The split is drawn once, with a fixed seed, and committed before any prompt exists.
"""

import random
from dataclasses import dataclass

MIN_MUTANTS = 20
MAX_TARGETS = 10


class TooFewCandidates(Exception):
    """Fewer than 8 classes survived screening: a NO-GO for the author to decide on."""


@dataclass(frozen=True)
class Candidate:
    fqcn: str
    lines: int
    mutants: int
    loads: bool

    @property
    def eligible(self) -> bool:
        return self.loads and self.mutants >= MIN_MUTANTS


def stratum(lines: int) -> str:
    if lines < 250:
        return "small"
    if lines <= 500:
        return "medium"
    return "large"


def _by_stratum(cands: list[Candidate]) -> dict[str, list[Candidate]]:
    groups: dict[str, list[Candidate]] = {"large": [], "medium": [], "small": []}
    for c in sorted(cands, key=lambda c: c.fqcn):
        groups[stratum(c.lines)].append(c)
    return groups


def split(candidates: list[Candidate], seed: int) -> tuple[list[str], list[str]]:
    """Returns (dev, holdout) FQCNs, each sorted."""
    rng = random.Random(seed)
    pool = sorted((c for c in candidates if c.eligible), key=lambda c: c.fqcn)
    if len(pool) < 8:
        raise TooFewCandidates(f"{len(pool)} eligible, need at least 8")

    # Cap at 10, dropping from whichever stratum is largest at the time.
    while len(pool) > MAX_TARGETS:
        groups = _by_stratum(pool)
        biggest = max(groups.values(), key=len)
        pool.remove(rng.choice(biggest))

    holdout_size = 4 if len(pool) == MAX_TARGETS else 3
    groups = _by_stratum(pool)
    holdout: list[Candidate] = []
    while len(holdout) < holdout_size:
        for name in ("large", "medium", "small"):
            if groups[name] and len(holdout) < holdout_size:
                pick = rng.choice(groups[name])
                groups[name].remove(pick)
                holdout.append(pick)

    held = {c.fqcn for c in holdout}
    dev = sorted(c.fqcn for c in pool if c.fqcn not in held)
    return dev, sorted(held)


# --- Screening run -----------------------------------------------------------------
# One-off, run on the host before the runner exists: `uv run python -m lens_evals.screen`.
# It uses the same sandbox image and settings the runner will.

CANDIDATES = [
    "org.apache.ofbiz.accounting.ledger.GeneralLedgerServices",
    "org.apache.ofbiz.accounting.period.PeriodServices",
    "org.apache.ofbiz.accounting.GlEvents",
    "org.apache.ofbiz.accounting.agreement.AgreementServices",
    "org.apache.ofbiz.accounting.payment.BillingAccountWorker",
    "org.apache.ofbiz.accounting.finaccount.FinAccountProductServices",
    "org.apache.ofbiz.accounting.util.UtilAccounting",
    "org.apache.ofbiz.accounting.payment.PaymentWorker",
    "org.apache.ofbiz.accounting.finaccount.FinAccountServices",
    "org.apache.ofbiz.accounting.tax.TaxAuthorityServices",
    "org.apache.ofbiz.accounting.invoice.InvoiceWorker",
]
SEED = 20261102
OFBIZ_COMMIT = "ed7d8095d378beb8f81285f69e8890bb8bc1fd74"
SMOKE = """package {pkg};

import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.mockito.Mockito.mock;

import org.apache.ofbiz.entity.Delegator;
import org.junit.jupiter.api.Test;

class ScreenSmokeTest {{
    @Test
    void loads() throws Exception {{
        assertNotNull(Class.forName("{fqcn}"));
        assertNotNull(mock(Delegator.class));
    }}
}}
"""
SANDBOX_FLAGS = [
    "--network", "none", "--read-only", "--tmpfs", "/work:exec,uid=10001", "--tmpfs", "/out:uid=10001",
    "--memory", "1536m", "--cpus", "2", "--pids-limit", "256", "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges", "--user", "10001:10001",
    "-v", "legacylens-ofbiz:/ofbiz:ro",
]


def _source_lines(fqcn: str) -> int:
    import subprocess

    path = "/ofbiz/src/applications/accounting/src/main/java/" + fqcn.replace(".", "/") + ".java"
    out = subprocess.run(["docker", "run", "--rm", "-v", "legacylens-ofbiz:/ofbiz:ro", "alpine:3.20.3",
                          "wc", "-l", path], capture_output=True, text=True, check=True)
    return int(out.stdout.split()[0])


def screen_one(fqcn: str) -> Candidate:
    import subprocess
    import tempfile
    from pathlib import Path

    pkg = fqcn.rsplit(".", 1)[0]
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "ScreenSmokeTest.java").write_text(SMOKE.format(pkg=pkg, fqcn=fqcn))
        script = ("/run.sh && grep -c '<mutation ' /out/pit/mutations.xml || echo 0; "
                  "grep -cE '<(failure|error)' /out/junit-1/TEST-junit-jupiter.xml || true")
        out = subprocess.run(
            ["docker", "run", "--rm", *SANDBOX_FLAGS,
             "-v", f"{tmp}:/in/{pkg.replace('.', '/')}:ro",
             "-e", "MODE=measure", "-e", f"TARGET={fqcn}", "-e", f"TEST_CLASS={pkg}.ScreenSmokeTest",
             "-e", "SEEDS=1", "--entrypoint", "sh", "legacylens-sandbox:local", "-c", script],
            capture_output=True, text=True, timeout=600)
    lines = [ln for ln in out.stdout.split() if ln.isdigit()]
    mutants, failures = (int(lines[0]), int(lines[1])) if len(lines) >= 2 else (0, 1)
    return Candidate(fqcn, _source_lines(fqcn), mutants, out.returncode == 0 and failures == 0)


def main() -> None:
    import json
    from pathlib import Path

    import yaml

    cands = []
    for fqcn in CANDIDATES:
        c = screen_one(fqcn)
        print(f"{fqcn}: lines={c.lines} mutants={c.mutants} loads={c.loads}", flush=True)
        cands.append(c)
    Path("evals/candidates.json").write_text(
        json.dumps([c.__dict__ for c in cands], indent=2) + "\n")
    dev, holdout = split(cands, SEED)
    dropped = {}
    for c in cands:
        if not c.loads:
            dropped[c.fqcn] = "does_not_load"
        elif c.mutants < MIN_MUTANTS:
            dropped[c.fqcn] = "fewer_than_20_mutants"
        elif c.fqcn not in dev + holdout:
            dropped[c.fqcn] = "over_cap"
    Path("evals/targets.yaml").write_text(yaml.safe_dump(
        {"ofbiz_commit": OFBIZ_COMMIT, "seed": SEED, "dev": dev, "holdout": holdout, "dropped": dropped},
        sort_keys=False))


if __name__ == "__main__":
    main()
