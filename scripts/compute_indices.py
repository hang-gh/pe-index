#!/usr/bin/env python3
"""Recompute performance and expectation indices from data/matches.json.

The scoring rules live here. Match facts (scores, red cards, prices) live in
the JSON. Season-end awards are implemented and stay at zero until a finished
competition is passed in via the awards list.
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATCHES = ROOT / "data" / "matches.json"
OUT_JSON = ROOT / "data" / "indices.json"
OUT_JS = ROOT / "data" / "indices.js"

PERF_BASE = 7500
EXP_BASE = Decimal("1000")
# Equal-weight divisor. pe index starts with the 20 Premier League clubs.
# A later constituent change must use Divisor_new = Divisor_old × MV_after / MV_before
# so the change itself does not move the basket.
N_TEAMS = 20

AWARD_POINTS = {
    "domestic_cup": 80,
    "europa_or_conference": 150,
    "league_champion": 200,
    "champions_league": 250,
    "champions_league_qualification": 60,
    "relegation": -80,
}


def D(value) -> Decimal:
    return Decimal(str(value))


def q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def performance_parts(gf: int, ga: int, reds: int | None) -> dict:
    """Points from the counting score (90 minutes, stoppage and extra time; not penalties)."""
    if gf > ga:
        result = 20
    elif gf == ga:
        result = 0
    else:
        result = -20
    parts = {
        "result": result,
        "goalsFor": 8 * gf,
        "goalsAgainst": -8 * ga,
        "cleanSheet": 6 if ga == 0 else 0,
        "failedToScore": -4 if gf == 0 else 0,
        "redCards": None if reds is None else -6 * reds,
        "redCardsMissing": reds is None,
    }
    known = result + parts["goalsFor"] + parts["goalsAgainst"] + parts["cleanSheet"] + parts["failedToScore"]
    if reds is not None:
        known += parts["redCards"]
    parts["subtotal"] = known
    return parts


def expectation_change(p_win, p_draw, actual_points: int) -> dict:
    pw, pd = D(p_win), D(p_draw)
    ep = q2(3 * pw + pd)
    delta = q2(10 * (Decimal(actual_points) - (3 * pw + pd)))
    return {"ep": ep, "delta": delta}


def apply_awards(perf: dict[str, int], awards: list[dict]) -> list[dict]:
    """Apply season-end awards. `awards` is empty until a competition has actually finished."""
    applied = []
    for award in awards:
        points = AWARD_POINTS[award["type"]]
        perf[award["team"]] += points
        applied.append({**award, "points": points})
    return applied


def _key(side: dict) -> str:
    return side.get("code") or side.get("espnId") or side["en"]


def deciding_winners(matches: list[dict]) -> dict[str, str | None]:
    """Map deciding match id -> winner key. One award per tie, on the last leg."""
    ties: dict[str, list] = {}
    for match in matches:
        if match.get("knockoutTie") and match.get("tieId"):
            ties.setdefault(match["tieId"], []).append(match)
    winners = {}
    for legs in ties.values():
        legs = sorted(legs, key=lambda m: (m["kickoff"], m["id"]))
        last = legs[-1]
        if last.get("decidedByPenalties"):
            if last.get("homeWinner"):
                winners[last["id"]] = _key(last["home"])
            elif last.get("awayWinner"):
                winners[last["id"]] = _key(last["away"])
            else:
                winners[last["id"]] = None
            continue
        totals: dict[str, int] = {}
        for leg in legs:
            for side in ("home", "away"):
                totals[_key(leg[side])] = totals.get(_key(leg[side]), 0) + int(leg[side]["goals"])
        best = max(totals.values()) if totals else 0
        leaders = [k for k, v in totals.items() if v == best]
        winners[last["id"]] = leaders[0] if len(leaders) == 1 else None
    return winners


def actual_points(gf: int, ga: int) -> int:
    if gf > ga:
        return 3
    if gf == ga:
        return 1
    return 0


def compute(payload: dict, awards: list[dict] | None = None) -> dict:
    awards = awards or []
    if len(payload["teams"]) != N_TEAMS:
        raise SystemExit(f"constituents {len(payload['teams'])} != divisor {N_TEAMS}")
    matches = sorted(payload["matches"], key=lambda m: (m["kickoff"], m["id"]))
    winners = deciding_winners(matches)
    teams = {}
    for team in payload["teams"]:
        teams[team["id"]] = {
            "id": team["id"],
            "nameZh": team["zh"],
            "nameEn": team["en"],
            "performance": PERF_BASE,
            "expectation": EXP_BASE,
            "history": [{
                "kickoff": "2026-08-01T00:00:00Z",
                "label": "赛季起点",
                "matchId": None,
                "performance": PERF_BASE,
                "expectation": float(EXP_BASE),
            }],
            "matches": [],
            "played": 0,
            "expMissing": 0,
            "expFallback": 0,
            "redsMissing": 0,
        }

    basket_perf = [{
        "kickoff": "2026-08-01T00:00:00Z",
        "label": "赛季起点",
        "value": 1000.0,
    }]
    basket_exp = [{
        "kickoff": "2026-08-01T00:00:00Z",
        "label": "赛季起点",
        "value": 1000.0,
    }]

    quality = []
    for match in matches:
        for side_name, opp_name in (("home", "away"), ("away", "home")):
            side = match[side_name]
            code = side.get("code")
            if not code:
                continue
            opp = match[opp_name]
            gf = int(side["goals"])
            ga = int(opp["goals"])
            reds = side.get("reds") if side_name == "home" else None
            # reds are stored as homeReds / awayReds, and also copied onto the side
            # only in some records. Read the explicit fields.
            reds = match["homeReds"] if side_name == "home" else match["awayReds"]
            parts = performance_parts(gf, ga, reds)
            knockout = 0
            knockout_note = None
            if match.get("knockoutTie") and match["id"] in winners:
                winner = winners.get(match["id"])
                if winner is None:
                    knockout = 0
                    knockout_note = "淘汰赛回合尚未分出晋级方，本场不记晋级分。"
                elif winner == code:
                    knockout = 15
                    knockout_note = "淘汰赛回合晋级 +15（每回合只记一次）。"
                else:
                    knockout = -8
                    knockout_note = "淘汰赛回合出局 -8（每回合只记一次）。"
            parts["knockout"] = knockout
            parts["knockoutNote"] = knockout_note
            parts["total"] = parts["subtotal"] + knockout
            team = teams[code]
            team["performance"] += parts["total"]
            if reds is None:
                team["redsMissing"] += 1

            exp_view = {"status": "missing", "delta": None}
            expectation = match.get("expectation") or {}
            if expectation.get("status") == "ok" and match.get("regulationKnown"):
                if side_name == "home":
                    p_win, p_loss = expectation["pHome"], expectation["pAway"]
                    gf_reg, ga_reg = match["homeGoalsReg"], match["awayGoalsReg"]
                else:
                    p_win, p_loss = expectation["pAway"], expectation["pHome"]
                    gf_reg, ga_reg = match["awayGoalsReg"], match["homeGoalsReg"]
                points = actual_points(int(gf_reg), int(ga_reg))
                change = expectation_change(p_win, p_loss, points)
                team["expectation"] = q2(team["expectation"] + change["delta"])
                exp_view = {
                    "status": "ok",
                    "source": expectation.get("source"),
                    "sourceLabel": expectation.get("sourceLabel"),
                    "provider": expectation.get("provider"),
                    "pricedAt": expectation.get("pricedAt"),
                    "eventUrl": expectation.get("eventUrl"),
                    "slug": expectation.get("slug"),
                    "pWin": float(q2(D(p_win) * 100)) / 100,
                    "pDraw": float(q2(D(expectation["pDraw"]) * 100)) / 100,
                    "pLoss": float(q2(D(p_loss) * 100)) / 100,
                    "rawWin": expectation["rawHome"] if side_name == "home" else expectation["rawAway"],
                    "rawDraw": expectation.get("rawDraw"),
                    "rawLoss": expectation["rawAway"] if side_name == "home" else expectation["rawHome"],
                    "ep": float(change["ep"]),
                    "actualPoints": points,
                    "delta": float(change["delta"]),
                    "scope": expectation.get("scope"),
                    "scopeNote": expectation.get("scopeNote"),
                    "venueNote": expectation.get("venueNote"),
                    "american": expectation.get("american"),
                }
                # Keep full-precision probabilities for the audit display.
                exp_view["pWin"] = float(D(p_win))
                exp_view["pDraw"] = float(D(expectation["pDraw"]))
                exp_view["pLoss"] = float(D(p_loss))
                if expectation.get("source") == "kalshi":
                    team["expFallback"] += 1
            else:
                team["expMissing"] += 1
                exp_view = {
                    "status": "missing",
                    "delta": None,
                    "reason": expectation.get("reason") or "这场没有可用的赛前概率，预期指数不变。",
                    "source": expectation.get("source"),
                }
            team["played"] += 1
            result = "win" if gf > ga else "draw" if gf == ga else "loss"
            team["matches"].append({
                "matchId": match["id"],
                "kickoff": match["kickoff"],
                "competitionZh": match["competitionZh"],
                "competitionEn": match["competitionEn"],
                "kind": match["kind"],
                "opponentZh": opp["zh"],
                "opponentEn": opp["en"],
                "opponentCode": opp.get("code"),
                "home": side_name == "home",
                "goalsFor": gf,
                "goalsAgainst": ga,
                "goalsForReg": match["homeGoalsReg"] if side_name == "home" else match["awayGoalsReg"],
                "goalsAgainstReg": match["awayGoalsReg"] if side_name == "home" else match["homeGoalsReg"],
                "pensFor": side.get("pens"),
                "pensAgainst": opp.get("pens"),
                "wentToExtraTime": match.get("wentToExtraTime"),
                "decidedByPenalties": match.get("decidedByPenalties"),
                "result": result,
                "score": f"{match['home']['goals']}-{match['away']['goals']}",
                "scoreSource": match.get("scoreSource"),
                "scoreSourceName": match.get("scoreSourceName"),
                "reds": reds,
                "redsStatus": "missing" if reds is None else "recorded",
                "redsNote": match.get("redsNote"),
                "components": parts,
                "performance": team["performance"],
                "expectationIndex": float(team["expectation"]),
                "expectation": exp_view,
            })
            team["history"].append({
                "kickoff": match["kickoff"],
                "label": f"{'主' if side_name == 'home' else '客'} {opp['zh']} {gf}-{ga}",
                "matchId": match["id"],
                "performance": team["performance"],
                "expectation": float(team["expectation"]),
            })

        def level(code, field, base):
            if field == "performance":
                return teams[code]["performance"] / base
            return float(teams[code]["expectation"] / base)

        basket_perf.append({
            "kickoff": match["kickoff"],
            "label": f"{match['home']['zh']} {match['home']['goals']}-{match['away']['goals']} {match['away']['zh']}",
            "matchId": match["id"],
            "value": round(1000 * sum(level(c, "performance", PERF_BASE) for c in teams) / N_TEAMS, 2),
        })
        basket_exp.append({
            "kickoff": match["kickoff"],
            "label": basket_perf[-1]["label"],
            "matchId": match["id"],
            "value": round(1000 * sum(level(c, "expectation", EXP_BASE) for c in teams) / N_TEAMS, 2),
        })
        expectation = match.get("expectation") or {}
        if expectation.get("status") != "ok":
            quality.append({
                "matchId": match["id"],
                "kickoff": match["kickoff"],
                "fixture": f"{match['home']['zh']} {match['home']['goals']}-{match['away']['goals']} {match['away']['zh']}",
                "competition": match["competitionZh"],
                "issue": expectation.get("reason") or "预期价格缺失",
            })
        elif expectation.get("source") == "kalshi":
            quality.append({
                "matchId": match["id"],
                "kickoff": match["kickoff"],
                "fixture": f"{match['home']['zh']} {match['home']['goals']}-{match['away']['goals']} {match['away']['zh']}",
                "competition": match["competitionZh"],
                "issue": "没有 Polymarket 赛前价，改用 Kalshi 赛前三项价格",
                "sourceLabel": expectation.get("sourceLabel"),
            })

    perf_now = {code: row["performance"] for code, row in teams.items()}
    applied = apply_awards(perf_now, awards)
    for code, row in teams.items():
        row["performance"] = perf_now[code]
        last = row["matches"][-1] if row["matches"] else None
        row["perfChangeLast"] = last["components"]["total"] if last else 0
        row["expChangeLast"] = None if not last or last["expectation"]["status"] != "ok" else last["expectation"]["delta"]
        row["perfChangeSeason"] = row["performance"] - PERF_BASE
        row["expChangeSeason"] = float(q2(row["expectation"] - EXP_BASE))
        row["expectation"] = float(row["expectation"])
        row["resultRecord"] = {
            "w": sum(1 for m in row["matches"] if m["result"] == "win"),
            "d": sum(1 for m in row["matches"] if m["result"] == "draw"),
            "l": sum(1 for m in row["matches"] if m["result"] == "loss"),
        }

    order = sorted(teams.values(), key=lambda r: (-r["performance"], -r["expectation"], r["id"]))
    for i, row in enumerate(order, 1):
        row["rankPerf"] = i
    order_exp = sorted(teams.values(), key=lambda r: (-r["expectation"], -r["performance"], r["id"]))
    for i, row in enumerate(order_exp, 1):
        row["rankExp"] = i

    return {
        "season": payload["season"],
        "asOf": payload["asOf"],
        "asOfTime": payload.get("asOfTime"),
        "cutoffAt": payload.get("cutoffAt"),
        "timezone": payload["timezone"],
        "collectedAt": payload.get("collectedAt"),
        "cutoff": payload.get("cutoff"),
        "bases": {"performance": PERF_BASE, "expectation": 1000, "basket": 1000},
        "constituents": N_TEAMS,
        "divisor": {
            "value": N_TEAMS,
            "note": "成分股是 2026-27 赛季的 20 支英超球队，除数是 20。以后如果更换成分股，用 Divisor_new = Divisor_old × MV_after / MV_before，避免换人本身推动指数。",
        },
        "awards": {
            "applied": applied,
            "table": AWARD_POINTS,
            "note": (
                f"赛季末奖罚已经写在计算脚本里。截至 {payload.get('asOf')}，英超、欧冠、欧联、欧协联、足总杯和联赛杯都还没结束，所以这一期不加冠军、资格或降级分。"
                "社区盾和欧洲超级杯只计入当场比赛分，不另加冠军奖金，也不记晋级分。"
            ),
        },
        "verification": payload.get("verification"),
        "summary": payload.get("summary"),
        "baskets": {
            "performance": {
                "label": "表现综合指数",
                "current": basket_perf[-1]["value"],
                "history": basket_perf,
            },
            "expectation": {
                "label": "预期综合指数",
                "current": basket_exp[-1]["value"],
                "history": basket_exp,
            },
        },
        "quality": quality,
        "teams": order,
    }


def main() -> None:
    payload = json.loads(MATCHES.read_text())
    result = compute(payload, awards=[])
    OUT_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    OUT_JS.write_text("window.INDEX_DATA = " + json.dumps(result, ensure_ascii=False) + ";\n")
    print(f"{'队':<6}{'表现':>8}{'预期':>10}{'场':>4}")
    for row in result["teams"]:
        print(f"{row['nameZh']:<6}{row['performance']:>8}{row['expectation']:>10.2f}{row['played']:>4}")
    print("表现综合", result["baskets"]["performance"]["current"], "预期综合", result["baskets"]["expectation"]["current"])
    print("wrote", OUT_JSON)


if __name__ == "__main__":
    main()
