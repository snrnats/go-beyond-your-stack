from decimal import Decimal

import pytest
from pydantic import ValidationError

from go_beyond_your_stack.settings import Settings


def test_the_skill_check_defaults_are_the_specified_ones():
    settings = Settings()

    assert (settings.check_length_mc, settings.check_length_eb) == (2, 3)
    assert (settings.kind_weight_mc, settings.kind_weight_eb) == (Decimal("1.0"), Decimal("1.5"))
    assert settings.pass_mark == Decimal("0.7")
    assert settings.simulate_llm_outage is False


def test_a_check_length_of_no_questions_at_all_is_rejected():
    with pytest.raises(ValidationError, match="at least one question"):
        Settings(check_length_mc=0, check_length_eb=0)


@pytest.mark.parametrize(("mc", "eb"), [(0, 1), (1, 0)])
def test_a_check_may_have_questions_of_one_kind_only(mc, eb):
    settings = Settings(check_length_mc=mc, check_length_eb=eb)

    assert (settings.check_length_mc, settings.check_length_eb) == (mc, eb)


@pytest.mark.parametrize(
    "invalid",
    [
        {"kind_weight_mc": 0},
        {"kind_weight_eb": -1},
        {"pass_mark": "1.01"},
        {"pass_mark": "-0.1"},
        {"llm_attempts": 0},
        {"llm_timeout_seconds": 0},
        {"llm_effort": "extreme"},
    ],
)
def test_a_setting_that_would_break_scoring_or_grading_is_rejected(invalid):
    with pytest.raises(ValidationError):
        Settings(**invalid)


def test_weights_and_pass_mark_are_read_exactly(monkeypatch):
    monkeypatch.setenv("KIND_WEIGHT_EB", "1.1")
    monkeypatch.setenv("PASS_MARK", "0.7")

    settings = Settings()

    assert (settings.kind_weight_eb, settings.pass_mark) == (Decimal("1.1"), Decimal("0.7"))
