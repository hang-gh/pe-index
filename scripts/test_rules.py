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


def test_performance_counts_premier_league_only():
    from compute_indices import AWARD_POINTS, PERF_BASE, compute

    codes = [
        "ARS", "AVL", "BOU", "BRE", "BHA", "CHE", "COV", "CRY", "EVE", "FUL",
        "HUL", "IPS", "LEE", "LIV", "MCI", "MUN", "NEW", "NFO", "SUN", "TOT",
    ]
    assert set(AWARD_POINTS) == {"league_champion", "champions_league_qualification", "relegation"}
    assert "domestic_cup" not in AWARD_POINTS
    assert "champions_league" not in AWARD_POINTS
    assert "europa_or_conference" not in AWARD_POINTS

    def match(mid, slug, kickoff, gf, ga, priced=False):
        expectation = {"status": "missing"}
        if priced:
            expectation = {
                "status": "ok",
                "source": "polymarket",
                "pHome": 0.60,
                "pAway": 0.18,
                "pDraw": 0.22,
                "rawHome": 0.60,
                "rawAway": 0.18,
                "rawDraw": 0.22,
            }
        return {
            "id": mid,
            "kickoff": kickoff,
            "competitionSlug": slug,
            "competitionZh": "英超" if slug == "eng.1" else "欧冠",
            "competitionEn": slug,
            "kind": "league" if slug == "eng.1" else "uefa",
            "home": {"code": "ARS", "zh": "阿森纳", "en": "Arsenal", "goals": gf},
            "away": {"zh": "对手", "en": "Opp", "goals": ga},
            "homeReds": 0,
            "awayReds": 0,
            "homeGoalsReg": gf,
            "awayGoalsReg": ga,
            "regulationKnown": True,
            "expectation": expectation,
            "knockoutTie": slug != "eng.1",
            "tieId": mid,
            "homeWinner": True,
        }

    payload = {
        "season": "2026-27",
        "asOf": "2026-12-13",
        "timezone": "Asia/Shanghai",
        "teams": [{"id": code, "zh": code, "en": code} for code in codes],
        "matches": [
            match("cup", "uefa.champions", "2026-08-12T19:00:00Z", 3, 0, priced=True),
            match("league", "eng.1", "2026-08-15T14:00:00Z", 1, 0),
        ],
    }
    result = compute(payload, awards=[])
    arsenal = next(row for row in result["teams"] if row["id"] == "ARS")
    # 1-0 league win is +34. The 3-0 European win, including its +15 knockout, is ignored.
    assert arsenal["performance"] == PERF_BASE + 34
    assert arsenal["played"] == 1
    assert [m["competitionZh"] for m in arsenal["matches"]] == ["英超"]
    assert [p["matchId"] for p in arsenal["history"]] == [None, "league"]
    assert result["awards"]["applied"] == []
    # The priced European win still moves the hidden expectation index.
    assert arsenal["expectation"] == 1010.2
    assert result["baskets"]["performance"]["history"][0]["value"] == 1000.0
    assert len(result["baskets"]["performance"]["history"]) == 2
    assert len(result["baskets"]["expectation"]["history"]) == 3


def test_basket_identity():
    # Equal weight, unchanged teams, basket stays 1000. Divisor is the constituent count.
    from compute_indices import N_TEAMS
    base = 1000 * sum(PERF_BASE / PERF_BASE for _ in range(N_TEAMS)) / N_TEAMS
    assert N_TEAMS == 20
    assert base == 1000


def test_constituents_are_the_2026_27_premier_league():
    import collect_matches
    from compute_indices import N_TEAMS

    assert set(collect_matches.TEAMS) == {
        "ARS", "AVL", "BOU", "BRE", "BHA", "CHE", "COV", "CRY", "EVE", "FUL",
        "HUL", "IPS", "LEE", "LIV", "MCI", "MUN", "NEW", "NFO", "SUN", "TOT",
    }
    assert N_TEAMS == len(collect_matches.TEAMS) == 20
    slugs = {c["slug"] for c in collect_matches.COMPS}
    assert slugs == {
        "eng.1", "uefa.champions", "uefa.europa", "uefa.europa.conf",
        "eng.fa", "eng.league_cup", "uefa.super_cup",
    }
    assert all(c["teams"] == list(collect_matches.TEAMS) for c in collect_matches.COMPS)


