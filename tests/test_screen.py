import random

import pytest

from lens_evals.screen import Candidate, TooFewCandidates, split


def _cands(small: int, medium: int, large: int, *, start: int = 0) -> list[Candidate]:
    out = []
    for i, (n, lines) in enumerate([(small, 100), (medium, 300), (large, 700)]):
        out += [Candidate(f"p.S{i}C{j + start}", lines, 50, True) for j in range(n)]
    return out


def test_split_is_six_four_when_ten_or_more_survive():
    cands = _cands(4, 4, 3)
    dev, holdout = split(cands, 20261102)
    assert len(dev) == 6
    assert len(holdout) == 4
    assert len({c.fqcn for c in cands} - set(dev) - set(holdout)) == 1
    assert not set(dev) & set(holdout)


def test_split_sizes():
    dev, holdout = split(_cands(3, 3, 3), 1)
    assert (len(dev), len(holdout)) == (6, 3)
    dev, holdout = split(_cands(3, 3, 2), 1)
    assert (len(dev), len(holdout)) == (5, 3)


def test_fewer_than_eight_raises():
    with pytest.raises(TooFewCandidates):
        split(_cands(3, 2, 2), 1)


def test_split_is_stratified():
    _, holdout = split(_cands(4, 4, 3), 20261102)
    strata = {fqcn.split(".")[1][:2] for fqcn in holdout}
    assert strata == {"S0", "S1", "S2"}


def test_split_is_deterministic():
    cands = _cands(4, 4, 3)
    assert split(cands, 7) == split(cands, 7)
    rng = random.Random(0)
    differs = False
    for _ in range(20):
        sample = rng.sample(_cands(5, 5, 5), 11)
        if split(sample, 1) != split(sample, 2):
            differs = True
            break
    assert differs


def test_ineligible_are_excluded():
    cands = _cands(3, 3, 3) + [
        Candidate("p.NoLoad", 100, 50, False),
        Candidate("p.FewMutants", 300, 19, True),
    ]
    dev, holdout = split(cands, 3)
    assert "p.NoLoad" not in dev + holdout
    assert "p.FewMutants" not in dev + holdout
