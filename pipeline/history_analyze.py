"""2014-2026 F1 records analysis from the Jolpica cache written by history_collect.py.
Usage: python -I history_analyze.py <jolpica_cache> <out_dir> [first_year] [last_year]
Writes h_seasons.json, h_teams.json, h_circuits.json ({rows, meta}) and _jolpica_poles.json (read by analyze.py).
"""
import sys, os, json, hashlib, statistics as st
sys.stdout.reconfigure(encoding="utf-8")
CACHE, OUT = sys.argv[1], sys.argv[2]
Y0 = int(sys.argv[3]) if len(sys.argv) > 3 else 2014
Y1 = int(sys.argv[4]) if len(sys.argv) > 4 else 2026
BASE = "https://api.jolpi.ca/ergast/f1/"
os.makedirs(OUT, exist_ok=True)

ERA = [(1998, 2005, "V10 시대"), (2006, 2008, "V8 1기"), (2009, 2013, "V8 2기"),(2014, 2016, "하이브리드 1기"), (2017, 2021, "넓은 차·고다운포스"), (2022, 2025, "그라운드 이펙트"), (2026, 2099, "2026 새 규정")]
# constructorId -> lineage label (same factory/entry under different names)
LINE = {"toro_rosso": "Racing Bulls", "alphatauri": "Racing Bulls", "rb": "Racing Bulls",
        "force_india": "Aston Martin", "racing_point": "Aston Martin", "aston_martin": "Aston Martin",
        "sauber": "Audi", "alfa": "Audi", "audi": "Audi", "bmw_sauber": "Audi", "lotus_f1": "Alpine", "renault": "Alpine", "alpine": "Alpine",
        "lotus_racing": "Caterham", "team_lotus": "Caterham", "virgin": "Manor", "hrt": "HRT", "toyota": "Toyota",
        "brawn": "Mercedes", "honda": "Mercedes", "bar": "Mercedes", "benetton": "Alpine", "jordan": "Aston Martin",
        "mf1": "Aston Martin", "spyker_mf1": "Aston Martin", "spyker": "Aston Martin", "stewart": "Red Bull", "jaguar": "Red Bull",
        "minardi": "Racing Bulls", "super_aguri": "Super Aguri", "prost": "Prost", "arrows": "Arrows", "tyrrell": "Tyrrell",
        "marussia": "Manor", "manor": "Manor", "caterham": "Caterham", "haas": "Haas", "williams": "Williams",
        "mclaren": "McLaren", "ferrari": "Ferrari", "mercedes": "Mercedes", "red_bull": "Red Bull", "cadillac": "Cadillac"}
COLOUR = {"Mercedes": "#27F4D2", "Ferrari": "#E8002D", "Red Bull": "#3671C6", "McLaren": "#FF8000", "Racing Bulls": "#6692FF",
          "Aston Martin": "#229971", "Audi": "#52E252", "Alpine": "#0093CC", "Haas": "#B6BABD", "Williams": "#64C4FF",
          "Cadillac": "#9EA2A6", "Manor": "#6E0000", "Caterham": "#005030"}
KO = {"albert_park": "호주 · 앨버트 파크", "shanghai": "중국 · 상하이", "suzuka": "일본 · 스즈카", "miami": "마이애미",
      "villeneuve": "캐나다 · 몬트리올", "monaco": "모나코", "catalunya": "바르셀로나-카탈루냐", "red_bull_ring": "오스트리아 · 레드불 링",
      "silverstone": "영국 · 실버스톤", "spa": "벨기에 · 스파", "hungaroring": "헝가리 · 헝가로링", "zandvoort": "네덜란드 · 잔드보르트",
      "monza": "이탈리아 · 몬차", "madring": "스페인 · 마드링(마드리드)", "baku": "아제르바이잔 · 바쿠", "sepang": "말레이시아 · 세팡",
      "marina_bay": "싱가포르 · 마리나 베이", "americas": "미국 · COTA", "rodriguez": "멕시코시티", "interlagos": "브라질 · 인테를라고스",
      "bahrain": "바레인 · 사키르", "jeddah": "사우디 · 제다", "vegas": "라스베이거스", "losail": "카타르 · 루사일",
      "yas_marina": "아부다비 · 야스 마리나", "imola": "이탈리아 · 이몰라", "sochi": "러시아 · 소치", "hockenheimring": "독일 · 호켄하임",
      "nurburgring": "독일 · 뉘르부르크링", "ricard": "프랑스 · 폴 리카르", "portimao": "포르투갈 · 포르티망", "istanbul": "튀르키예 · 이스탄불",
      "mugello": "이탈리아 · 무겔로", "valencia": "유럽 · 발렌시아", "yeongam": "한국 · 영암", "buddh": "인도 · 부드",
      "magny_cours": "프랑스 · 마니쿠르", "indianapolis": "미국 · 인디애나폴리스", "fuji": "일본 · 후지", "a1_ring": "오스트리아 · A1 링",
      "galvez": "아르헨티나 · 부에노스아이레스"}