def test_cutoff_skips_live_and_future_matches():
    from datetime import datetime, timezone
    import collect_matches

    previous = collect_matches.CUTOFF
    collect_matches.CUTOFF = datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
    try:
        kick = datetime(2026, 12, 12, 17, 30, tzinfo=timezone.utc)
        assert collect_matches.include_finished(kick, True)
        assert not collect_matches.include_finished(kick, False)
        assert not collect_matches.include_finished(datetime(2026, 12, 13, 3, 0, tzinfo=timezone.utc), True)
        assert not collect_matches.include_finished(None, True)
    finally:
        collect_matches.CUTOFF = previous


def test_later_premier_league_matches_do_not_fail_checksum():
    import copy
    import json
    import collect_matches

    payload = json.loads((Path(__file__).resolve().parents[1] / "data" / "matches.json").read_text())
    base = collect_matches.verify_premier_league(payload["matches"])
    assert base["ok"]
    before = base["actual"]["MCI"]["mp"]
    extra = {
        "id": "test-later-pl",
        "kickoff": "2026-12-12T17:30:00Z",
        "competitionSlug": "eng.1",
        "home": {"code": "MCI", "goals": 2, "pens": None},
        "away": {"code": "CHE", "goals": 1, "pens": None},
    }
    later = collect_matches.verify_premier_league(payload["matches"] + [extra])
    assert later["ok"]
    assert later["laterMatches"] == base["laterMatches"] + 1
    assert later["actual"]["MCI"]["mp"] == before
    broken = copy.deepcopy(payload["matches"])
    for match in broken:
        if match.get("competitionSlug") == "eng.1" and match["home"].get("code") == "ARS":
            match["home"]["goals"] = int(match["home"]["goals"]) + 5
            break
    assert collect_matches.verify_premier_league(broken)["ok"] is False


def test_publish_keeps_last_good_matches_and_prices():
    import collect_matches

    previous = [{
        "id": "1",
        "home": {"goals": 1, "pens": None},
        "away": {"goals": 0, "pens": None},
        "expectation": {"status": "ok", "source": "polymarket", "pHome": 0.5},
        "redsStatus": "recorded",
        "homeReds": 0,
        "awayReds": 1,
    }]
    fresh = [{
        "id": "1",
        "home": {"goals": 1, "pens": None},
        "away": {"goals": 0, "pens": None},
        "expectation": {"status": "missing"},
        "redsStatus": "missing",
    }, {
        "id": "2",
        "home": {"goals": 2, "pens": None},
        "away": {"goals": 2, "pens": None},
    }]
    assert collect_matches.lost_match_ids(previous, fresh) == []
    assert collect_matches.lost_match_ids(previous, [fresh[1]]) == ["1"]
    kept = collect_matches.reuse_audited_matches(fresh, previous)
    assert kept[0]["expectation"]["source"] == "polymarket"
    assert kept[0]["awayReds"] == 1
    assert kept[1]["id"] == "2"
    changed = [{
        "id": "1",
        "home": {"goals": 3, "pens": None},
        "away": {"goals": 0, "pens": None},
        "expectation": {"status": "missing"},
        "redsStatus": "missing",
    }]
    revised = collect_matches.reuse_audited_matches(changed, previous)
    assert revised[0]["home"]["goals"] == 3
    assert revised[0]["expectation"]["source"] == "polymarket"
    assert revised[0]["redsStatus"] == "recorded"


if __name__ == "__main__":
    test_performance_examples()
    test_expectation_example()
    test_awards_are_implemented_and_optional()
    test_performance_counts_premier_league_only()
    test_basket_identity()
    test_constituents_are_the_2026_27_premier_league()
    test_cutoff_skips_live_and_future_matches()
    test_later_premier_league_matches_do_not_fail_checksum()
    test_publish_keeps_last_good_matches_and_prices()
    print("rules ok")
