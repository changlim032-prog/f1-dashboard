"""Who passed whom at each published overtake point.
The published points keep only position, corner and lap. Each race's OpenF1 overtakes (in the same order the
analysis read them) are aligned to the points: same lap of the passing car, and the time into that lap closest to
where the point sits on the lap (outline points are evenly spaced in time). Order is kept, so this is a
sequence alignment (dynamic programming).
Usage: python -I ov_match.py <openf1_cache> <site_data_dir> <out_dir>"""
import sys, os, json
from datetime import datetime, timezone
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
cache, data, out = sys.argv[1:4]
sys.argv = ["collect.py", cache]
import collect as C
ts = lambda s: datetime.fromisoformat(s).timestamp()
L = lambda n: json.load(open(os.path.join(data, n + ".json"), encoding="utf-8"))["rows"]
pts_all, outl = L("overtake_points"), {(r["season"], r["circuit"]): r for r in L("outlines")}
key = lambda t: (t or "").lower().replace(" f1 team", "").strip()
top4 = {}
for y in (2023, 2024, 2025, 2026):
    rows = sorted([r for r in L("h_teams") if r["season"] == y], key=lambda r: r["pos"])[:4]
    top4[y] = {key(r["team"]) for r in rows}
    print(y, "top4", [r["team"] for r in rows], flush=True)

def is_top(y, team):
    k = key(team)
    k = "red bull" if k == "red bull racing" else k
    return k in top4[y]

res, stats = [], []
now = datetime.now(timezone.utc)
OFF = float(os.environ.get("OV_OFF", "0.03"))  # overtake time stamps land ~3% of a lap after the pass (fitted on 449 exactly located passes)
ONLY = os.environ.get("OV_ONLY")
for y in (2023, 2024, 2025, 2026):
    if ONLY and y != 2026:
        continue
    for s in sorted(C.sessions(y, "Race"), key=lambda s: s["date_start"]):
        if datetime.fromisoformat(s["date_end"]) >= now:
            continue
        name, sk = s["circuit_short_name"], s["session_key"]
        if ONLY and name not in ONLY.split(","):
            continue
        P = [r for r in pts_all if r["season"] == y and r["circuit"] == name]
        if not P:
            continue
        ovs, laps, drv = C.get("overtakes", session_key=sk), C.get("laps", session_key=sk), C.get("drivers", session_key=sk)
        team = {d["driver_number"]: d.get("team_name") for d in drv}
        acr = {d["driver_number"]: d.get("name_acronym") for d in drv}
        lt = {}
        for l in laps:
            if l.get("date_start"):
                lt.setdefault(l["driver_number"], []).append((ts(l["date_start"]), l["lap_number"], l.get("lap_duration")))
        for v in lt.values():
            v.sort()
        cand = []
        for o in ovs:
            t, a, b = ts(o["date"]), o["overtaking_driver_number"], o["overtaken_driver_number"]
            cur = None
            for row in lt.get(a, []):
                if row[0] <= t:
                    cur = row
            if not cur or cur[1] <= 1:
                continue
            frac = (t - cur[0]) / cur[2] if cur[2] else 0.5
            cand.append((cur[1], frac % 1.0, a, b))
        ol = outl.get((y, name))
        xs, ys = np.array(json.loads(ol["x"]), float), np.array(json.loads(ol["y"]), float)
        pf = [float(np.argmin(np.hypot(xs - p["x"], ys - p["y"]))) / len(xs) for p in P]
        n, m = len(P), len(cand)
        INF = 1e9
        D = np.full((n + 1, m + 1), INF); D[0, :] = 0
        B = np.zeros((n + 1, m + 1), int)  # 0 skip cand, 1 match, 2 skip point
        for i in range(n + 1):
            for j in range(m + 1):
                if i == 0 and j == 0:
                    continue
                best, how = INF, 0
                if j > 0 and D[i, j - 1] < best:
                    best, how = D[i, j - 1], 0
                if i > 0 and D[i - 1, j] + 1.0 < best:
                    best, how = D[i - 1, j] + 1.0, 2
                if i > 0 and j > 0 and P[i - 1]["lap"] == cand[j - 1][0]:
                    d = abs(pf[i - 1] + OFF - cand[j - 1][1]) % 1.0; d = min(d, 1 - d)
                    if D[i - 1, j - 1] + d < best:
                        best, how = D[i - 1, j - 1] + d, 1
                if i > 0 or how == 0:
                    D[i, j], B[i, j] = best, how
        i, j, match = n, int(np.argmin(D[n])), {}
        while i > 0:
            h = B[i, j]
            if h == 1:
                match[i - 1] = cand[j - 1]; i -= 1; j -= 1
            elif h == 2:
                i -= 1
            else:
                j -= 1
        for k, p in enumerate(P):
            c = match.get(k)
            r = dict(p)
            if c:
                r.update(by=acr.get(c[2]), on=acr.get(c[3]), by_team=team.get(c[2]), on_team=team.get(c[3]), top4=bool(is_top(y, team.get(c[2])) and is_top(y, team.get(c[3]))))
            else:
                r.update(by=None, on=None, by_team=None, on_team=None, top4=False)
            res.append(r)
        stats.append((y, name, n, len(match), sum(1 for k in match if res[len(res) - n + k]["top4"])))
        print("done", y, name, n, "matched", len(match), flush=True)
json.dump({"rows": res}, open(os.path.join(out, os.environ.get("OV_FILE", "overtake_points.json")), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("points", len(res), "matched", sum(1 for r in res if r["by"]), "top4", sum(1 for r in res if r["top4"]), "ALL DONE", flush=True)
