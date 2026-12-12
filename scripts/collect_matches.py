#!/usr/bin/env python3
"""Collect real 2026-27 results and pre-match prices for pe index.

pe index is the 20 Premier League clubs. Scoring rules are unchanged.

Scores come from ESPN's public scoreboard. Two super cups that ESPN does not
list are added from cited match reports. Polymarket pre-kickoff prices are the
last history point strictly before kickoff. When Polymarket is missing, Kalshi
pre-kickoff three-way YES prices are used instead. Nothing is invented: a missing red
card or a missing price stays null.
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "matches.json"
CACHE = Path("/tmp/findex-cache")
CACHE.mkdir(parents=True, exist_ok=True)

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
SHANGHAI = ZoneInfo("Asia/Shanghai")
# Set at the start of each run to the current instant. Only finished matches
# kicked off before this instant are kept. Live and unplayed matches are not.
CUTOFF: datetime | None = None
SEASON_START = datetime(2026, 8, 1, tzinfo=timezone.utc)
# Sky Sports Premier League table dated 6 December 2026. The 16:30 UTC kickoff
# that day is still 6 December in the UK, so the frozen check stops at 7 Dec 00:00 UTC.
PL_TABLE_BEFORE = datetime(2026, 12, 7, tzinfo=timezone.utc)
FETCH_HARD_FAILURES: set[str] = set()

# 2026-27 Premier League. ESPN ids are from the eng.1 teams feed.
# Promoted: Coventry City, Ipswich Town, Hull City.
# Relegated out: West Ham United, Burnley, Wolverhampton Wanderers.
# Club list: https://www.premierleague.com/en/news/4365156
TEAMS = {
    "ARS": {"espn": "359", "zh": "阿森纳", "en": "Arsenal"},
    "AVL": {"espn": "362", "zh": "阿斯顿维拉", "en": "Aston Villa"},
    "BOU": {"espn": "349", "zh": "伯恩茅斯", "en": "AFC Bournemouth"},
    "BRE": {"espn": "337", "zh": "布伦特福德", "en": "Brentford"},
    "BHA": {"espn": "331", "zh": "布莱顿", "en": "Brighton & Hove Albion"},
    "CHE": {"espn": "363", "zh": "切尔西", "en": "Chelsea"},
    "COV": {"espn": "388", "zh": "考文垂", "en": "Coventry City"},
    "CRY": {"espn": "384", "zh": "水晶宫", "en": "Crystal Palace"},
    "EVE": {"espn": "368", "zh": "埃弗顿", "en": "Everton"},
    "FUL": {"espn": "370", "zh": "富勒姆", "en": "Fulham"},
    "HUL": {"espn": "306", "zh": "赫尔城", "en": "Hull City"},
    "IPS": {"espn": "373", "zh": "伊普斯维奇", "en": "Ipswich Town"},
    "LEE": {"espn": "357", "zh": "利兹联", "en": "Leeds United"},
    "LIV": {"espn": "364", "zh": "利物浦", "en": "Liverpool"},
    "MCI": {"espn": "382", "zh": "曼城", "en": "Manchester City"},
    "MUN": {"espn": "360", "zh": "曼联", "en": "Manchester United"},
    "NEW": {"espn": "361", "zh": "纽卡斯尔", "en": "Newcastle United"},
    "NFO": {"espn": "393", "zh": "诺丁汉森林", "en": "Nottingham Forest"},
    "SUN": {"espn": "366", "zh": "桑德兰", "en": "Sunderland"},
    "TOT": {"espn": "367", "zh": "热刺", "en": "Tottenham Hotspur"},
}
ESPN_TO_CODE = {v["espn"]: k for k, v in TEAMS.items()}
PL_CODES = list(TEAMS)

# kind: league | domestic-cup | uefa | super-cup
# knockout: whether a decided tie awards advance/eliminate points.
# Every constituent is an English club, so domestic cups cover all 20.
# UEFA slugs are queried for all 20; a club with no European football returns an empty schedule.
COMPS = [
    {"slug": "eng.1", "kind": "league", "zh": "英超", "en": "Premier League", "pm": "epl", "knockout": False, "teams": PL_CODES},
    {"slug": "uefa.champions", "kind": "uefa", "zh": "欧冠", "en": "UEFA Champions League", "pm": "ucl", "knockout": False, "teams": PL_CODES},
    {"slug": "uefa.europa", "kind": "uefa", "zh": "欧联", "en": "UEFA Europa League", "pm": "uel", "knockout": False, "teams": PL_CODES},
    {"slug": "uefa.europa.conf", "kind": "uefa", "zh": "欧协联", "en": "UEFA Conference League", "pm": "col", "knockout": False, "teams": PL_CODES},
    {"slug": "eng.fa", "kind": "domestic-cup", "zh": "足总杯", "en": "FA Cup", "pm": "efa", "knockout": True, "teams": PL_CODES},
    {"slug": "eng.league_cup", "kind": "domestic-cup", "zh": "联赛杯", "en": "EFL Cup", "pm": "efl", "knockout": True, "teams": PL_CODES},
    {"slug": "uefa.super_cup", "kind": "super-cup", "zh": "欧洲超级杯", "en": "UEFA Super Cup", "pm": "usc", "knockout": False, "teams": PL_CODES},
]

# ESPN knockout playoff window begins 2027-02-15. Every UEFA match in this
# snapshot is still the league phase, so advancement points do not apply.
UCL_KNOCKOUT_START = datetime(2027, 2, 15, tzinfo=timezone.utc)

ZH_NAMES = {
    "Arsenal": "阿森纳",
    "Manchester United": "曼联",
    "Manchester City": "曼城",
    "Liverpool": "利物浦",
    "Chelsea": "切尔西",
    "Tottenham Hotspur": "热刺",
    "Real Madrid": "皇家马德里",
    "Barcelona": "巴塞罗那",
    "Atlético Madrid": "马德里竞技",
    "Atletico Madrid": "马德里竞技",
    "Juventus": "尤文图斯",
    "AC Milan": "AC米兰",
    "Internazionale": "国际米兰",
    "Inter": "国际米兰",
    "Bayern Munich": "拜仁慕尼黑",
    "Borussia Dortmund": "多特蒙德",
    "Paris Saint-Germain": "巴黎圣日耳曼",
    "Newcastle United": "纽卡斯尔",
    "Aston Villa": "阿斯顿维拉",
    "Brighton & Hove Albion": "布莱顿",
    "Crystal Palace": "水晶宫",
    "Everton": "埃弗顿",
    "Fulham": "富勒姆",
    "Brentford": "布伦特福德",
    "AFC Bournemouth": "伯恩茅斯",
    "Bournemouth": "伯恩茅斯",
    "Nottingham Forest": "诺丁汉森林",
    "Wolverhampton Wanderers": "狼队",
    "Leicester City": "莱斯特城",
    "Leeds United": "利兹联",
    "Southampton": "南安普顿",
    "Ipswich Town": "伊普斯维奇",
    "Sunderland": "桑德兰",
    "Hull City": "赫尔城",
    "Coventry City": "考文垂",
    "Burnley": "伯恩利",
    "Sheffield United": "谢菲尔德联",
    "Luton Town": "卢顿",
    "West Ham United": "西汉姆联",
    "Sevilla": "塞维利亚",
    "Real Sociedad": "皇家社会",
    "Real Betis": "皇家贝蒂斯",
    "Villarreal": "比利亚雷亚尔",
    "Athletic Club": "毕尔巴鄂竞技",
    "Athletic Bilbao": "毕尔巴鄂竞技",
    "Valencia": "瓦伦西亚",
    "Girona": "赫罗纳",
    "Osasuna": "奥萨苏纳",
    "Getafe": "赫塔费",
    "Celta Vigo": "塞尔塔",
    "RC Celta de Vigo": "塞尔塔",
    "Mallorca": "马洛卡",
    "RCD Mallorca": "马洛卡",
    "Rayo Vallecano": "巴列卡诺",
    "Las Palmas": "拉斯帕尔马斯",
    "Alavés": "阿拉维斯",
    "Alaves": "阿拉维斯",
    "Deportivo Alavés": "阿拉维斯",
    "Espanyol": "西班牙人",
    "RCD Espanyol": "西班牙人",
    "Real Valladolid": "巴利亚多利德",
    "Leganés": "莱加内斯",
    "Leganes": "莱加内斯",
    "Napoli": "那不勒斯",
    "AS Roma": "罗马",
    "Roma": "罗马",
    "Lazio": "拉齐奥",
    "Atalanta": "亚特兰大",
    "Fiorentina": "佛罗伦萨",
    "Bologna": "博洛尼亚",
    "Torino": "都灵",
    "Udinese": "乌迪内斯",
    "Genoa": "热那亚",
    "Cagliari": "卡利亚里",
    "Lecce": "莱切",
    "Monza": "蒙扎",
    "Empoli": "恩波利",
    "Parma": "帕尔马",
    "Como": "科莫",
    "Venezia": "威尼斯",
    "Hellas Verona": "维罗纳",
    "Verona": "维罗纳",
    "RB Leipzig": "莱比锡红牛",
    "Bayer Leverkusen": "勒沃库森",
    "Eintracht Frankfurt": "法兰克福",
    "VfB Stuttgart": "斯图加特",
    "SC Freiburg": "弗赖堡",
    "Freiburg": "弗赖堡",
    "Borussia Mönchengladbach": "门兴格拉德巴赫",
    "Borussia Monchengladbach": "门兴格拉德巴赫",
    "VfL Wolfsburg": "沃尔夫斯堡",
    "Wolfsburg": "沃尔夫斯堡",
    "Union Berlin": "柏林联合",
    "1. FC Union Berlin": "柏林联合",
    "Mainz": "美因茨",
    "1. FSV Mainz 05": "美因茨",
    "Mainz 05": "美因茨",
    "Werder Bremen": "不来梅",
    "TSG Hoffenheim": "霍芬海姆",
    "Hoffenheim": "霍芬海姆",
    "FC Augsburg": "奥格斯堡",
    "Augsburg": "奥格斯堡",
    "1. FC Heidenheim 1846": "海登海姆",
    "Heidenheim": "海登海姆",
    "FC St. Pauli": "圣保利",
    "St. Pauli": "圣保利",
    "Holstein Kiel": "荷尔斯泰因基尔",
    "Hertha Berlin": "柏林赫塔",
    "Hertha BSC": "柏林赫塔",
    "1. FC Magdeburg": "马格德堡",
    "VfL Osnabrück": "奥斯纳布吕克",
    "VfL Osnabruck": "奥斯纳布吕克",
    "Olympique Marseille": "马赛",
    "Marseille": "马赛",
    "Olympique Lyonnais": "里昂",
    "Lyon": "里昂",
    "AS Monaco": "摩纳哥",
    "Monaco": "摩纳哥",
    "Lille": "里尔",
    "LOSC Lille": "里尔",
    "Nice": "尼斯",
    "OGC Nice": "尼斯",
    "Lens": "朗斯",
    "RC Lens": "朗斯",
    "Rennes": "雷恩",
    "Stade Rennais": "雷恩",
    "Strasbourg": "斯特拉斯堡",
    "Toulouse": "图卢兹",
    "Nantes": "南特",
    "Reims": "兰斯",
    "Stade de Reims": "兰斯",
    "Montpellier": "蒙彼利埃",
    "Brest": "布雷斯特",
    "Stade Brestois": "布雷斯特",
    "Le Havre": "勒阿弗尔",
    "Auxerre": "欧塞尔",
    "Angers": "昂热",
    "Saint-Etienne": "圣埃蒂安",
    "Saint-Étienne": "圣埃蒂安",
    "Slavia Prague": "布拉格斯拉维亚",
    "Fleetwood Town": "弗利特伍德",
    "FC Copenhagen": "哥本哈根",
    "Sporting CP": "葡萄牙体育",
    "Benfica": "本菲卡",
    "SL Benfica": "本菲卡",
    "FC Porto": "波尔图",
    "Porto": "波尔图",
    "Ajax": "阿贾克斯",
    "PSV Eindhoven": "埃因霍温",
    "PSV": "埃因霍温",
    "Feyenoord": "费耶诺德",
    "Galatasaray": "加拉塔萨雷",
    "Fenerbahce": "费内巴切",
    "Fenerbahçe": "费内巴切",
    "Besiktas": "贝西克塔斯",
    "Celtic": "凯尔特人",
    "Rangers": "流浪者",
    "Club Brugge": "布鲁日",
    "Shakhtar Donetsk": "顿涅茨克矿工",
    "Red Bull Salzburg": "萨尔茨堡红牛",
    "Dinamo Zagreb": "萨格勒布迪纳摩",
    "Red Star Belgrade": "贝尔格莱德红星",
    "Olympiacos": "奥林匹亚科斯",
    "PAOK": "PAOK",
    "Bodo/Glimt": "博德闪耀",
    "Bodø/Glimt": "博德闪耀",
    "Ferencvaros": "费伦茨瓦罗斯",
    "Qarabag": "卡拉巴赫",
    "Qarabağ": "卡拉巴赫",
    "Pafos": "帕福斯",
    "Kairat": "凯拉特",
    "Kairat Almaty": "凯拉特",
    "Athletic": "毕尔巴鄂竞技",
    "Real Oviedo": "皇家奥维耶多",
    "Oviedo": "皇家奥维耶多",
    "Elche": "埃尔切",
    "Levante": "莱万特",
    "Girona FC": "赫罗纳",
    "Pisa": "比萨",
    "Cremonese": "克雷莫内塞",
    "Sassuolo": "萨索洛",
    "FC Köln": "科隆",
    "1. FC Köln": "科隆",
    "Hamburger SV": "汉堡",
    "HSV": "汉堡",
    "Paris FC": "巴黎FC",
    "Lorient": "洛里昂",
    "Metz": "梅斯",
    "Angers SCO": "昂热",
    "Stade Rennais": "雷恩",
    "Frosinone": "弗罗西诺内",
    "Sabah FK": "萨巴赫",
    "Málaga": "马拉加",
    "Malaga": "马拉加",
    "Hamburg SV": "汉堡",
    "Schalke 04": "沙尔克",
    "FC Schalke 04": "沙尔克",
    "Feyenoord Rotterdam": "费耶诺德",
    "SC Paderborn 07": "帕德博恩",
    "SV Elversberg": "埃尔弗斯贝格",
    "Racing Santander": "桑坦德竞技",
    "Viking FK": "维京",
    "AEK Athens": "AEK雅典",
    "Deportivo": "拉科鲁尼亚",
    "Charlton Athletic": "查尔顿",
    "Stoke City": "斯托克城",
    "Plymouth Argyle": "普利茅斯",
    "Birmingham City": "伯明翰",
    "West Bromwich Albion": "西布朗",
    "Preston North End": "普雷斯顿",
    "AFC Wimbledon": "温布尔登",
    "Lincoln City": "林肯城",
    "Middlesbrough": "米德尔斯堡",
    "Millwall": "米尔沃尔",
    "Reading": "雷丁",
    "Lech Poznan": "波兹南莱赫",
    "Lech Poznań": "波兹南莱赫",
    "Jagiellonia Bialystok": "雅盖隆",
    "Jagiellonia Białystok": "雅盖隆",
    "Torreense": "托雷恩斯",
    "SCU Torreense": "托雷恩斯",
    "SK Sturm Graz": "格拉茨风暴",
    "Sturm Graz": "格拉茨风暴",
    "Kauno Zalgiris": "考纳扎尔吉里斯",
    "Kauno Žalgiris": "考纳扎尔吉里斯",
    "Jablonec": "亚布洛内茨",
    "FK Jablonec": "亚布洛内茨",
    "Sparta Prague": "布拉格斯巴达",
    "Sparta Praha": "布拉格斯巴达",
    "Universitatea Craiova": "克拉约瓦大学",
    "CS Universitatea Craiova": "克拉约瓦大学",
    "Viktoria Plzen": "比尔森胜利",
    "Viktoria Plzeň": "比尔森胜利",
    "HEBC Hamburg": "HEBC汉堡",
    "Slovan Bratislava": "布拉迪斯拉发斯洛万",
    "Norwich City": "诺维奇",
    "NEC Nijmegen": "奈梅亨",
    "Le Mans": "勒芒",
    "LASK Linz": "林茨LASK",
    "RB Salzburg": "萨尔茨堡红牛",
    "AZ Alkmaar": "阿尔克马尔",
    "Troyes": "特鲁瓦",
    "FC Cologne": "科隆",
    "Omonia Nicosia": "尼科西亚奥莫尼亚",
    "Hapoel Be'er": "贝尔谢巴哈普尔",
}


def http_json(url: str, timeout: int = 40, attempts: int = 4):
    path = CACHE / (re.sub(r"[^a-zA-Z0-9]+", "_", url)[:180] + ".json")
    if path.exists() and path.stat().st_size > 0:
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            path.unlink(missing_ok=True)
    last = None
    for i in range(attempts):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            data = json.loads(raw.decode("utf-8"))
            path.write_text(json.dumps(data))
            return data
        except urllib.error.HTTPError as err:
            last = err
            if err.code in (404, 400):
                return None
            time.sleep(0.6 * (i + 1))
        except Exception as err:  # noqa: BLE001
            last = err
            time.sleep(0.6 * (i + 1))
    FETCH_HARD_FAILURES.add(url)
    print("FETCH FAIL", url, last)
    return None


def refresh_cutoff() -> datetime:
    """Move the collection cutoff to this run's current UTC time."""
    global CUTOFF
    CUTOFF = datetime.now(timezone.utc).replace(microsecond=0)
    return CUTOFF


