import pytest

from legacy_lens.llm.budget import Budget, BudgetExceeded, Cap, cost
from legacy_lens.llm.client import ModelRequest, ModelResponse

SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


def resp(model="", input_tokens=0, output_tokens=0, cache_write=0, cache_read=0):
    return ModelResponse(text="", input_tokens=input_tokens, output_tokens=output_tokens,
                         cache_write_tokens=cache_write, cache_read_tokens=cache_read,
                         model=model)


def req(model=SONNET, max_tokens=16000):
    return ModelRequest(model=model, system="s", messages=[], max_tokens=max_tokens)


def test_cost_uses_cache_prices():
    r = resp(SONNET, 1_000_000, 1_000_000, 1_000_000, 1_000_000)
    assert cost(SONNET, r) == pytest.approx(2 + 10 + 2.5 + 0.1)


def test_haiku_short_prompt_price():
    r = resp(HAIKU, input_tokens=100_000, output_tokens=1_000_000)
    assert cost(HAIKU, r) == pytest.approx(0.01 + 0.50)


def test_haiku_long_prompt_price():
    # 150K tokens of prompt, counted across uncached, written and read parts.
    r = resp(HAIKU, input_tokens=100_000, cache_write=30_000, cache_read=20_000,
             output_tokens=1_000_000)
    expected = (100_000 * 0.50 + 30_000 * 0.625 + 20_000 * 0.05) / 1e6 + 2.50
    assert cost(HAIKU, r) == pytest.approx(expected)


def test_priced_at_the_answering_model():
    r = resp(HAIKU, input_tokens=100_000, output_tokens=100_000)
    assert cost(SONNET, r) == pytest.approx(0.01 + 0.05)  # Sonnet would be 0.20 + 1.00


def test_unknown_model_has_no_price():
    with pytest.raises(ValueError, match="no price"):
        cost("claude-unknown", resp("claude-unknown", 1))


def test_check_refuses_the_call_that_would_cross_the_cap():
    b = Budget({SONNET: Cap(tokens=10**9, dollars=1.00)})
    b.add(SONNET, resp(SONNET, output_tokens=99_000))  # $0.99
    b.check(req(max_tokens=1_000))  # could reach $1.00: allowed
    with pytest.raises(BudgetExceeded, match="cap"):
        b.check(req(max_tokens=2_000))  # could reach $1.01


def test_check_counts_the_known_prompt():
    b = Budget({SONNET: Cap(tokens=10**9, dollars=1.00)})
    b.check(req(max_tokens=50_000), prompt_tokens=200_000)  # 0.50 + 0.40
    with pytest.raises(BudgetExceeded):
        b.check(req(max_tokens=50_000), prompt_tokens=300_000)  # 0.50 + 0.60


def test_check_counts_tokens_too():
    b = Budget({SONNET: Cap(tokens=20_000, dollars=100.0)})
    b.add(SONNET, resp(SONNET, input_tokens=3_000, output_tokens=1_000))
    b.check(req(max_tokens=16_000))
    with pytest.raises(BudgetExceeded, match="tokens"):
        b.check(req(max_tokens=16_001))


def test_model_without_a_cap_cannot_be_called():
    b = Budget({SONNET: Cap(tokens=1, dollars=1.0)})
    with pytest.raises(BudgetExceeded, match="no budget"):
        b.check(req(model=HAIKU))


def test_spent_reports_per_requested_model_and_who_answered():
    b = Budget({SONNET: Cap(tokens=10**9, dollars=10.0), HAIKU: Cap(tokens=10**9, dollars=1.0)})
    b.add(SONNET, resp(SONNET, input_tokens=1_000, output_tokens=100))
    b.add(SONNET, resp("claude-sonnet-5", input_tokens=1_000, output_tokens=100))
    spent = b.spent()
    assert spent[SONNET]["calls"] == 2
    assert spent[SONNET]["tokens"] == 2_200
    assert spent[SONNET]["dollars"] == pytest.approx(2 * (0.002 + 0.001))
    assert spent[SONNET]["answered_by"] == {SONNET: 1, "claude-sonnet-5": 1}
    assert spent[HAIKU] == {"tokens": 0, "dollars": 0.0, "calls": 0, "answered_by": {}}
