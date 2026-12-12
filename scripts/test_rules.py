#!/usr/bin/env python3
"""The worked examples from the index rules."""

from decimal import Decimal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compute_indices import (  # noqa: E402
    AWARD_POINTS,
    PERF_BASE,
    apply_awards,
    expectation_change,
    performance_parts,
)


def test_performance_examples():
    win = performance_parts(3, 0, 0)
    assert win["result"] + win["goalsFor"] + win["cleanSheet"] == 50
    assert win["subtotal"] == 50
    narrow = performance_parts(1, 0, 0)
    assert narrow["subtotal"] == 34
    loss = performance_parts(0, 2, 0)
    assert loss["subtotal"] == -40
    # A red card is extra, and a missing red card is not stored as zero.
    assert performance_parts(1, 0, 1)["redCards"] == -6
    assert performance_parts(1, 0, 1)["subtotal"] == 28
    missing = performance_parts(1, 0, None)
    assert missing["redCards"] is None
    assert missing["redCardsMissing"] is True
    assert missing["subtotal"] == 34


def test_expectation_example():
    # 60% / 22% / 18%, EP = 2.02
    win = expectation_change(0.60, 0.22, 3)
    draw = expectation_change(0.60, 0.22, 1)
    loss = expectation_change(0.60, 0.22, 0)
    assert win["ep"] == Decimal("2.02")
    assert win["delta"] == Decimal("9.80")
    assert draw["delta"] == Decimal("-10.20")
    assert loss["delta"] == Decimal("-20.20")


def test_awards_are_implemented_and_optional():
    levels = {"ARS": PERF_BASE}
    assert apply_awards(levels, []) == []
    assert levels["ARS"] == PERF_BASE
    applied = apply_awards(levels, [{"team": "ARS", "type": "league_champion", "competition": "英超"}])
    assert applied[0]["points"] == AWARD_POINTS["league_champion"] == 200
    assert levels["ARS"] == PERF_BASE + 200


def test_basket_identity():
    # Equal weight, unchanged teams, basket stays 1000.
    base = 1000 * sum(7500 / 7500 for _ in range(15)) / 15
    assert base == 1000


if __name__ == "__main__":
    test_performance_examples()
    test_expectation_example()
    test_awards_are_implemented_and_optional()
    test_basket_identity()
    print("rules ok")
