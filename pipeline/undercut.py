"""Undercut / overcut finder: position swaps between two cars caused by their pit stops.

For two cars whose stops are 1-5 laps apart (A stops first, B later) and that ran within 3 s of each other
on the lap A pitted, compare their order at the line on A's pit lap with their order two laps after B's stop.
  undercut: A was behind, came out ahead (the earlier stop won)
  overcut : A was ahead, B came out ahead (staying out longer won)
Inputs : OpenF1 laps / pit / drivers / sessions (cached by collect.py), <out_dir>/outlines.json
Output : <out_dir>/undercuts.json  rows {season, circuit, lap, kind, by, on, by_team, on_team, gap_before}
Usage  : python -I undercut.py <cache_dir> <out_dir> [first_year] [last_year]
         2018-2022 come from the FastF1 store when F1_FF1 names it (ff1_store.py)
"""
import json
import os
import sys
from datetime import datetime

CACHE, OUT = sys.argv[1], sys.argv[2]
FIRST = int(sys.argv[3]) if len(sys.argv) > 3 else 2023
LAST = int(sys.argv[4]) if len(sys.argv) > 4 else datetime.now().year
sys.argv = [sys.argv[0], CACHE]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect  # noqa: E402

get = collect.get


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


known = {(r["season"], r["circuit"]) for r in json.load(open(os.path.join(os.environ.get("F1_OUTLINES", OUT), "outlines.json"), encoding="utf-8"))["rows"]}
rows = []
for year in range(FIRST, LAST + 1):
    for s in get("sessions", year=year, session_name="Race"):
        key = (year, s.get("circuit_short_name"))
        if key not in known or not s.get("date_end") or ts(s["date_end"]) > datetime.now().timestamp():
            continue
        sk = s["session_key"]
        laps, pits, drivers = get("laps", session_key=sk), get("pit", session_key=sk), get("drivers", session_key=sk)
        name = {d["driver_number"]: d.get("name_acronym") for d in drivers}
        team = {d["driver_number"]: d.get("team_name") for d in drivers}
        T = {(l["driver_number"], l["lap_number"]): ts(l["date_start"]) for l in laps if l.get("date_start")}
        stops = {}
        for p in pits:
            if p.get("lap_number"):
                stops.setdefault(p["driver_number"], []).append(p["lap_number"])
        n = 0
        for a, sa in stops.items():
            for pa in sa:
                for b, sb in stops.items():
                    if a == b:
                        continue
                    for pb in sb:
                        if not 1 <= pb - pa <= 5 or pa <= 2:
                            continue
                        # no other stop for either car inside the window
                        if any(pa - 1 <= x <= pb + 2 and x != pa for x in sa) or any(pa - 1 <= x <= pb + 2 and x != pb for x in sb):
                            continue
                        n2 = pb + 2
                        if not all(k in T for k in ((a, pa), (b, pa), (a, n2), (b, n2))):
                            continue
                        g0 = T[(a, pa)] - T[(b, pa)]   # >0: A behind B before
                        g1 = T[(a, n2)] - T[(b, n2)]
                        if 0 < g0 < 3 and g1 < 0:
                            kind, by, on = "undercut", a, b
                        elif -3 < g0 < 0 and g1 > 0:
                            kind, by, on = "overcut", b, a
                        else:
                            continue
                        rows.append(dict(season=year, circuit=key[1], lap=pb, kind=kind, by=name.get(by), on=name.get(on),
                                         by_team=team.get(by), on_team=team.get(on), gap_before=round(abs(g0), 2)))
                        n += 1
        print(year, key[1], n, flush=True)

json.dump({"rows": rows}, open(os.path.join(OUT, "undercuts.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("undercuts", len(rows), "ALL DONE", flush=True)