def include_finished(kick: datetime | None, completed: bool) -> bool:
    """True only for a full-time match kicked off in the open season window."""
    if not completed or kick is None or CUTOFF is None:
        return False
    return SEASON_START <= kick < CUTOFF


def cutoff_metadata(moment: datetime) -> dict:
    local = moment.astimezone(SHANGHAI)
    stamp = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    local_stamp = local.strftime("%Y-%m-%d %H:%M")
    return {
        "asOf": local.strftime("%Y-%m-%d"),
        "asOfTime": local_stamp,
        "cutoffAt": stamp,
        "timezone": "Asia/Shanghai",
        "cutoff": (
            "Matches with a full-time result and kickoff before "
            f"{stamp} ({local_stamp} Asia/Shanghai). "
            "Live and unplayed matches are excluded."
        ),
    }


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    text = text.replace(" ", "T") if "T" not in text and "+" in text else text
    # "2026-10-18 15:30:00+00" -> iso
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", value):
        text = value.replace(" ", "T")
        if text.endswith("+00"):
            text += ":00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def score_tuple(competitor: dict) -> tuple[int | None, int | None]:
    raw = competitor.get("score")
    pens = competitor.get("shootoutScore")
    if isinstance(raw, dict):
        if raw.get("shootoutScore") is not None:
            pens = raw.get("shootoutScore")
        shown = raw.get("displayValue")
        if shown is None:
            shown = raw.get("value")
        goals = int(float(shown)) if shown is not None else None
    elif raw is None:
        goals = None
    else:
        goals = int(raw)
    pens_n = int(float(pens)) if pens is not None else None
    return goals, pens_n