# layout changes big enough to move lap times: a lap is comparable only with laps run on the same layout
LAYOUT_CHANGE = {"albert_park": [2022], "catalunya": [2007, 2021, 2023], "marina_bay": [2013, 2015, 2023], "yas_marina": [2021],
                 "silverstone": [2010], "hockenheimring": [2002], "nurburgring": [2002], "hungaroring": [2003], "spa": [2007],
                 "magny_cours": [2003], "monza": [2000], "suzuka": [2003]}
FUEL_Q = {2003, 2004, 2005}  # every qualifying lap was run with race fuel: slower than a low-fuel lap, kept out of pace figures
LAYOUT_SKIP = {("bahrain", 2010)}  # the one-off 6.3 km endurance layout


def same_layout(cid, a, b):
    lo, hi = min(a, b), max(a, b)
    return (cid, a) not in LAYOUT_SKIP and (cid, b) not in LAYOUT_SKIP and \
        not any(lo < c <= hi for c in LAYOUT_CHANGE.get(cid, []))


def load(path):
    p = os.path.join(CACHE, hashlib.md5((BASE + path).encode()).hexdigest() + ".json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def paged(path):
    first = load(f"{path}.json?limit=100&offset=0")
    if not first:
        return []
    out = [first]
    for off in range(100, int(first["total"]), 100):
        d = load(f"{path}.json?limit=100&offset={off}")
        if d:
            out.append(d)
    return out


def secs(t):
    if not t:
        return None
    try:
        parts = t.split(":")
        return float(parts[-1]) + (60 * float(parts[-2]) if len(parts) > 1 else 0) + (3600 * float(parts[-3]) if len(parts) > 2 else 0)
    except ValueError:
        return None


def fmt(s):
    return f"{int(s // 60)}:{s % 60:06.3f}" if s else None


def merge(pages, key):
    """Races split across pages -> {round: race dict with the full `key` list}."""
    races = {}
    for pg in pages:
        for r in pg["RaceTable"]["Races"]:
            rr = races.setdefault(int(r["round"]), {**{k: v for k, v in r.items() if k != key}, key: []})
            rr[key].extend(r.get(key, []))
    return races


def era(y):
    return next(lbl for a, b, lbl in ERA if a <= y <= b)


def med(v):
    v = [x for x in v if x is not None]
    return st.median(v) if v else None


# big rule changes: year -> what changed (before = the last season of the old rules)
RULES = {
    2006: dict(name="V10 → V8 엔진", weight=(600, 605),
               summary="3.0리터 V10 엔진을 금지하고 2.4리터 V8로 바꿔 출력을 약 20% 줄인 규정입니다. 예선도 지금과 같은 3단계 녹아웃 방식으로 바뀌었습니다.",
               items=["엔진: 3.0L V10(약 900마력) → 2.4L V8(약 750마력)",
                      "예선: 1랩 단판(레이스 연료 탑재) → Q1·Q2·Q3 녹아웃 방식",
                      "2005년에 금지됐던 경기 중 타이어 교체 다시 허용"],
               note="2005년 예선과 2006년 Q3는 레이스 연료를 싣고 달렸기 때문에 직전·직후 폴 기록 비교는 대략적인 값입니다."),
    2009: dict(name="슬릭 타이어·새 에어로·KERS", weight=(605, 605),
               summary="추월을 늘리려고 다운포스를 크게 줄이고, 홈 파인 타이어 대신 슬릭 타이어를 다시 쓰고, 에너지 회수 장치(KERS)를 처음 허용한 규정입니다.",
               items=["홈 파인 타이어 → 슬릭 타이어 복귀",
                      "앞날개는 넓고 낮게(폭 1400 → 1800mm), 뒷날개는 좁고 높게, 차체의 작은 날개들 금지 → 다운포스 약 절반",
                      "KERS(제동 에너지를 모아 순간 출력 60kW를 더하는 장치) 첫 도입",
                      "2010년부터 경기 중 재급유 금지"],
               note="2008·2009년 Q3는 레이스 연료를 싣고 달렸기 때문에 직전·직후 폴 기록 비교는 대략적인 값입니다."),
    2014: dict(name="하이브리드 터보 시대 개막", weight=(642, 691),
               summary="자연흡기 V8 엔진이 사라지고 1.6리터 V6 터보에 전기 모터 두 개를 단 하이브리드 파워유닛이 들어왔습니다.",
               items=["엔진: 2.4L V8 자연흡기 → 1.6L V6 터보 하이브리드(MGU-K·MGU-H)",
                      "전기 모터(MGU-K) 출력 약 60kW → 120kW, 배기열 회수 장치(MGU-H) 새로 추가",
                      "레이스 연료 100kg 제한, 시간당 연료 흐름 100kg/h 제한",
                      "앞날개 폭 1800 → 1650mm, 빔 윙 금지, 배기로 디퓨저를 불던 방식 차단",
                      "코 높이를 낮춤(안전 규정)"]),
    2017: dict(name="넓은 차·넓은 타이어", weight=(702, 728),
               summary="차와 타이어를 크게 넓혀 다운포스(차를 누르는 공기 힘)와 접지력을 키운 규정입니다.",
               items=["차 폭 1800 → 2000mm",
                      "타이어 폭 약 25% 증가(앞 245 → 305mm, 뒤 325 → 405mm)",
                      "앞날개 폭 1650 → 1800mm, 뒷날개는 더 낮고 넓게, 디퓨저 확대",
                      "목표: 2015년보다 한 바퀴 약 5초 빠르게"]),
    2022: dict(name="그라운드 이펙트 부활", weight=(752, 798),
               summary="차 바닥 아래 터널로 다운포스를 만들어, 앞차를 따라갈 때 다운포스 손실을 줄인 규정입니다.",
               items=["바닥 아래 벤투리 터널로 다운포스 생성(그라운드 이펙트)",
                      "휠 13인치 → 18인치, 낮은 프로필 타이어",
                      "날개 모양을 단순하게 만들어 뒤따르는 차의 다운포스 손실 감소",
                      "연료에 바이오 에탄올 10% 섞은 E10 사용"]),
    2026: dict(name="새 파워유닛·액티브 에어로", weight=(800, 768),
               summary="전기 출력을 크게 늘리고, 날개 각도를 바꾸는 액티브 에어로를 도입하면서 차를 작고 가볍게 만든 규정입니다.",
               items=["전기 모터(MGU-K) 120kW → 350kW, MGU-H 폐지, 엔진·전기 출력 비율 약 50:50",
                      "100% 지속가능 연료",
                      "액티브 에어로(직선에서 날개를 눕혀 공기저항 감소) 도입, DRS 폐지",
                      "휠베이스 3600 → 3400mm, 차 폭 2000 → 1900mm, 타이어 폭 축소"]),
}


def rule_changes(seasons, circs, teams):
    sea = {s["season"]: s for s in seasons}
    first = {}
    for c in sorted(circs, key=lambda c: (c["season"], c["round"])):
        first.setdefault((c["season"], c["cid"]), c)
    regs, regcirc = [], []
    for Y, R in sorted(RULES.items()):
        B = Y - 1
        if B not in sea or Y not in sea:
            continue
        rows = []
        for (yy, cid), a in first.items():
            b = first.get((B, cid))
            if yy != Y or not b:
                continue
            row = dict(key=f"{Y}|{cid}", year=Y, cid=cid, name_ko=a["name_ko"],
                       pole_before=b["pole"], pole_after=a["pole"], pole_before_txt=b["pole_txt"], pole_after_txt=a["pole_txt"],
                       fl_before=b["fl_time"], fl_after=a["fl_time"], fl_before_txt=b["fl_txt"], fl_after_txt=a["fl_txt"])
            row["pole_diff"] = round(a["pole"] - b["pole"], 3) if a["pole"] and b["pole"] else None
            row["pole_pct"] = round((a["pole"] / b["pole"] - 1) * 100, 2) if a["pole"] and b["pole"] else None
            row["fl_diff"] = round(a["fl_time"] - b["fl_time"], 3) if a["fl_time"] and b["fl_time"] else None
            row["fl_pct"] = round((a["fl_time"] / b["fl_time"] - 1) * 100, 2) if a["fl_time"] and b["fl_time"] else None
            rows.append(row)
        m = med([r["pole_pct"] for r in rows])
        for r in rows:  # a rain-hit qualifying in either year sits far from the field: flag it, keep it out of the medians
            r["wet"] = bool(m is not None and r["pole_pct"] is not None and abs(r["pole_pct"] - m) > 4)
        dry = [r for r in rows if not r["wet"]]

        def cons_wins(y):  # the champion team under its name of that season (Brawn, not its later lineage)
            name = sea[y]["cons_champion_name"]
            return sum(t["wins"] for t in teams if t["season"] == y and t["team"] == name)

        rnd = lambda v, n=2: round(v, n) if v is not None else None
        regs.append(dict(year=Y, before=B, name=R["name"], summary=R["summary"],
                         **{f"item{i + 1}": (R["items"][i] if i < len(R["items"]) else None) for i in range(5)},
                         weight_before=R["weight"][0], weight_after=R["weight"][1],
                         n=len(rows), n_wet=len(rows) - len(dry),
                         pole_pct=rnd(med([r["pole_pct"] for r in dry])), pole_s=rnd(med([r["pole_diff"] for r in dry]), 3),
                         fl_pct=rnd(med([r["fl_pct"] for r in dry if r["fl_pct"] is not None])),
                         fl_s=rnd(med([r["fl_diff"] for r in dry if r["fl_diff"] is not None]), 3),
                         cons_before=sea[B]["cons_champion_name"], cons_after=sea[Y]["cons_champion_name"],
                         cons_wins_before=cons_wins(B), cons_wins_after=cons_wins(Y),
                         champ_before=sea[B]["champion"], champ_after=sea[Y]["champion"],
                         gains_before=sea[B]["gains_per_race"], gains_after=sea[Y]["gains_per_race"],
                         stops_before=sea[B]["stops_per_car"], stops_after=sea[Y]["stops_per_car"],
                         races_after=sea[Y]["races"], complete_after=sea[Y]["complete"], note=R.get("note")))
        regcirc += rows
    return regs, regcirc


def era_span(y, last):
    a, b, lbl = next(e for e in ERA if e[0] <= y <= e[1])
    return a, min(b, last), lbl


def era_changes(seasons, circs, regs):
    """Whole-era view of each rule change: the old rules' era against the new rules' era.
    Pace = each season's fastest qualifying lap (any part) against the last season of the old rules, over circuits held
    in both seasons on the same layout; median, with circuits more than 4% off that median (rain) left out.
    Adds ep_* (old era) and en_* (new era) summaries to each regs row; returns the per-season trend and per-circuit era bests."""
    from collections import Counter
    sea = {s["season"]: s for s in seasons}
    last = max(sea)
    first = {}
    for c in sorted(circs, key=lambda c: (c["season"], c["round"])):
        first.setdefault((c["season"], c["cid"]), c)
    rnd = lambda v, n=2: round(v, n) if v is not None else None
    mean = lambda v: st.mean(v) if v else None
    trend, eracirc, catch = [], [], []
    for r in regs:
        Y, B = r["year"], r["year"] - 1
        pa, pb, plbl = era_span(B, last)
        na, nb, nlbl = era_span(Y, last)
        years = [y for y in range(pa, nb + 1) if y in sea]

        def compare(R0, f):  # season -> (median % vs R0, circuits used, circuits left out as rain-hit)
            res = {}
            for y in years:
                pairs = [(c[f] / first[(R0, cid)][f] - 1) * 100 for (yy, cid), c in first.items()
                         if yy == y and c.get(f) and (R0, cid) in first and first[(R0, cid)].get(f) and same_layout(cid, y, R0)]
                m = med(pairs)
                dry = [p for p in pairs if abs(p - m) <= 4] if m is not None else []
                res[y] = (rnd(med(dry)), len(dry), len(pairs) - len(dry))
            return res

        # qualifying pace against the last old-rules season run on low fuel (2006 -> 2002); where qualifying times are
        # too sparse (the API has few before 2003) the whole comparison uses the race's fastest lap against season B
        R0 = max((y for y in range(pa, B + 1) if y in sea and y not in FUEL_Q), default=B)
        q = compare(R0, "q_best")
        metric = "q" if all(q[y][1] >= 4 for y in years if y not in FUEL_Q and y != R0) else "fl"
        if metric == "fl":
            R0 = B
            q = {y: (None, 0, 0) for y in years}
        fl = compare(R0, "fl_est")
        r["ref"], r["pace_metric"] = R0, metric
        pace = {}
        for y in years:
            v = q[y][0] if metric == "q" else fl[y][0]
            if not (metric == "q" and y in FUEL_Q):
                pace[y] = v
            s = sea[y]
            trend.append(dict(key=f"{Y}|{y}", reg=Y, season=y, side="prev" if y <= B else "next", era=plbl if y <= B else nlbl,
                              q_pct=q[y][0] if q[y][1] >= 4 else None, q_n=q[y][1], q_wet=q[y][2],
                              fl_pct=fl[y][0] if fl[y][1] >= 4 else None, fl_n=fl[y][1], fl_wet=fl[y][2],
                              fuel=metric == "q" and y in FUEL_Q, fl_est=y < 2004,
                              races=s["races"], champion=s["champion"], cons_champion=s["cons_champion_name"], complete=s["complete"]))

        def side(a, b, lbl):
            ys = [y for y in range(a, b + 1) if y in sea]
            ss = [sea[y] for y in ys]
            cc = [c for c in circs if a <= c["season"] <= b]
            wins = Counter(c["winner_team_name"] for c in cc if c.get("winner_team_name"))
            poles = Counter(c["pole_team_name"] for c in cc if c.get("pole_team_name"))
            top, topn = wins.most_common(1)[0] if wins else (None, 0)
            ptop, ptopn = poles.most_common(1)[0] if poles else (None, 0)
            done = [s for s in ss if s["complete"]]
            pv = [pace[y] for y in ys if pace.get(y) is not None]
            best = min((y for y in ys if pace.get(y) is not None), key=lambda y: pace[y], default=None)
            return dict(y0=a, y1=b, label=lbl, seasons=len(ys), races=len(cc), complete=len(done) == len(ss),
                        pace_avg=rnd(mean(pv)), best_year=best, best_pct=pace.get(best),
                        top_team=top, top_wins=topn, top_share=rnd(topn / len(cc) * 100, 0) if cc else None,
                        pole_team=ptop, pole_n=ptopn,
                        winners=len({c["winner"] for c in cc if c.get("winner")}), win_teams=len(wins),
                        cons_titles=", ".join(f"{k} {v}회" for k, v in Counter(s["cons_champion_name"] for s in done).most_common()),
                        drv_titles=", ".join(f"{k} {v}회" for k, v in Counter(s["champion"] for s in done).most_common()),
                        gains=rnd(mean([s["gains_per_race"] for s in ss if s["gains_per_race"] is not None]), 1),
                        stops=rnd(mean([s["stops_per_car"] for s in ss if s["stops_per_car"] is not None])),
                        dnf=rnd(mean([s["dnf_pct"] for s in ss]), 1))

        for pre, (a, b, lbl) in (("ep_", (pa, pb, plbl)), ("en_", (na, nb, nlbl))):
            for k, v in side(a, b, lbl).items():
                r[pre + k] = v
        # per circuit: each era's record (fastest qualifying lap, or race lap when that is the measure), on one shared layout
        F, Ft, Fd, Fm = ("q_best", "q_best_txt", "q_best_driver", "q_best_team") if metric == "q" else ("fl_est", "fl_est_txt", "fl_driver", "fl_team")
        segs = {}
        for (y, cid), c in first.items():
            if pa <= y <= nb and c.get(F) and (cid, y) not in LAYOUT_SKIP and not (metric == "q" and y in FUEL_Q):
                segs.setdefault((cid, sum(1 for ch in LAYOUT_CHANGE.get(cid, []) if ch <= y)), []).append(c)
        pick = {}
        for (cid, _), cs in segs.items():
            P, N = [c for c in cs if c["season"] <= B], [c for c in cs if c["season"] >= Y]
            if P and N:
                score = (min(len(P), len(N)), len(P) + len(N))
                if cid not in pick or score > pick[cid][0]:
                    pick[cid] = (score, P, N)
        for cid, (_, P, N) in pick.items():
            p, n = min(P, key=lambda c: c[F]), min(N, key=lambda c: c[F])
            eracirc.append(dict(key=f"{Y}|{cid}", reg=Y, cid=cid, name_ko=n["name_ko"], metric=metric,
                                prev_best=p[F], prev_txt=p[Ft], prev_year=p["season"], prev_driver=p[Fd], prev_team=p[Fm], prev_n=len(P),
                                next_best=n[F], next_txt=n[Ft], next_year=n["season"], next_driver=n[Fd], next_team=n[Fm], next_n=len(N),
                                diff=rnd(n[F] - p[F], 3), pct=rnd((n[F] / p[F] - 1) * 100)))
        # catch-up: each new-rules season, circuit by circuit, against the old era's record on the same layout
        for y in range(na, nb + 1):
            if y not in sea or (metric == "q" and y in FUEL_Q):
                continue
            rows = []
            for (yy, cid), c in first.items():
                if yy != y or not c.get(F) or (cid, y) in LAYOUT_SKIP:
                    continue
                P = [o for o in segs.get((cid, sum(1 for ch in LAYOUT_CHANGE.get(cid, []) if ch <= y)), []) if o["season"] <= B]
                if not P:
                    continue
                p = min(P, key=lambda o: o[F])
                rows.append(dict(key=f"{Y}|{y}|{cid}", reg=Y, season=y, cid=cid, name_ko=c["name_ko"], metric=metric,
                                 gap_pct=rnd((c[F] / p[F] - 1) * 100), gap_s=rnd(c[F] - p[F], 3),
                                 val_txt=c[Ft], driver=c[Fd], team=c[Fm],
                                 rec_txt=p[Ft], rec_year=p["season"], rec_driver=p[Fd], rec_team=p[Fm]))
            m = med([x["gap_pct"] for x in rows])
            for x in rows:  # rain in that season's session: far from the season's median gap
                x["wet"] = bool(m is not None and abs(x["gap_pct"] - m) > 4)
            catch += rows
    return trend, eracirc, catch


def season_done(y, res):
    """True once the last round on the season's calendar has a result."""
    cal = load(f"{y}.json?limit=100")
    races = (cal or {}).get("RaceTable", {}).get("Races", [])
    last = max((int(r["round"]) for r in races), default=0)
    return bool(last) and last in {int(k) for k in res}


def main():
    seasons, teams, circs, poles, drivers = [], [], [], [], []
    # earlier seasons (from the first era in ERA) only feed the rule-change comparisons; the outputs keep Y0 onward
    first_year = next((y for y in range(ERA[0][0], Y0) if load(f"{y}/results.json?limit=100&offset=0")), Y0)
    for y in range(first_year, Y1 + 1):
        q = merge(paged(f"{y}/qualifying"), "QualifyingResults")
        res = merge(paged(f"{y}/results"), "Results")
        if not res:
            continue
        ds = load(f"{y}/driverstandings.json?limit=100")
        cs = load(f"{y}/constructorstandings.json?limit=100")
        dsl = (ds or {}).get("StandingsTable", {}).get("StandingsLists", [{}])
        csl = (cs or {}).get("StandingsTable", {}).get("StandingsLists", [{}])
        dst = dsl[0].get("DriverStandings", []) if dsl else []
        cst = csl[0].get("ConstructorStandings", []) if csl else []
        # a team thrown out of the championship has no position (McLaren 2007): no rank, points as listed
        cpos = {c["Constructor"]["constructorId"]: (int(c["position"]) if c.get("position") else None, float(c["points"])) for c in cst}
        tstat, dstat = {}, {}

        def D(r):
            d = r["Driver"]
            return dstat.setdefault(d["driverId"], dict(wins=0, poles=0, podiums=0, lines=[], names=[]))

        def T(cid, name):
            return tstat.setdefault(cid, dict(name=name, wins=0, poles=0, podiums=0, gaps=[], gains=[], starts=0, dnf=0, stops=[], stop_t=[]))

        for rnd, race in sorted(res.items()):
            cid = race["Circuit"]["circuitId"]
            rs = race["Results"]
            win = next((r for r in rs if r["position"] == "1"), None)
            qr = q.get(rnd, {}).get("QualifyingResults", [])
            p1 = next((r for r in qr if r["position"] == "1"), None)
            pole = secs(p1.get("Q3") or p1.get("Q2") or p1.get("Q1")) if p1 else None
            best_q, q_top = {}, None
            for r in qr:
                t = min([x for x in (secs(r.get("Q1")), secs(r.get("Q2")), secs(r.get("Q3"))) if x] or [None]) if any(r.get(k) for k in ("Q1", "Q2", "Q3")) else None
                c = r["Constructor"]["constructorId"]
                if t and (c not in best_q or t < best_q[c]):
                    best_q[c] = t
                if t and (q_top is None or t < q_top[0]):  # fastest lap of any qualifying part (2009 Q3 was run on race fuel)
                    q_top = (t, r["Driver"].get("code"), r["Constructor"]["name"])
            fastest_q = min(best_q.values()) if best_q else None
            for c, t in best_q.items():
                T(c, None)["gaps"].append((t / fastest_q - 1) * 100)
            gains, fl, fl_who = [], None, (None, None)
            for r in rs:
                c = r["Constructor"]["constructorId"]
                ts = T(c, r["Constructor"]["name"]); ts["name"] = r["Constructor"]["name"]; ts["starts"] += 1
                pos_txt, grid = r.get("positionText", ""), int(r.get("grid") or 0)
                classified = pos_txt.isdigit()
                dd = D(r)
                ln = LINE.get(c, r["Constructor"]["name"])
                if ln not in dd["lines"]:
                    dd["lines"].append(ln)
                if r["Constructor"]["name"] not in dd["names"]:
                    dd["names"].append(r["Constructor"]["name"])
                if not classified:
                    ts["dnf"] += 1
                if r["position"] == "1":
                    ts["wins"] += 1; dd["wins"] += 1
                if classified and int(r["position"]) <= 3:
                    ts["podiums"] += 1; dd["podiums"] += 1
                if classified and grid > 0:
                    g = grid - int(r["position"]); gains.append(g); ts["gains"].append(g)
                f = r.get("FastestLap")
                if f and f.get("rank") == "1":
                    fl = f
                    fl_who = (r["Driver"].get("code"), r["Constructor"]["name"])
            if p1:
                T(p1["Constructor"]["constructorId"], p1["Constructor"]["name"])["poles"] += 1
                D(p1)["poles"] += 1
            pits = merge(paged(f"{y}/{rnd}/pitstops"), "PitStops").get(rnd, {}).get("PitStops", [])
            durs = [d for d in (secs(p.get("duration")) for p in pits) if d and d < 60]  # >60 s = repairs / red-flag stops
            drv_team = {r["Driver"]["driverId"]: r["Constructor"]["constructorId"] for r in rs}
            per_drv = {}
            for p in pits:
                per_drv[p["driverId"]] = per_drv.get(p["driverId"], 0) + 1
                d = secs(p.get("duration"))
                if d and d < 60 and drv_team.get(p["driverId"]):
                    T(drv_team[p["driverId"]], None)["stop_t"].append(d)
            finishers = [r["Driver"]["driverId"] for r in rs if r.get("positionText", "").isdigit()]
            stops_per_car = (sum(per_drv.get(d, 0) for d in finishers) / len(finishers)) if finishers and pits else None
            fl_t = secs(fl["Time"]["time"]) if fl and fl.get("Time") else None
            # before 2004 the results carry no fastest lap: take the fastest lap of the top three finishers (collect_laps.py)
            fl_est, fl_src = (fl_t, "official") if fl_t else (None, None)
            if not fl_t and y < 2004:
                for r in rs:
                    if r.get("position") not in ("1", "2", "3"):
                        continue
                    d = load(f"{y}/{rnd}/drivers/{r['Driver']['driverId']}/laps.json?limit=100") or {}
                    for rc in d.get("RaceTable", {}).get("Races", []):
                        for lp in rc.get("Laps", []):
                            for tm in lp.get("Timings", []):
                                lt = secs(tm.get("time"))
                                if lt and (fl_est is None or lt < fl_est):
                                    fl_est, fl_src, fl_who = lt, "top3", (r["Driver"].get("code"), r["Constructor"]["name"])
            fl_v = float(fl["AverageSpeed"]["speed"]) if fl and fl.get("AverageSpeed") else None
            poles.append(dict(year=y, cid=cid, pole=pole))
            circs.append(dict(key=f"{y}|{rnd}", season=y, round=rnd, cid=cid, name_ko=KO.get(cid, race["Circuit"]["circuitName"]),
                              gp=race["raceName"], date=race["date"], era=era(y),
                              pole=round(pole, 3) if pole else None, pole_txt=fmt(pole),
                              pole_driver=p1["Driver"].get("code") if p1 else None,
                              pole_team=LINE.get(p1["Constructor"]["constructorId"], p1["Constructor"]["name"]) if p1 else None,
                              winner=win["Driver"].get("code") if win else None,
                              winner_team=LINE.get(win["Constructor"]["constructorId"], win["Constructor"]["name"]) if win else None,
                              winner_grid=int(win["grid"]) if win else None,
                              winner_team_name=win["Constructor"]["name"] if win else None,
                              pole_team_name=p1["Constructor"]["name"] if p1 else None,
                              q_best=round(q_top[0], 3) if q_top else None, q_best_txt=fmt(q_top[0]) if q_top else None,
                              q_best_driver=q_top[1] if q_top else None, q_best_team=q_top[2] if q_top else None,
                              fl_time=round(fl_t, 3) if fl_t else None, fl_txt=fmt(fl_t), fl_speed=round(fl_v, 1) if fl_v else None,
                              fl_est=round(fl_est, 3) if fl_est else None, fl_est_txt=fmt(fl_est), fl_src=fl_src,
                              fl_driver=fl_who[0], fl_team=fl_who[1],
                              gains=sum(g for g in gains if g > 0), stops_per_car=round(stops_per_car, 2) if stops_per_car else None,
                              pit_median=round(med(durs), 2) if durs else None, laps=int(win["laps"]) if win else None))
        # season rows
        champ = dst[0] if dst else None
        cchamp = cst[0] if cst else None
        sc = [c for c in circs if c["season"] == y]
        seasons.append(dict(season=y, era=era(y), races=len(sc),
                            champion=f'{champ["Driver"]["givenName"]} {champ["Driver"]["familyName"]}' if champ else None,
                            champion_code=champ["Driver"].get("code") if champ else None,
                            champion_team=LINE.get(champ["Constructors"][-1]["constructorId"]) if champ else None,
                            champion_points=float(champ["points"]) if champ else None,
                            champion_wins=int(champ["wins"]) if champ else None,
                            cons_champion=LINE.get(cchamp["Constructor"]["constructorId"], cchamp["Constructor"]["name"]) if cchamp else None,
                            cons_points=float(cchamp["points"]) if cchamp else None,
                            cons_champion_name=cchamp["Constructor"]["name"] if cchamp else None,
                            champion_team_name=champ["Constructors"][-1]["name"] if champ else None,
                            dnf_pct=round(sum(t["dnf"] for t in tstat.values()) / max(1, sum(t["starts"] for t in tstat.values())) * 100, 1),
                            gains_per_race=round(st.mean([c["gains"] for c in sc]), 1) if sc else None,
                            stops_per_car=round(med([c["stops_per_car"] for c in sc]), 2) if any(c["stops_per_car"] for c in sc) else None,
                            pit_median=round(med([c["pit_median"] for c in sc]), 2) if any(c["pit_median"] for c in sc) else None,
                            complete=season_done(y, res)))
        for cid, ts in tstat.items():
            if not ts["starts"]:
                continue
            line = LINE.get(cid, ts["name"])
            pos, pts = cpos.get(cid, (None, None))
            teams.append(dict(key=f"{y}|{cid}", season=y, team=ts["name"], lineage=line, colour=COLOUR.get(line, "#888888"),
                              pos=pos, points=pts, wins=ts["wins"], poles=ts["poles"], podiums=ts["podiums"],
                              q_gap=round(med(ts["gaps"]), 2) if ts["gaps"] else None,
                              gain=round(st.mean(ts["gains"]), 2) if ts["gains"] else None,
                              dnf_pct=round(ts["dnf"] / ts["starts"] * 100, 1), pit_median=round(med(ts["stop_t"]), 2) if ts["stop_t"] else None))
        for s in dst:
            d = s["Driver"]
            dd = dstat.get(d["driverId"], dict(wins=0, poles=0, podiums=0, lines=[], names=[]))
            lines = dd["lines"] or [LINE.get(s["Constructors"][-1]["constructorId"], s["Constructors"][-1]["name"])]
            drivers.append(dict(key=f"{y}|{d['driverId']}", season=y, pos=int(s["position"]) if s.get("position") else None,
                                driver=f'{d["givenName"]} {d["familyName"]}', code=d.get("code"),
                                team=" / ".join(lines if y >= Y0 else (dd["names"] or [s["Constructors"][-1]["name"]])), lineage=lines[-1], colour=COLOUR.get(lines[-1], "#888888"),
                                points=float(s["points"]), wins=dd["wins"], poles=dd["poles"], podiums=dd["podiums"]))
        print(f"{y}: {len(sc)} races", flush=True)
    # lap-time index: chain the median (pole this year / pole last year) over circuits held in both years; 2014 = 100
    by = {}
    for c in circs:
        if c["pole"]:
            by.setdefault(c["season"], {}).setdefault(c["cid"], c["pole"])
    idx = 100.0
    for s in seasons:
        y = s["season"]
        common = [by[y][k] / by[y - 1][k] for k in by.get(y, {}) if k in by.get(y - 1, {})] if y - 1 in by and y > Y0 else []
        s["pole_ratio"] = round(st.median(common), 4) if common else None
        s["pole_common"] = len(common)
        if common:
            idx *= st.median(common)
        s["pole_index"] = round(idx, 1)
    regs, regcirc = rule_changes(seasons, circs, teams)
    eratrend, eracirc, eracatch = era_changes(seasons, circs, regs)
    # every season, for the year buttons; earlier seasons' team and driver tables go to their own files so the
    # 2014-onward charts built on h_seasons / h_teams / h_drivers keep their range
    years = [dict({k: s[k] for k in ("season", "era", "races", "champion", "champion_points", "champion_wins", "cons_points", "complete")},
                  champion_team=s["champion_team"] if s["season"] >= Y0 else s["champion_team_name"],  # names of the day before 2014
                  cons_champion=s["cons_champion"] if s["season"] >= Y0 else s["cons_champion_name"]) for s in seasons]
    old = lambda rows: [r for r in rows if r["season"] < Y0]
    oldteams, olddrivers = old(teams), old(drivers)
    keep = lambda rows: [r for r in rows if r["season"] >= Y0]
    seasons, teams, circs, drivers = keep(seasons), keep(teams), keep(circs), keep(drivers)
    poles = [p for p in poles if p["year"] >= Y0]
    meta = [{"label": "history_analyze.py", "value": open(__file__, encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Source", "value": f"Jolpica F1 API (api.jolpi.ca/ergast, successor of the Ergast API) — race results, qualifying, pit stops (2011 on), driver and constructor standings, {first_year}-{Y1}"}]
    for nm, rows in [("h_seasons", seasons), ("h_teams", teams), ("h_circuits", circs), ("h_drivers", drivers),
                     ("h_regs", regs), ("h_regcirc", regcirc), ("h_eratrend", eratrend), ("h_eracirc", eracirc), ("h_eracatch", eracatch),
                     ("h_years", years), ("h_oldteams", oldteams), ("h_olddrivers", olddrivers)]:
        json.dump({"rows": rows, "meta": meta}, open(os.path.join(OUT, nm + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
        print(nm, len(rows))
    json.dump(poles, open(os.path.join(OUT, "_jolpica_poles.json"), "w", encoding="utf-8"))


if __name__ == "__main__":
    main()
