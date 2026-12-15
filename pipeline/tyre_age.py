"""Lap time by tyre age, per compound, for every dry race 2023-2026 (OpenF1 laps + stints).
Each clean lap: fuel-corrected lap time minus that driver's median clean lap in the race,
so car and driver pace cancel and what is left is the compound and how old the tyre is.
Usage: python -I tyre_age.py <cache_dir> <out_dir>
With F1_SEED (published data dir) and F1_RACES ("2027|Melbourne,2027|Shanghai"), only those races are computed;
the other races' rows come from F1_SEED/tyre_age.json and the season medians are rebuilt."""
import sys, os, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
cache, out = sys.argv[1], sys.argv[2]
sys.argv = ["collect.py", cache]
import collect as C
from datetime import datetime, timezone
FUEL_S_PER_KG = 0.03
CMP = ("SOFT", "MEDIUM", "HARD")
now = datetime.now(timezone.utc)
rows, done, trends = [], 0, []
ONLY = {tuple(x.split("|")) for x in os.environ.get("F1_RACES", "").split(",") if x}
if ONLY:
    rows = [r for r in json.load(open(os.path.join(os.environ["F1_SEED"], "tyre_age.json"), encoding="utf-8"))["rows"]
            if r["circuit"] != "_ALL" and (str(r["season"]), r["circuit"]) not in ONLY]
YEARS = sorted({int(y) for y, _ in ONLY}) if ONLY else (2023, 2024, 2025, 2026)
for y in YEARS:
    for s in sorted(C.sessions(y, "Race"), key=lambda s: s["date_start"]):
        if datetime.fromisoformat(s["date_end"]) >= now:
            continue
        sk, name = s["session_key"], s["circuit_short_name"]
        if ONLY and (str(y), name) not in ONLY:
            continue
        laps, stints = C.get("laps", session_key=sk), C.get("stints", session_key=sk)
        done += 1
        if not laps or not stints:
            print("no data", y, name, flush=True); continue
        tot = sum(st["lap_end"] - st["lap_start"] + 1 for st in stints if st.get("lap_end") and st.get("lap_start"))
        wet = sum(st["lap_end"] - st["lap_start"] + 1 for st in stints
                  if st.get("compound") in ("INTERMEDIATE", "WET") and st.get("lap_end") and st.get("lap_start"))
        if tot and wet / tot > 0.2:
            print("wet, skipped", y, name, flush=True); continue
        nlaps = max((l["lap_number"] for l in laps if l.get("lap_duration")), default=0)
        gain = FUEL_S_PER_KG * (70.0 if y >= 2026 else 100.0) / max(nlaps, 1)
        allv = [l["lap_duration"] for l in laps if l.get("lap_duration") and l["lap_number"] > 1]
        med = float(np.median(allv))
        by = {(l["driver_number"], l["lap_number"]): l for l in laps}
        pts = []  # (driver, compound, age, corrected time)
        for st in stints:
            c = st.get("compound")
            if c not in CMP or not st.get("lap_start") or not st.get("lap_end"):
                continue
            for ln in range(st["lap_start"], st["lap_end"]):  # drop the in-lap
                l = by.get((st["driver_number"], ln))
                if not l or not l.get("lap_duration") or l.get("is_pit_out_lap") or ln <= 1 or l["lap_duration"] > med * 1.07:
                    continue
                age = (st.get("tyre_age_at_start") or 0) + ln - st["lap_start"] + 1
                pts.append((st["driver_number"], c, age, l["lap_duration"], ln))
        # least squares per race: lap time = driver + race-lap trend (fuel burn and track rubbering, measured
        # from the data, not assumed) + one value per (compound, tyre age). The per-cell values are the curve.
        drivers = sorted({d for d, c, a, t, ln in pts})
        cells = sorted({(c, a) for d, c, a, t, ln in pts if a <= 60})
        if len(drivers) < 5 or len(cells) < 5:
            continue
        di = {d: k for k, d in enumerate(drivers)}; ci = {cl: k for k, cl in enumerate(cells)}
        use = [p for p in pts if p[2] <= 60]
        X = np.zeros((len(use), len(drivers) + 1 + len(cells))); yv = np.zeros(len(use))
        for r, (d, c, a, t, ln) in enumerate(use):
            X[r, di[d]] = 1; X[r, len(drivers)] = ln; X[r, len(drivers) + 1 + ci[(c, a)]] = 1; yv[r] = t
        lam = 2.0  # light ridge on the cells: a sparse cell leans towards zero instead of swinging wildly
        R = np.zeros(X.shape[1]); R[len(drivers) + 1:] = lam
        A_ = X.T @ X + np.diag(R)
        coef = np.linalg.solve(A_ + 1e-9 * np.eye(len(R)), X.T @ yv)
        trend = coef[len(drivers)]
        cv = coef[len(drivers) + 1:]
        cnt = np.bincount([ci[(c, a)] for d, c, a, t, ln in use], minlength=len(cells))
        cv = cv - np.average(cv, weights=cnt)  # 0 = this race's average lap
        for (c, a), k in ci.items():
            if cnt[k] >= 3:
                rows.append(dict(season=y, circuit=name, compound=c, age=a, delta=round(float(cv[k]), 3), n=int(cnt[k])))
        trends.append(trend)
        print("done", y, name, len(pts), flush=True)
# season summary: median over circuits of each circuit's value at that age (at least 4 circuits)
agg = {}
for r in rows:
    agg.setdefault((r["season"], r["compound"], r["age"]), []).append(r["delta"])
for (y, c, a), v in sorted(agg.items()):
    if len(v) >= 4:
        rows.append(dict(season=y, circuit="_ALL", compound=c, age=a, delta=round(float(np.median(v)), 3), n=len(v)))
json.dump({"rows": rows}, open(os.path.join(out, "tyre_age.json"), "w", encoding="utf-8"), separators=(",", ":"))
print("lap trend s/lap median", round(float(np.median(trends)), 4), "races", done, "rows", len(rows), "ALL DONE", flush=True)