def minute_of(display: str | None) -> tuple[int | None, bool]:
    """Return (base minute, is_stoppage_of_that_minute). 90+5 is regulation."""
    if not display:
        return None, False
    m = re.search(r"(\d+)\s*(?:\+\s*(\d+))?", display)
    if not m:
        return None, False
    return int(m.group(1)), m.group(2) is not None


def norm_name(name: str) -> str:
    text = unicodedata.normalize("NFKD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = text.replace(".", " ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    drop = {
        "fc", "afc", "cf", "cfc", "sc", "ac", "as", "ss", "rc", "rcd", "vfl", "vfb",
        "tsg", "fsv", "ogc", "losc", "club", "de", "the", "calcio", "futbol",
    }
    tokens = [t for t in text.split() if t not in drop and t != "1"]
    joined = " ".join(tokens)
    replacements = [
        ("manchester united", "man united"),
        ("manchester city", "man city"),
        ("tottenham hotspur", "tottenham"),
        ("paris saint germain", "psg"),
        ("paris sg", "psg"),
        ("stade rennais", "rennes"),
        ("hamburger sv", "hamburg"),
        ("hamburger", "hamburg"),
        ("bayern munich", "bayern"),
        ("bayern munchen", "bayern"),
        ("borussia dortmund", "dortmund"),
        ("atletico de madrid", "atletico"),
        ("atletico madrid", "atletico"),
        ("real madrid", "real madrid"),
        ("internazionale milano", "inter"),
        ("internazionale", "inter"),
        ("inter milan", "inter"),
        ("borussia monchengladbach", "monchengladbach"),
        ("athletic bilbao", "athletic"),
        ("athletic club", "athletic"),
        ("nottingham forest", "nottingham forest"),
        ("nottm forest", "nottingham forest"),
        ("nott m forest", "nottingham forest"),
        ("spurs", "tottenham"),
        ("wolverhampton wanderers", "wolves"),
        ("brighton and hove albion", "brighton"),
        ("brighton hove albion", "brighton"),
        ("west ham united", "west ham"),
        ("newcastle united", "newcastle"),
        ("leicester city", "leicester"),
        ("leeds united", "leeds"),
        ("crystal palace", "crystal palace"),
        ("afc bournemouth", "bournemouth"),
        ("hull city", "hull"),
        ("ipswich town", "ipswich"),
        ("coventry city", "coventry"),
        ("manchester city", "man city"),
        ("rb leipzig", "leipzig"),
        ("bayer 04 leverkusen", "leverkusen"),
        ("bayer leverkusen", "leverkusen"),
        ("eintracht frankfurt", "frankfurt"),
        ("sporting cp", "sporting"),
        ("red bull salzburg", "salzburg"),
        ("olympique marseille", "marseille"),
        ("olympique lyonnais", "lyon"),
        ("slavia praha", "slavia prague"),
        ("slavia prague", "slavia prague"),
    ]
    for src, dst in replacements:
        if joined == src or joined.endswith(" " + src) or joined.startswith(src + " ") or f" {src} " in f" {joined} ":
            joined = joined.replace(src, dst)
            break
    if joined in {"inter", "internazionale"}:
        return "inter"
    if joined in {"milan", "ac milan"}:
        return "milan"
    joined = joined.replace("rennais", "rennes")
    return joined


def same_team(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if norm_name(a) == norm_name(b):
        return True
    drop = {"fc", "sv", "sc", "fk", "cf", "09", "07", "1846", "1901", "bv", "vfl", "vfb", "tsg"}
    ta = {t for t in norm_name(a).split() if t not in drop}
    tb = {t for t in norm_name(b).split() if t not in drop}
    if not ta or not tb:
        return False
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    weak = {"united", "city", "real", "club", "sporting", "athletic", "borussia", "olympique", "dynamo", "dinamo", "inter"}
    # "inter" alone may equal Internazionale via norm_name, which is handled above.
    return small <= big and any(len(t) >= 4 and t not in weak for t in small)


def zh_of(en: str, code: str | None) -> str:
    if code and code in TEAMS:
        return TEAMS[code]["zh"]
    if en in ZH_NAMES:
        return ZH_NAMES[en]
    # loose
    for k, v in ZH_NAMES.items():
        if norm_name(k) == norm_name(en):
            return v
    return en


def side_blob(comp: dict, side_name: str) -> dict:
    for c in comp["competitors"]:
        if c.get("homeAway") == side_name:
            goals, pens = score_tuple(c)
            team = c.get("team") or {}
            espn_id = str(team.get("id") or "")
            en = team.get("displayName") or team.get("name") or ""
            code = ESPN_TO_CODE.get(espn_id)
            winner = c.get("winner")
            if isinstance(c.get("score"), dict) and "winner" in c["score"]:
                winner = c["score"].get("winner")
            return {
                "espnId": espn_id,
                "code": code,
                "en": en,
                "zh": zh_of(en, code),
                "goals": goals,
                "pens": pens,
                "winner": winner,
            }
    raise KeyError(side_name)


def parse_details(details: list | None) -> dict:
    if not details:
        return {"reds": None, "redsRecorded": False, "reg": None, "et": None, "goalEvents": 0}
    reds = {"home": 0, "away": 0}
    reg = {"home": 0, "away": 0}
    et = {"home": 0, "away": 0}
    goals = 0
    # details from the scoreboard do not label home/away, only team id.
    # Caller remaps using team ids. Here we keep by team id.
    by_team_red = {}
    by_team_reg = {}
    by_team_et = {}
    for det in details:
        team_id = str((det.get("team") or {}).get("id") or "")
        if det.get("redCard"):
            by_team_red[team_id] = by_team_red.get(team_id, 0) + 1
        if det.get("scoringPlay") and not det.get("shootout"):
            minute, _stop = minute_of((det.get("clock") or {}).get("displayValue"))
            goals += 1
            bucket = by_team_et if (minute is not None and minute > 90) else by_team_reg
            if minute is None:
                bucket = by_team_reg
            bucket[team_id] = bucket.get(team_id, 0) + 1
    return {
        "redsRecorded": True,
        "redsByTeam": by_team_red,
        "regByTeam": by_team_reg,
        "etByTeam": by_team_et,
        "goalEvents": goals,
    }


def event_to_match(event: dict, comp_meta: dict, board: dict | None) -> dict | None:
    comp = event["competitions"][0]
    status = comp.get("status") or {}
    stype = (status.get("type") or {})
    kick = parse_dt(event.get("date") or comp.get("date"))
    if not include_finished(kick, bool(stype.get("completed"))):
        return None
    use = board or comp
    # Prefer scoreboard competition when present.
    if board:
        comp = board
        status = comp.get("status") or status
        stype = (status.get("type") or {})
    try:
        home = side_blob(comp, "home")
        away = side_blob(comp, "away")
    except KeyError:
        return None
    if home["goals"] is None or away["goals"] is None:
        return None
    if home["code"] is None and away["code"] is None:
        return None
    details = comp.get("details")
    parsed = parse_details(details if isinstance(details, list) else None)
    def reds_for(side):
        if not parsed["redsRecorded"]:
            return None
        return int(parsed["redsByTeam"].get(side["espnId"], 0))
    home_reds = reds_for(home)
    away_reds = reds_for(away)
    status_name = stype.get("name") or ""
    went_pens = "PEN" in status_name or home["pens"] is not None or away["pens"] is not None
    et_goals = 0
    if parsed["redsRecorded"]:
        et_goals = sum(parsed["etByTeam"].values())
    went_et = "AET" in status_name or "EXTRA" in status_name or (status.get("period") in (3, 4)) or et_goals > 0
    reg_home = reg_away = None
    if parsed["redsRecorded"] and parsed["goalEvents"]:
        rh = parsed["regByTeam"].get(home["espnId"], 0)
        ra = parsed["regByTeam"].get(away["espnId"], 0)
        eh = parsed["etByTeam"].get(home["espnId"], 0)
        ea = parsed["etByTeam"].get(away["espnId"], 0)
        if rh + eh == home["goals"] and ra + ea == away["goals"]:
            reg_home, reg_away = rh, ra
            home_et, away_et = eh, ea
        else:
            home_et = away_et = None
    else:
        home_et = away_et = None
    if not went_et and not went_pens:
        reg_home, reg_away = home["goals"], away["goals"]
        home_et = away_et = 0
    knockout = bool(comp_meta["knockout"])
    if comp_meta["kind"] == "uefa":
        knockout = kick >= UCL_KNOCKOUT_START
    stage = "league" if comp_meta["kind"] == "league" else ("league-phase" if comp_meta["kind"] == "uefa" and not knockout else comp_meta["kind"])
    decided = home["goals"] != away["goals"] or went_pens
    return {
        "id": str(event["id"]),
        "kickoff": kick.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "competitionSlug": comp_meta["slug"],
        "competitionZh": comp_meta["zh"],
        "competitionEn": comp_meta["en"],
        "kind": comp_meta["kind"],
        "stage": stage,
        "knockoutTie": knockout,
        "decided": decided if knockout else False,
        "home": {k: home[k] for k in ("espnId", "code", "en", "zh", "goals", "pens")},
        "away": {k: away[k] for k in ("espnId", "code", "en", "zh", "goals", "pens")},
        "homeWinner": bool(home["winner"]) if home["winner"] is not None else home["goals"] > away["goals"],
        "awayWinner": bool(away["winner"]) if away["winner"] is not None else away["goals"] > home["goals"],
        "homeReds": home_reds,
        "awayReds": away_reds,
        "redsStatus": "recorded" if home_reds is not None else "missing",
        "redsNote": None if home_reds is not None else "ESPN 记分板没有这场的事件列表，红牌数缺失，不按 0 处理。",
        "wentToExtraTime": bool(went_et),
        "decidedByPenalties": bool(went_pens),
        "homeGoalsReg": reg_home,
        "awayGoalsReg": reg_away,
        "homeGoalsEt": home_et,
        "awayGoalsEt": away_et,
        "regulationKnown": reg_home is not None,
        "statusName": status_name,
        "scoreSource": f"https://www.espn.com/soccer/match/_/gameId/{event['id']}",
        "scoreSourceName": "ESPN",
        "tieId": str(event["id"]) if knockout else None,
    }


def collect_espn() -> tuple[list[dict], list[str]]:
    if CUTOFF is None:
        raise RuntimeError("refresh_cutoff() must run before collect_espn()")
    found: dict[str, dict] = {}
    jobs = []
    for comp in COMPS:
        for code in comp["teams"]:
            jobs.append((comp, code))
    print(f"schedule requests {len(jobs)}")
    schedule_failures: list[str] = []

    def one(job):
        comp, code = job
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{comp['slug']}/teams/{TEAMS[code]['espn']}/schedule?season=2026"
        data = http_json(url)
        if data is None and url in FETCH_HARD_FAILURES:
            return comp, url, None
        events = (data or {}).get("events") or []
        return comp, url, events

    pending_dates = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in as_completed([pool.submit(one, j) for j in jobs]):
            comp, url, events = fut.result()
            if events is None:
                schedule_failures.append(url)
                continue
            for event in events:
                kick = parse_dt(event.get("date"))
                st = (((event.get("competitions") or [{}])[0].get("status") or {}).get("type") or {})
                if not include_finished(kick, bool(st.get("completed"))):
                    continue
                eid = str(event["id"])
                pending_dates.setdefault((comp["slug"], kick.strftime("%Y%m%d")), []).append(eid)
                found[eid] = {"event": event, "comp": comp, "board": None}

    print(f"completed candidate matches {len(found)} on {len(pending_dates)} dates")
    if schedule_failures:
        print("schedule hard failures", len(schedule_failures))

    # Team schedules sometimes omit a match that the scoreboard already marks
    # full time. Look back across the last few days so a finished match is not
    # stuck behind that lag. Live and scheduled rows are still dropped.
    comp_by_slug = {c["slug"]: c for c in COMPS}
    tracked = set(ESPN_TO_CODE)
    sweep_dates = []
    day = (CUTOFF - timedelta(days=5)).date()
    last_day = CUTOFF.date()
    while day <= last_day:
        sweep_dates.append(day.strftime("%Y%m%d"))
        day += timedelta(days=1)
    sweep_dates.insert(0, (CUTOFF.date() - timedelta(days=6)).strftime("%Y%m%d"))

    def sweep_job(item):
        slug, ymd = item
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={ymd}&limit=300"
        data = http_json(url)
        failed = data is None and url in FETCH_HARD_FAILURES
        events = [] if not data else (data.get("events") or [])
        return slug, events, failed

    sweep_failures = 0
    sweep_jobs = [(comp["slug"], ymd) for comp in COMPS for ymd in sweep_dates]
    print(f"recent scoreboard sweep {len(sweep_jobs)}")
    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in as_completed([pool.submit(sweep_job, item) for item in sweep_jobs]):
            slug, events, failed = fut.result()
            if failed:
                sweep_failures += 1
                continue
            comp = comp_by_slug[slug]
            for event in events:
                kick = parse_dt(event.get("date"))
                comp0 = (event.get("competitions") or [{}])[0]
                st = ((comp0.get("status") or {}).get("type") or {})
                if not include_finished(kick, bool(st.get("completed"))):
                    continue
                side_ids = [str((side.get("team") or {}).get("id") or "") for side in (comp0.get("competitors") or [])]
                if not any(side_id in tracked for side_id in side_ids):
                    continue
                eid = str(event.get("id") or "")
                if not eid or eid in found:
                    continue
                found[eid] = {"event": event, "comp": comp, "board": comp0}
                print("scoreboard sweep added", eid, slug, kick.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if sweep_failures:
        print("scoreboard sweep warnings", sweep_failures, "(kept going; last good matches are still required)")

    def board_job(item):
        slug, ymd = item
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={ymd}&limit=300"
        data = http_json(url) or {}
        return slug, ymd, {str(e["id"]): e for e in data.get("events") or []}

    boards = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for fut in as_completed([pool.submit(board_job, k) for k in pending_dates]):
            slug, ymd, mapping = fut.result()
            boards[(slug, ymd)] = mapping

    # Second chance: event missing from that UTC date (US date filter).
    missing = []
    for eid, row in found.items():
        if row.get("board"):
            continue
        kick = parse_dt(row["event"]["date"])
        key = (row["comp"]["slug"], kick.strftime("%Y%m%d"))
        ev = boards.get(key, {}).get(eid)
        if ev:
            row["board"] = ev["competitions"][0]
        else:
            missing.append(eid)
    if missing:
        print("scoreboard miss", len(missing), "retrying neighbour dates")
        for eid in missing:
            row = found[eid]
            kick = parse_dt(row["event"]["date"])
            for delta in (-1, 1):
                ymd = (kick + timedelta(days=delta)).strftime("%Y%m%d")
                key = (row["comp"]["slug"], ymd)
                if key not in boards:
                    data = http_json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{row['comp']['slug']}/scoreboard?dates={ymd}&limit=300") or {}
                    boards[key] = {str(e["id"]): e for e in data.get("events") or []}
                ev = boards[key].get(eid)
                if ev:
                    row["board"] = ev["competitions"][0]
                    break

    matches = []
    for eid, row in found.items():
        match = event_to_match(row["event"], row["comp"], row["board"])
        if match:
            matches.append(match)
    matches.sort(key=lambda m: (m["kickoff"], m["id"]))
    return matches, schedule_failures


def add_manual(matches: list[dict]) -> list[dict]:
    """Super cups ESPN's soccer slugs do not expose, cited from match reports."""
    have = {(m["competitionEn"], m["home"]["code"], m["away"]["code"], m["kickoff"][:10]) for m in matches}
    shield = {
        "id": "manual-community-shield-2026",
        "kickoff": "2026-08-16T14:00:00Z",
        "competitionSlug": "eng.community_shield",
        "competitionZh": "社区盾",
        "competitionEn": "FA Community Shield",
        "kind": "super-cup",
        "stage": "final",
        "knockoutTie": False,
        "decided": False,
        "home": {"espnId": "359", "code": "ARS", "en": "Arsenal", "zh": "阿森纳", "goals": 3, "pens": None},
        "away": {"espnId": "382", "code": "MCI", "en": "Manchester City", "zh": "曼城", "goals": 0, "pens": None},
        "homeWinner": True,
        "awayWinner": False,
        "homeReds": 0,
        "awayReds": 0,
        "redsStatus": "recorded",
        "redsNote": "Sky Sports 技术统计写明双方红牌均为 0。",
        "wentToExtraTime": False,
        "decidedByPenalties": False,
        "homeGoalsReg": 3,
        "awayGoalsReg": 0,
        "homeGoalsEt": 0,
        "awayGoalsEt": 0,
        "regulationKnown": True,
        "statusName": "STATUS_FULL_TIME",
        "scoreSource": "https://www.thefa.com/news/2026/aug/16/fa-community-shield-2026-report-16082026",
        "scoreSourceName": "The FA",
        "extraSources": [
            "https://www.bbc.com/sport/football/live/cv4g34g19p2kt",
            "https://www.skysports.com/football/arsenal-vs-manchester-city/stats/556659",
        ],
        "tieId": None,
        "kickoffSource": "The FA：2026-08-16 15:00 BST",
    }
    for extra in (shield,):
        key = (extra["competitionEn"], extra["home"]["code"], extra["away"]["code"], extra["kickoff"][:10])
        if key not in have:
            matches.append(extra)
    matches.sort(key=lambda m: (m["kickoff"], m["id"]))
    return matches


def load_polymarket_events() -> list[dict]:
    sports = http_json("https://gamma-api.polymarket.com/sports") or []
    series = {}
    for row in sports:
        sport = row.get("sport")
        if sport and row.get("series"):
            series[sport] = str(row["series"])
    wanted = sorted({c["pm"] for c in COMPS} | {"ecs"})
    events = []
    for code in wanted:
        sid = series.get(code)
        if not sid:
            print("no polymarket series", code)
            continue
        offset = 0
        while offset < 5000:
            url = f"https://gamma-api.polymarket.com/events?series_id={sid}&limit=100&offset={offset}"
            batch = http_json(url)
            if not batch:
                break
            events.extend(batch)
            if len(batch) < 100:
                break
            offset += 100
        print(f"polymarket {code} fetched, running total {len(events)}")
    kept = []
    for ev in events:
        slug = ev.get("slug") or ""
        if slug.endswith("-more-markets"):
            continue
        start = parse_dt(ev.get("startTime") or ev.get("startDate"))
        if CUTOFF is None or start is None or start < SEASON_START or start >= CUTOFF + timedelta(days=1):
            continue
        markets = [m for m in (ev.get("markets") or []) if m.get("sportsMarketType") == "moneyline"]
        if len(markets) < 3:
            continue
        title = ev.get("title") or ""
        if " vs. " not in title and " vs " not in title:
            continue
        kept.append(ev)
    print("polymarket moneyline events in window", len(kept))
    return kept


def pm_outcome(ev: dict) -> dict | None:
    title = ev.get("title") or ""
    if " vs. " in title:
        splitter = " vs. "
    elif " vs " in title:
        splitter = " vs "
    else:
        return None
    home_name, away_name = title.split(splitter, 1)
    home_name = re.sub(r"\s+-\s+More Markets$", "", home_name).strip()
    away_name = re.sub(r"\s+-\s+More Markets$", "", away_name).strip()
    tokens = {"home": None, "away": None, "draw": None, "questions": {}}
    start = parse_dt(ev.get("startTime"))
    for m in ev.get("markets") or []:
        if m.get("sportsMarketType") != "moneyline":
            continue
        try:
            outcomes = json.loads(m["outcomes"]) if isinstance(m["outcomes"], str) else m["outcomes"]
            ids = json.loads(m["clobTokenIds"]) if isinstance(m["clobTokenIds"], str) else m["clobTokenIds"]
        except (TypeError, json.JSONDecodeError, KeyError):
            continue
        if not outcomes or outcomes[0] != "Yes" or not ids:
            continue
        question = m.get("question") or ""
        group = m.get("groupItemTitle") or ""
        gst = parse_dt(m.get("gameStartTime")) or start
        named = re.search(r"Will (.+?) win on", question, re.I)
        club = named.group(1) if named else group
        if "draw" in question.lower() or group.lower().startswith("draw"):
            tokens["draw"] = ids[0]
            tokens["questions"]["draw"] = question
        elif norm_name(club) == norm_name(home_name):
            tokens["home"] = ids[0]
            tokens["questions"]["home"] = question
        elif norm_name(club) == norm_name(away_name):
            tokens["away"] = ids[0]
            tokens["questions"]["away"] = question
        if gst:
            start = gst
    if not (tokens["home"] and tokens["away"] and tokens["draw"]):
        return None
    return {
        "slug": ev.get("slug"),
        "title": title,
        "home": home_name,
        "away": away_name,
        "start": start,
        "tokens": tokens,
        "description": (ev.get("description") or "")[:500],
    }


PM_BY_SLUG = {c["slug"]: c["pm"] for c in COMPS}
PM_BY_SLUG["eng.community_shield"] = "ecs"
_TEAM_TABLES: dict[str, list] = {}


def league_teams(league: str) -> list:
    if league in _TEAM_TABLES:
        return _TEAM_TABLES[league]
    rows = []
    offset = 0
    while offset < 1500:
        data = http_json(f"https://gamma-api.polymarket.com/teams?league={league}&limit=100&offset={offset}")
        if not data:
            break
        rows.extend(data)
        if len(data) < 100:
            break
        offset += 100
    _TEAM_TABLES[league] = rows
    print(f"polymarket teams {league}: {len(rows)}")
    return rows


def abbrs_for(league: str, espn_name: str) -> list[str]:
    found = []
    for row in league_teams(league):
        labels = [row.get("name") or "", row.get("alias") or ""]
        if any(same_team(label, espn_name) for label in labels if label):
            abbr = (row.get("abbreviation") or "").lower()
            if abbr and abbr not in found:
                found.append(abbr)
    return found


def event_by_slug(slug: str) -> dict | None:
    data = http_json(f"https://gamma-api.polymarket.com/events?slug={urllib.parse.quote(slug)}")
    if not data:
        return None
    return pm_outcome(data[0])


def price_as_of(token: str, kick: datetime) -> dict | None:
    as_of = int(kick.timestamp()) - 1
    url = f"https://data-api.polymarket.com/v2/prices-history?token_id={token}&as_of={as_of}"
    data = http_json(url)
    rows = (data or {}).get("data") or []
    if not rows:
        return None
    row = rows[-1]
    ts = int(row["timestamp"])
    if ts >= int(kick.timestamp()):
        return None
    price = float(row["price"])
    if price < 0 or price > 1:
        return None
    return {"price": price, "timestamp": ts, "resolutionSeconds": row.get("resolution_seconds")}


def search_polymarket(match: dict) -> dict | None:
    """Find the moneyline event for one match. Search is per fixture, not a season dump."""
    aliases = {
        "Internazionale": ["Inter", "FC Internazionale Milano"],
        "HEBC Hamburg": ["Hamburger SV", "Hamburg"],
        "Lens": ["RC Lens", "Racing Club de Lens"],
        "Paris Saint-Germain": ["Paris SG", "PSG"],
        "Atlético Madrid": ["Atletico Madrid", "Atletico de Madrid"],
        "Bayern Munich": ["Bayern Munchen", "FC Bayern Munchen"],
        "Borussia Dortmund": ["Dortmund"],
        "Manchester United": ["Man United", "Man Utd"],
        "Manchester City": ["Man City"],
        "Tottenham Hotspur": ["Tottenham", "Spurs"],
        "Brighton & Hove Albion": ["Brighton", "Brighton and Hove Albion"],
        "AFC Bournemouth": ["Bournemouth"],
        "Newcastle United": ["Newcastle"],
        "Nottingham Forest": ["Nott'm Forest", "Nottingham"],
        "Leeds United": ["Leeds"],
        "Leicester City": ["Leicester"],
        "West Ham United": ["West Ham"],
        "Wolverhampton Wanderers": ["Wolves", "Wolverhampton"],
    }
    home_alts = [match["home"]["en"], *aliases.get(match["home"]["en"], [])]
    away_alts = [match["away"]["en"], *aliases.get(match["away"]["en"], [])]
    kick = parse_dt(match["kickoff"])
    league = PM_BY_SLUG.get(match["competitionSlug"])
    if league:
        homes = abbrs_for(league, match["home"]["en"])
        aways = abbrs_for(league, match["away"]["en"])
        date = kick.strftime("%Y-%m-%d")
        dates = [date]
        if kick.hour >= 22:
            dates.append((kick + timedelta(days=1)).strftime("%Y-%m-%d"))
        if kick.hour <= 3:
            dates.append((kick - timedelta(days=1)).strftime("%Y-%m-%d"))
        for day in dates:
            for hab in homes:
                for aab in aways:
                    found = event_by_slug(f"{league}-{hab}-{aab}-{day}")
                    if not found or not found.get("start"):
                        continue
                    if abs((found["start"] - kick).total_seconds()) > 6 * 3600:
                        continue
                    sides = {found["home"], found["away"]}
                    if any(same_team(side, match["home"]["en"]) for side in sides) and any(same_team(side, match["away"]["en"]) for side in sides):
                        return found
    best = None
    best_dt = 10**12
    for home in home_alts:
        for away in away_alts:
            query = urllib.parse.quote(f"{home} vs. {away}")
            data = http_json(f"https://gamma-api.polymarket.com/public-search?q={query}&limit=20")
            for ev in (data or {}).get("events") or []:
                parsed = pm_outcome(ev)
                if not parsed or not parsed.get("start"):
                    continue
                homes = {norm_name(x) for x in home_alts}
                aways = {norm_name(x) for x in away_alts}
                if not (same_team(parsed["home"], match["home"]["en"]) or same_team(parsed["away"], match["home"]["en"])):
                    continue
                if not (same_team(parsed["home"], match["away"]["en"]) or same_team(parsed["away"], match["away"]["en"])):
                    continue
                delta = abs((parsed["start"] - kick).total_seconds())
                if delta <= 6 * 3600 and delta < best_dt:
                    best = parsed
                    best_dt = delta
            if best is not None and best_dt <= 90 * 60:
                return best
    return best


def attach_prices(matches: list[dict]) -> None:
    jobs = []
    pending = [m for m in matches if (m.get("expectation") or {}).get("status") != "ok"]
    print("polymarket lookups", len(pending), "already priced", len(matches) - len(pending))
    for i, match in enumerate(pending, 1):
        ev = search_polymarket(match)
        if ev:
            jobs.append((match, ev))
        else:
            match["expectation"] = {
                "status": "missing",
                "reason": "没有找到与这场比赛对应的 Polymarket 胜平负市场。",
                "source": None,
            }
        if i % 40 == 0:
            print("polymarket search", i, "/", len(pending), "matched", len(jobs))
    print("polymarket matched", len(jobs), "unmatched", len(pending) - len(jobs))

    def fetch_trio(job):
        m, ev = job
        kick = parse_dt(m["kickoff"])
        # Prices follow the club named in the market, not the title's home/away order.
        # A reversed listing (the Rennes fixture was moved) must not swap the two win prices.
        def token_for(espn_name: str) -> str | None:
            if same_team(ev["home"], espn_name):
                return ev["tokens"]["home"]
            if same_team(ev["away"], espn_name):
                return ev["tokens"]["away"]
            return None
        home_tok = token_for(m["home"]["en"])
        away_tok = token_for(m["away"]["en"])
        if not home_tok or not away_tok or home_tok == away_tok:
            return m, ev, {"home": None, "away": None, "draw": None}
        prices = {
            "home": price_as_of(home_tok, kick),
            "away": price_as_of(away_tok, kick),
            "draw": price_as_of(ev["tokens"]["draw"], kick),
        }
        return m, ev, prices

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(fetch_trio, j) for j in jobs]
        done = 0
        for fut in as_completed(futs):
            m, ev, prices = fut.result()
            done += 1
            if done % 25 == 0:
                print("prices", done, "/", len(jobs))
            if any(prices[s] is None for s in ("home", "away", "draw")):
                m["expectation"] = {
                    "status": "missing",
                    "reason": "Polymarket 有这场市场，但开赛前价格历史不完整。",
                    "source": "polymarket",
                    "slug": ev["slug"],
                    "eventUrl": f"https://polymarket.com/event/{ev['slug']}",
                }
                continue
            raw = {s: prices[s]["price"] for s in ("home", "away", "draw")}
            total = sum(raw.values())
            if total <= 0 or any(v == 0 and total >= 0.999 and sum(1 for x in raw.values() if x == 0) >= 2 for v in raw.values()):
                # Reject a settled 1/0/0 print that leaked in before kickoff.
                if abs(raw["home"] - 1) < 1e-9 or abs(raw["away"] - 1) < 1e-9 or abs(raw["draw"] - 1) < 1e-9:
                    if min(raw.values()) == 0 and max(raw.values()) >= 0.99:
                        m["expectation"] = {
                            "status": "missing",
                            "reason": "开赛前取到的价格呈已结算的 0/1，已丢弃，不当作赛前概率。",
                            "source": "polymarket",
                            "slug": ev["slug"],
                        }
                        continue
            norm = {s: raw[s] / total for s in raw}
            priced = max(prices[s]["timestamp"] for s in prices)
            m["expectation"] = {
                "status": "ok",
                "source": "polymarket",
                "sourceLabel": "Polymarket 开赛前最后一口价（价格历史 as_of 开球前 1 秒）",
                "slug": ev["slug"],
                "eventUrl": f"https://polymarket.com/event/{ev['slug']}",
                "description": ev["description"],
                "questions": ev["tokens"]["questions"],
                "pricedAt": datetime.fromtimestamp(priced, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "rawHome": raw["home"],
                "rawDraw": raw["draw"],
                "rawAway": raw["away"],
                "pHome": norm["home"],
                "pDraw": norm["draw"],
                "pAway": norm["away"],
                "scope": "regulation",
                "scopeNote": "胜平负市场价格按常规时间（含补时、不含加时和点球）结算；页面描述未单独改写时沿用这一足球三项盘惯例。",
                "titleHome": ev["home"],
                "titleAway": ev["away"],
                "venueAligned": bool(same_team(ev["home"], m["home"]["en"])),
            }
            if not m["expectation"]["venueAligned"]:
                m["expectation"]["venueNote"] = "Polymarket 标题里的主客顺序和 ESPN 不一致。胜、平、负概率已按队名重新对齐，没有对调。"
            # Align a manual kickoff if Polymarket start is close and more precise.
            if str(m["id"]).startswith("manual-") and ev["start"]:
                delta = abs((ev["start"] - parse_dt(m["kickoff"])).total_seconds())
                if delta > 60 and delta <= 3 * 3600:
                    m["kickoffNote"] = f"采集时采用的开球时间与 Polymarket startTime {ev['start'].strftime('%Y-%m-%dT%H:%M:%SZ')} 相差 {int(delta/60)} 分钟；价格查询使用采集开球时间。"


KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2"
KALSHI_SERIES_BY_SLUG = {
    "eng.1": "KXEPLGAME",
    "esp.1": "KXLALIGAGAME",
    "ita.1": "KXSERIEAGAME",
    "ger.1": "KXBUNDESLIGAGAME",
    "fra.1": "KXLIGUE1GAME",
    "uefa.champions": "KXUCLGAME",
    "uefa.europa": "KXUELGAME",
    "uefa.europa.conf": "KXUECLGAME",
    "eng.fa": "KXFACUPGAME",
    "eng.league_cup": "KXEFLCUPGAME",
    "esp.copa_del_rey": "KXCOPADELREYGAME",
    "ita.coppa_italia": "KXCOPPAITALIAGAME",
    "ger.dfb_pokal": "KXDFBPOKALGAME",
    "fra.coupe_de_france": "KXCOUPEDEFRANCEGAME",
    "uefa.super_cup": "KXUEFASCGAME",
    "ger.super_cup": "KXGERSCGAME",
    "esp.super_cup": "KXESPSUPERCUPGAME",
    "ita.super_cup": "KXITASUPERCUPGAME",
}

KALSHI_TEAM_ALIASES = {
    "arsenal": ["arsenal", "ars"],
    "manchester united": ["manchester united", "man united", "man utd", "mun"],
    "liverpool": ["liverpool", "liv"],
    "chelsea": ["chelsea", "che"],
    "manchester city": ["manchester city", "man city", "city", "mci"],
    "tottenham hotspur": ["tottenham", "spurs", "tot"],
    "real madrid": ["real madrid", "madrid", "rma"],
    "barcelona": ["barcelona", "barca", "bar"],
    "atletico madrid": ["atletico", "atletico madrid", "atm"],
    "juventus": ["juventus", "juv"],
    "ac milan": ["ac milan", "milan", "acm"],
    "inter milan": ["inter", "inter milan", "int"],
    "bayern munich": ["bayern", "bayern munich", "bmu"],
    "borussia dortmund": ["dortmund", "bvb"],
    "paris saint germain": ["paris saint germain", "psg", "paris"],
    "afc bournemouth": ["bournemouth", "bou"],
    "aston villa": ["aston villa", "villa", "avl"],
    "brentford": ["brentford", "bre"],
    "brighton hove albion": ["brighton", "brighton and hove albion", "bha"],
    "coventry city": ["coventry", "cov"],
    "crystal palace": ["crystal palace", "palace", "cry"],
    "everton": ["everton", "eve"],
    "fulham": ["fulham", "ful"],
    "hull city": ["hull", "hull city", "hul"],
    "ipswich town": ["ipswich", "ips"],
    "leeds united": ["leeds", "lee"],
    "newcastle united": ["newcastle", "new"],
    "nottingham forest": ["nottingham forest", "nottingham", "forest", "nfo"],
    "sunderland": ["sunderland", "sun"],
}


def kalshi_norm(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def kalshi_date_token(kickoff_iso: str) -> str:
    dt = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00"))
    return dt.strftime("%y%b%d").upper()


def kalshi_is_draw_label(label: str) -> bool:
    n = kalshi_norm(label)
    if n.startswith("reg time "):
        n = n[len("reg time "):]
    return n in ("tie", "draw") or n.endswith(" tie") or "tie is the result" in n


def kalshi_team_aliases(team_en: str) -> list[str]:
    key = kalshi_norm(team_en)
    if key in KALSHI_TEAM_ALIASES:
        return KALSHI_TEAM_ALIASES[key]
    for k, vals in KALSHI_TEAM_ALIASES.items():
        if kalshi_norm(k) == key:
            return vals
    return [key]


def kalshi_team_score(label: str, team_en: str) -> int:
    nlabel = kalshi_norm(label)
    if nlabel.startswith("reg time "):
        nlabel = nlabel[len("reg time "):]
    key = kalshi_norm(team_en)
    aliases = kalshi_team_aliases(team_en)
    if nlabel == key:
        return 10
    score = 0
    for a in aliases:
        na = kalshi_norm(a)
        if not na:
            continue
        if nlabel == na:
            return 8
        if na in nlabel or nlabel in na:
            score = max(score, 5)
    lt = set(nlabel.split())
    tt = set(key.split()) | {kalshi_norm(a) for a in aliases}
    overlap = lt & tt
    if overlap:
        score = max(score, 3 + len(overlap))
    return score


def kalshi_get_markets(event_ticker: str) -> tuple[list[dict], str]:
    data = http_json(f"{KALSHI_API}/markets?event_ticker={urllib.parse.quote(event_ticker)}&limit=20") or {}
    mkts = data.get("markets") or []
    if mkts:
        return mkts, "live"
    data = http_json(f"{KALSHI_API}/historical/markets?event_ticker={urllib.parse.quote(event_ticker)}&limit=20") or {}
    return data.get("markets") or [], "historical"


def kalshi_prekick_price(ticker: str, series: str, kick_ts: int, prefer_historical: bool) -> dict | None:
    kick_iso = datetime.fromtimestamp(kick_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    endpoints = ["/historical/trades", "/markets/trades"] if prefer_historical else ["/markets/trades", "/historical/trades"]
    for endpoint in endpoints:
        data = http_json(f"{KALSHI_API}{endpoint}?ticker={urllib.parse.quote(ticker)}&limit=200&max_ts={kick_ts}") or {}
        trades = data.get("trades") or []
        before = [t for t in trades if t.get("created_time", "") < kick_iso]
        if before:
            t = before[0]
            return {
                "price": float(t["yes_price_dollars"]),
                "pricedAt": t["created_time"],
                "kind": "trade",
                "tradeId": t.get("trade_id"),
            }
    hist = f"/historical/markets/{urllib.parse.quote(ticker)}/candlesticks"
    live = f"/series/{series}/markets/{urllib.parse.quote(ticker)}/candlesticks"
    paths = [hist, live] if prefer_historical else [live, hist]
    for path in paths:
        data = http_json(
            f"{KALSHI_API}{path}?start_ts={kick_ts - 6 * 3600}&end_ts={kick_ts}&period_interval=1"
        ) or {}
        sticks = [s for s in (data.get("candlesticks") or []) if int(s.get("end_period_ts") or 0) <= kick_ts]
        usable = []
        for s in sticks:
            price = s.get("price") or {}
            px = price.get("close") if price.get("close") is not None else price.get("close_dollars")
            if px is None:
                continue
            vol = float(s.get("volume") or s.get("volume_fp") or 0)
            usable.append((s, float(px), vol))
        if not usable:
            continue
        s, px, vol = usable[-1]
        kind = "candle_close"
        ask = s.get("yes_ask") or {}
        bid = s.get("yes_bid") or {}
        ask_c = ask.get("close") if ask.get("close") is not None else ask.get("close_dollars")
        bid_c = bid.get("close") if bid.get("close") is not None else bid.get("close_dollars")
        if vol <= 0 and ask_c is not None and bid_c is not None:
            px = (float(ask_c) + float(bid_c)) / 2.0
            kind = "midpoint"
        return {
            "price": float(px),
            "pricedAt": datetime.fromtimestamp(int(s["end_period_ts"]), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kind": kind,
            "candleEndTs": int(s["end_period_ts"]),
        }
    return None


def kalshi_find_event(match: dict, series: str, cache: dict) -> str | None:
    if series not in cache:
        events: list[dict] = []
        for status in ("settled", "open"):
            cursor = None
            while True:
                qs = {"series_ticker": series, "status": status, "limit": 200}
                if cursor:
                    qs["cursor"] = cursor
                data = http_json(f"{KALSHI_API}/events?{urllib.parse.urlencode(qs)}") or {}
                batch = data.get("events") or []
                events.extend(batch)
                cursor = data.get("cursor") or None
                if not cursor or not batch:
                    break
                time.sleep(0.1)
        cache[series] = events
    home = match["home"]["en"]
    away = match["away"]["en"]
    tok = kalshi_date_token(match["kickoff"])
    best = None
    best_score = -1
    for ev in cache[series]:
        ticker = str(ev.get("event_ticker") or "")
        blob = " ".join([str(ev.get("title") or ""), str(ev.get("sub_title") or ""), ticker])
        nblob = kalshi_norm(blob)
        score = 0
        if tok in ticker.upper():
            score += 5
        for side in (home, away):
            aliases = kalshi_team_aliases(side)
            for a in aliases:
                na = kalshi_norm(a)
                if na and na in nblob:
                    score += 2
                    break
        if score > best_score:
            best_score = score
            best = ticker
    if best_score >= 7:
        return best
    return None


def attach_kalshi_fallback(matches: list[dict]) -> None:
    """When Polymarket is missing, use Kalshi pre-kickoff three-way YES prices."""
    pending = [m for m in matches if m.get("expectation", {}).get("status") != "ok" and not str(m["id"]).startswith("manual-")]
    print("kalshi fallback candidates", len(pending))
    event_cache: dict[str, list] = {}
    ok = 0
    for i, m in enumerate(pending, 1):
        series = KALSHI_SERIES_BY_SLUG.get(m.get("competitionSlug") or "")
        if not series:
            m["expectation"] = {
                "status": "missing",
                "reason": "没有找到与这场比赛对应的 Polymarket 胜平负市场；该赛事也没有配置 Kalshi 系列代码。",
                "source": None,
            }
            continue
        event_ticker = kalshi_find_event(m, series, event_cache)
        if not event_ticker:
            m["expectation"] = {
                "status": "missing",
                "reason": "没有找到与这场比赛对应的 Polymarket 胜平负市场；Kalshi 也没有这场的赛前三项市场。",
                "source": None,
                "kalshiSeries": series,
            }
            continue
        mkts, src = kalshi_get_markets(event_ticker)
        home_m = draw_m = away_m = None
        hs = aws = -1
        for mk in mkts:
            label = mk.get("yes_sub_title") or mk.get("title") or ""
            if kalshi_is_draw_label(label):
                draw_m = mk
                continue
            h = kalshi_team_score(label, m["home"]["en"])
            a = kalshi_team_score(label, m["away"]["en"])
            if h > hs and h >= a:
                home_m, hs = mk, h
            if a > aws and a > h:
                away_m, aws = mk, a
        if not home_m or not draw_m or not away_m or hs < 3 or aws < 3:
            m["expectation"] = {
                "status": "missing",
                "reason": "没有找到与这场比赛对应的 Polymarket 胜平负市场；Kalshi 事件无法对齐主/平/客三个市场。",
                "source": None,
                "eventTicker": event_ticker,
            }
            continue
        kick_ts = int(datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00")).timestamp())
        prefer_hist = src == "historical"
        prices: dict[str, dict | None] = {}
        missing_leg = False
        for side, market in (("home", home_m), ("draw", draw_m), ("away", away_m)):
            px = kalshi_prekick_price(market["ticker"], series, kick_ts, prefer_hist)
            prices[side] = px
            if not px:
                missing_leg = True
        if missing_leg:
            m["expectation"] = {
                "status": "missing",
                "reason": "没有找到与这场比赛对应的 Polymarket 胜平负市场；Kalshi 也没有可用的赛前成交/K线价格。",
                "source": None,
                "eventTicker": event_ticker,
                "marketTickers": {"home": home_m["ticker"], "draw": draw_m["ticker"], "away": away_m["ticker"]},
            }
            continue
        raw_home = prices["home"]["price"]  # type: ignore[index]
        raw_draw = prices["draw"]["price"]  # type: ignore[index]
        raw_away = prices["away"]["price"]  # type: ignore[index]
        total = raw_home + raw_draw + raw_away
        if total <= 0:
            m["expectation"] = {
                "status": "missing",
                "reason": "Kalshi 赛前价格之和为 0，无法归一化。",
                "source": None,
                "eventTicker": event_ticker,
            }
            continue
        kinds = {prices[s]["kind"] for s in ("home", "draw", "away")}  # type: ignore[index]
        if kinds == {"trade"}:
            source_label = "Kalshi 赛前价格（开球前最后一笔成交）"
            price_kind = "trade"
        elif "midpoint" in kinds:
            source_label = "Kalshi 赛前价格（开球前买一卖一中间价）"
            price_kind = "midpoint"
        elif kinds == {"candle_close"}:
            source_label = "Kalshi 赛前价格（开球前最后一根 1 分钟 K 线收盘价）"
            price_kind = "candle_close"
        else:
            source_label = "Kalshi 赛前价格"
            price_kind = "+".join(sorted(kinds))
        m["expectation"] = {
            "status": "ok",
            "source": "kalshi",
            "sourceLabel": source_label,
            "provider": "Kalshi",
            "eventTicker": event_ticker,
            "seriesTicker": series,
            "eventUrl": f"https://kalshi.com/markets/{event_ticker.lower()}",
            "marketTickers": {"home": home_m["ticker"], "draw": draw_m["ticker"], "away": away_m["ticker"]},
            "marketLabels": {
                "home": home_m.get("yes_sub_title"),
                "draw": draw_m.get("yes_sub_title"),
                "away": away_m.get("yes_sub_title"),
            },
            "priceKind": price_kind,
            "pricedAt": max(prices[s]["pricedAt"] for s in ("home", "draw", "away")),  # type: ignore[index]
            "legPricedAt": {s: prices[s]["pricedAt"] for s in ("home", "draw", "away")},  # type: ignore[index]
            "rawHome": raw_home,
            "rawDraw": raw_draw,
            "rawAway": raw_away,
            "pHome": raw_home / total,
            "pDraw": raw_draw / total,
            "pAway": raw_away / total,
            "scope": "regulation",
            "scopeNote": "Kalshi 足球三项盘按常规时间（含补时、不含加时和点球）结算；胜平负 YES 价格已按三者之和归一化。",
        }
        ok += 1
        if i % 5 == 0 or i == len(pending):
            print("kalshi fallback", i, "/", len(pending), "matched", ok)
    print("kalshi fallback matched", ok, "unmatched", len(pending) - ok)



def american_implied(ml: float) -> float | None:
    ml = float(ml)
    if ml == 0:
        return None
    if ml < 0:
        return (-ml) / ((-ml) + 100.0)
    return 100.0 / (ml + 100.0)


def verify_premier_league(matches: list[dict]) -> dict:
    """Premier League table dated 6 December 2026, 14 matches for each of the 20 clubs.

    Later finished Premier League matches stay in the index. They must not fail
    this check, or a daily run would stop the first weekend after 6 December.
    """
    # Premier League table after matches played on 6 December 2026. Every club
    # had 14 league games. Wikipedia cites the Premier League; ESPN's table
    # shows the same 14-game records. The six clubs already tracked by the
    # previous index also match that day's Sky Sports table.
    expected = {
        "ARS": {"w": 9, "d": 4, "l": 1, "gf": 21, "ga": 11, "pts": 31},
        "MCI": {"w": 8, "d": 3, "l": 3, "gf": 27, "ga": 17, "pts": 27},
        "LIV": {"w": 7, "d": 4, "l": 3, "gf": 21, "ga": 15, "pts": 25},
        "BHA": {"w": 7, "d": 3, "l": 4, "gf": 26, "ga": 10, "pts": 24},
        "LEE": {"w": 6, "d": 5, "l": 3, "gf": 19, "ga": 12, "pts": 23},
        "BRE": {"w": 5, "d": 7, "l": 2, "gf": 26, "ga": 13, "pts": 22},
        "CHE": {"w": 7, "d": 1, "l": 6, "gf": 27, "ga": 24, "pts": 22},
        "BOU": {"w": 6, "d": 4, "l": 4, "gf": 20, "ga": 17, "pts": 22},
        "HUL": {"w": 5, "d": 6, "l": 3, "gf": 19, "ga": 14, "pts": 21},
        "TOT": {"w": 5, "d": 5, "l": 4, "gf": 16, "ga": 13, "pts": 20},
        "AVL": {"w": 4, "d": 7, "l": 3, "gf": 21, "ga": 23, "pts": 19},
        "NEW": {"w": 5, "d": 4, "l": 5, "gf": 18, "ga": 20, "pts": 19},
        "EVE": {"w": 4, "d": 6, "l": 4, "gf": 16, "ga": 19, "pts": 18},
        "COV": {"w": 5, "d": 0, "l": 9, "gf": 16, "ga": 27, "pts": 15},
        "NFO": {"w": 3, "d": 5, "l": 6, "gf": 13, "ga": 18, "pts": 14},
        "FUL": {"w": 2, "d": 7, "l": 5, "gf": 15, "ga": 18, "pts": 13},
        "IPS": {"w": 3, "d": 3, "l": 8, "gf": 18, "ga": 28, "pts": 12},
        "SUN": {"w": 3, "d": 3, "l": 8, "gf": 10, "ga": 21, "pts": 12},
        "MUN": {"w": 2, "d": 5, "l": 7, "gf": 18, "ga": 30, "pts": 11},
        "CRY": {"w": 2, "d": 2, "l": 10, "gf": 18, "ga": 35, "pts": 8},
    }
    actual = {k: {"w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0, "mp": 0} for k in expected}
    later_ids = []
    for m in matches:
        if m.get("competitionSlug") != "eng.1":
            continue
        kick = parse_dt(m.get("kickoff"))
        if kick is not None and kick >= PL_TABLE_BEFORE:
            later_ids.append(m["id"])
            continue
        for side, opp in (("home", "away"), ("away", "home")):
            code = m[side]["code"]
            if code not in actual:
                continue
            gf = m[side]["goals"]
            ga = m[opp]["goals"]
            actual[code]["mp"] += 1
            actual[code]["gf"] += gf
            actual[code]["ga"] += ga
            if gf > ga:
                actual[code]["w"] += 1
                actual[code]["pts"] += 3
            elif gf == ga:
                actual[code]["d"] += 1
                actual[code]["pts"] += 1
            else:
                actual[code]["l"] += 1
    ok = True
    for code, exp in expected.items():
        got = actual[code]
        if any(got[k] != exp[k] for k in ("w", "d", "l", "gf", "ga", "pts")) or got["mp"] != 14:
            ok = False
            print("PL BASELINE MISMATCH", code, got, exp)
    if later_ids:
        print("PL matches after the 6 Dec 2026 table", len(later_ids))
    return {
        "ok": ok,
        "actual": actual,
        "laterMatches": len(later_ids),
        "laterMatchIds": later_ids,
        "expectedSource": "https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League",
        "expectedSources": [
            "https://en.wikipedia.org/wiki/2026%E2%80%9327_Premier_League",
            "https://www.espn.co.uk/football/standings/_/league/eng.1",
            "https://www.skysports.com/football/manchester-united-vs-nottingham-forest/table/531496",
        ],
        "expectedAsOf": "2026-12-06",
        "note": (
            "Checksum is the Premier League table after matches played on 6 December 2026, "
            "for kickoffs before 2026-12-07T00:00:00Z. Wikipedia cites the Premier League "
            "and lists every club on 14 games; ESPN shows the same records. The previous "
            "index's six clubs also match that day's Sky Sports table. Later finished "
            "league matches stay in the index and do not fail this check."
        ),
    }


def lost_match_ids(previous: list[dict], fresh: list[dict]) -> list[str]:
    have = {m["id"] for m in fresh}
    return sorted(str(m["id"]) for m in previous if str(m["id"]) not in have)


def same_result(left: dict, right: dict) -> bool:
    for side in ("home", "away"):
        if left[side].get("goals") != right[side].get("goals"):
            return False
        if left[side].get("pens") != right[side].get("pens"):
            return False
    return True


def reuse_audited_matches(fresh: list[dict], previous: list[dict]) -> list[dict]:
    """Keep an already published match when the score is unchanged.

    Pre-match prices do not change after kickoff. Reusing them means a later
    Polymarket or Kalshi outage cannot wipe a good price. A changed score is
    kept from the new fetch, and a previously good price is copied onto it.
    """
    prev = {str(m["id"]): m for m in previous}
    out = []
    for match in fresh:
        old = prev.get(str(match["id"]))
        if old and same_result(old, match):
            out.append(old)
            continue
        if old and (old.get("expectation") or {}).get("status") == "ok":
            match["expectation"] = old["expectation"]
            if old.get("redsStatus") == "recorded" and match.get("redsStatus") != "recorded":
                for key in ("homeReds", "awayReds", "redsStatus", "redsNote"):
                    if key in old:
                        match[key] = old[key]
            print("score changed", match["id"], "keeping the previous pre-match price")
        out.append(match)
    return out


def borrow_donor_prices(matches: list[dict]) -> None:
    """Copy audited pre-match prices onto a fresh collection when the score is unchanged.

    PRICE_DONOR points at an older matches file. It is a one-off bridge for prices
    that were already checked, not a second source of scores. A missing file does
    nothing. Later runs keep prices through reuse_audited_matches.
    """
    raw = os.environ.get("PRICE_DONOR")
    if not raw:
        return
    path = Path(raw)
    if not path.exists():
        print("PRICE_DONOR missing", path)
        return
    try:
        donor = json.loads(path.read_text())
    except json.JSONDecodeError as err:
        print("PRICE_DONOR unreadable", err)
        return
    prev = {str(m["id"]): m for m in donor.get("matches") or []}
    borrowed = 0
    for match in matches:
        old = prev.get(str(match["id"]))
        if not old or not same_result(old, match):
            continue
        if (old.get("expectation") or {}).get("status") == "ok" and (match.get("expectation") or {}).get("status") != "ok":
            match["expectation"] = old["expectation"]
            borrowed += 1
        if old.get("redsStatus") == "recorded" and match.get("redsStatus") != "recorded":
            for key in ("homeReds", "awayReds", "redsStatus", "redsNote"):
                if key in old:
                    match[key] = old[key]
    print("borrowed pre-match prices", borrowed)


def load_previous() -> dict | None:
    if not OUT.exists() or OUT.stat().st_size == 0:
        return None
    try:
        data = json.loads(OUT.read_text())
    except json.JSONDecodeError as err:
        print("REFUSING TO PUBLISH, existing data/matches.json is unreadable:", err)
        raise SystemExit(3) from err
    matches = data.get("matches")
    if not isinstance(matches, list) or not matches:
        print("REFUSING TO PUBLISH, existing data/matches.json has no matches")
        raise SystemExit(3)
    return data


def write_matches(payload: dict) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(text)
    tmp.replace(OUT)


def refuse(reason: str) -> None:
    print("REFUSING TO PUBLISH", reason)
    raise SystemExit(3)


def main() -> None:
    moment = refresh_cutoff()
    meta = cutoff_metadata(moment)
    print("cutoff", meta["cutoffAt"], "Asia/Shanghai", meta["asOfTime"])
    previous = load_previous()
    previous_matches = (previous or {}).get("matches") or []
    matches, schedule_failures = collect_espn()
    matches = add_manual(matches)
    missing = lost_match_ids(previous_matches, matches)
    if not matches:
        refuse("the new collection is empty")
    if missing:
        print("matches missing from the new collection", len(missing))
        for mid in missing[:30]:
            print(" ", mid)
        if schedule_failures:
            print("ESPN schedule requests failed", len(schedule_failures))
            for url in schedule_failures[:20]:
                print(" ", url)
        refuse("the new collection dropped matches from the last good dataset")
    if schedule_failures:
        print("WARNING: some ESPN schedule requests failed, but every previous match is still present")
        for url in schedule_failures[:20]:
            print(" ", url)
    prev_ids = {str(m["id"]) for m in previous_matches}
    new_matches = [m for m in matches if str(m["id"]) not in prev_ids]
    print("new finished matches", len(new_matches))
    for match in new_matches:
        print(
            " ",
            match["kickoff"],
            match["competitionZh"],
            match["home"]["zh"],
            match["home"]["goals"],
            match["away"]["goals"],
            match["away"]["zh"],
            match.get("statusName"),
        )
    matches = reuse_audited_matches(matches, previous_matches)
    matches.sort(key=lambda m: (m["kickoff"], m["id"]))
    borrow_donor_prices(matches)
    attach_prices(matches)
    attach_kalshi_fallback(matches)
    check = verify_premier_league(matches)
    print("PL checksum", "OK" if check["ok"] else "FAILED")
    if not check["ok"]:
        print("REFUSING TO PUBLISH, Premier League baseline no longer matches the 6 Dec 2026 table")
        raise SystemExit(2)
    reds_missing = [m["id"] for m in matches if m["redsStatus"] != "recorded"]
    exp_missing = [m["id"] for m in matches if m.get("expectation", {}).get("status") != "ok"]
    by_comp = {}
    by_source = {}
    for m in matches:
        by_comp[m["competitionZh"]] = by_comp.get(m["competitionZh"], 0) + 1
        exp = m.get("expectation") or {}
        if exp.get("status") == "ok":
            src = exp.get("source") or "other"
            by_source[src] = by_source.get(src, 0) + 1
    payload = {
        "season": "2026-27",
        "asOf": meta["asOf"],
        "asOfTime": meta["asOfTime"],
        "timezone": meta["timezone"],
        "cutoffAt": meta["cutoffAt"],
        "cutoff": meta["cutoff"],
        "collectedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "teams": [{"id": k, **v} for k, v in TEAMS.items()],
        "rulesNotes": [
            "pe index constituents are the 20 Premier League clubs of 2026-27. Friendlies are excluded. Domestic league, domestic cups (including the Community Shield) and UEFA competitions are included.",
            "Penalty shootout goals are not counted. Extra-time goals are counted in the performance index.",
            "Knockout advance/eliminate points apply only to domestic cups that still have a later round. Super-cup finals and the UEFA league phase do not.",
            "Season-end awards are implemented in scripts/compute_indices.py and are not applied in this snapshot.",
            "Red cards left null were not on the source event list. They are not treated as zero.",
            "Expectation prices are Polymarket pre-kickoff prints when a market exists. Otherwise Kalshi pre-kickoff three-way YES prices normalized by their sum. Otherwise missing, and the expectation index does not move.",
            "Only full-time matches kicked off before the collection cutoff are included. Live and unplayed matches are excluded.",
            "The equal-weight basket divisor is 20. A future constituent change uses Divisor_new = Divisor_old × MV_after / MV_before.",
        ],
        "verification": check,
        "summary": {
            "matches": len(matches),
            "byCompetition": by_comp,
            "redsMissing": len(reds_missing),
            "expectationMissing": len(exp_missing),
            "expectationBySource": by_source,
        },
        "matches": matches,
    }
    write_matches(payload)
    print("wrote", OUT, "matches", len(matches))


if __name__ == "__main__":
    main()
