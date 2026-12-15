"""Weekly data update: find finished races that the site does not have yet, analyse only those, merge.

Run from the repository root:   python -I pipeline/update.py [--data DIR] [--work DIR] [--now ISO-TIME]
  --data  the site's data folder to update in place (default: data/)
  --work  scratch folder for downloads (default: a new temporary folder)
  --now   pretend it is this time (UTC) - for tests, e.g. 2026-12-10T00:00:00

Steps
  1. new races = OpenF1 races that ended more than 6 hours ago and are not in data/circuits.json
  2. download them (OpenF1: laps, telemetry of every best qualifying lap, stints, pit stops, overtakes,
     race positions of every passing car; MultiViewer corner list) and refresh their seasons in the
     Jolpica records cache (pipeline/cache/jolpica; results change every race weekend)
  3. analyze.py        new races only; every other race comes from the published data
     history_analyze.py the refreshed seasons' records rows replace the published ones
     tyre_age.py       new races only
     undercut.py       pit-stop position swaps, from the earliest new season
     sim.py            refits the latest season once it has 4 or more races; earlier seasons stay as published
  4. sanity checks, then write data/*.json and the pipeline state; the workflow commits and pushes.
Writes changed=true|false and races=... to $GITHUB_OUTPUT when it is set.
"""
import sys, os, json, shutil, subprocess, tempfile, argparse
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ap = argparse.ArgumentParser()
ap.add_argument("--data", default=os.path.join(ROOT, "data"))
ap.add_argument("--work", default=None)
ap.add_argument("--now", default=None)
ap.add_argument("--state", default=os.path.join(HERE, "state"))
args = ap.parse_args()
DATA = os.path.abspath(args.data)
STATE = os.path.abspath(args.state)
WORK = os.path.abspath(args.work) if args.work else tempfile.mkdtemp(prefix="f1-update-")
NOW = datetime.fromisoformat(args.now).replace(tzinfo=timezone.utc) if args.now else datetime.now(timezone.utc)
OC, HC, OUT, HOUT = (os.path.join(WORK, d) for d in ("openf1", "jolpica", "out", "hout"))
for d in (OC, HC, OUT, HOUT):
    os.makedirs(d, exist_ok=True)
shutil.copytree(os.path.join(HERE, "cache", "jolpica"), HC, dirs_exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, HERE)
sys.argv = ["collect.py", OC]
import collect as C  # noqa: E402

REC_SEASON = ["h_seasons", "h_teams", "h_circuits", "h_drivers", "h_years"]          # keyed by "season"
REC_ERA = [("h_regs", "year"), ("h_regcirc", "year"), ("h_eratrend", "reg"), ("h_eracirc", "reg"), ("h_eracatch", "reg")]
ANALYSIS = ["circuits", "corners", "tyres", "team_events", "teams", "overtake_points", "outlines",
            "driver_events", "drivers_perf", "wheels"]
SIM = ["sim_cars", "sim_tracks", "sim_results"]


def rows(folder, name):
    return json.load(open(os.path.join(folder, name + ".json"), encoding="utf-8"))["rows"]


def save(name, data_rows):
    with open(os.path.join(DATA, name + ".json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"rows": data_rows}, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def run(script, *argv, env=None):
    e = dict(os.environ, F1_SEED=DATA, PYTHONWARNINGS="ignore", **(env or {}))
    print(f"\n== {script} {' '.join(argv)}", flush=True)
    subprocess.run([sys.executable, "-I", os.path.join(HERE, script), *argv], check=True, env=e)


def output(**kv):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


# ---------------------------------------------------------------- 1. which races are new
circuits = rows(DATA, "circuits")
have = {(r["season"], r["circuit"]) for r in circuits}
latest = max(r["season"] for r in circuits)
new = []
for y in range(latest, NOW.year + 1):
    quali = {s["circuit_key"]: s for s in C.sessions(y, "Qualifying")}
    quali_prev = {s["circuit_key"]: s for s in C.sessions(y - 1, "Qualifying")}
    for s in sorted(C.sessions(y, "Race"), key=lambda s: s["date_start"]):
        ended = datetime.fromisoformat(s["date_end"])
        if ended + timedelta(hours=6) > NOW or (y, s["circuit_short_name"]) in have:
            continue
        ck = s["circuit_key"]
        new.append(dict(year=y, ck=ck, name=s["circuit_short_name"], q=quali.get(ck, {}).get("session_key"),
                        r=s["session_key"], q_prev=quali_prev.get(ck, {}).get("session_key"),
                        date=s["date_start"][:10], full=True))
print("new races:", [f'{p["year"]} {p["name"]}' for p in new] or "none", flush=True)
if not new:
    output(changed="false", races="")
    sys.exit(0)

# ---------------------------------------------------------------- 2. downloads
ready = []
for p in new:
    C.get_mv(p["ck"], p["year"])
    if p["q"]:
        C.collect_quali(p["q"])
    C.collect_race(p["r"])
    if p["q_prev"]:
        C.collect_quali(p["q_prev"], full=False)
        C.get("session_result", session_key=p["q_prev"])
    if not C.get("laps", session_key=p["r"]) or not C.get("stints", session_key=p["r"]):
        print("  no lap data yet, left for next week:", p["year"], p["name"], flush=True)
        continue
    ready.append(p)
if not ready:
    output(changed="false", races="")
    sys.exit(0)
new = ready
json.dump(new, open(os.path.join(OC, "plan.json"), "w", encoding="utf-8"), indent=1)
years = sorted({p["year"] for p in new})
run("history_collect.py", HC, str(years[0]), str(years[-1]), env={"F1_FRESH": ",".join(map(str, years))})

# ---------------------------------------------------------------- 3. analysis
run("history_analyze.py", HC, HOUT, "2022", str(years[-1]))
shutil.copy(os.path.join(HOUT, "_jolpica_poles.json"), OUT)
run("analyze.py", OC, OUT)
races = ",".join(f'{p["year"]}|{p["name"]}' for p in new)
run("tyre_age.py", OC, OUT, env={"F1_RACES": races})

# records: the refreshed seasons replace the published rows; the lap-time index keeps its chain from 2014
rec = {}
for n in REC_SEASON:
    old, nw = rows(DATA, n), rows(HOUT, n)
    rec[n] = [r for r in old if r["season"] not in years] + [r for r in nw if r["season"] in years]
    rec[n].sort(key=lambda r: r["season"])
by_season = {r["season"]: r for r in rec["h_seasons"]}
for y in years:
    r, prev = by_season.get(y), by_season.get(y - 1)
    if r and prev and prev.get("pole_index"):
        r["pole_index"] = round(prev["pole_index"] * r["pole_ratio"], 1) if r.get("pole_ratio") else prev["pole_index"]
for n, k in REC_ERA:
    old, nw = rows(DATA, n), rows(HOUT, n)
    keys = {r[k] for r in nw}
    rec[n] = [r for r in old if r[k] not in keys] + nw


def norm(t):
    t = (t or "").lower().replace(" f1 team", "").strip()
    return "red bull" if t == "red bull racing" else ("racing bulls" if t in ("rb", "visa cash app rb") else t)


# overtakes between the season's top-4 constructors (the standings as they are now)
top4 = {y: {norm(r["team"]) for r in sorted([r for r in rec["h_teams"] if r["season"] == y], key=lambda r: r["pos"] or 99)[:4]}
        for y in years}
ana = {n: rows(OUT, n) for n in ANALYSIS}
for r in ana["overtake_points"]:
    if r["season"] in top4 and r.get("by_team"):
        r["top4"] = norm(r["by_team"]) in top4[r["season"]] and norm(r["on_team"]) in top4[r["season"]]

# lap simulator: keep every track trace the next run may need
state_path = os.path.join(STATE, "sim_traces.json")
traces = {(t["season"], t["circuit"]): t for t in json.load(open(state_path, encoding="utf-8"))}
for t in json.load(open(os.path.join(OUT, "_sim_traces.json"), encoding="utf-8")):
    traces[(t["season"], t["circuit"])] = t
top = max(s for s, _ in traces)
newest = {}
for s, c in traces:
    newest[c] = max(newest.get(c, 0), s)
traces = [t for (s, c), t in sorted(traces.items()) if s == top or s == newest[c]]
json.dump(traces, open(os.path.join(OUT, "_sim_traces.json"), "w", encoding="utf-8"))
refit = sum(1 for t in traces if t["season"] == top) >= 4
if refit:
    run("sim.py", OC, HC, OUT)
else:
    print(f"\nsim: {top} has fewer than 4 races with a track trace, published fit kept", flush=True)

# ---------------------------------------------------------------- 4. checks, then write
want = len(circuits) + len(new)
assert len(ana["circuits"]) == want, f"circuits: {len(ana['circuits'])} rows, expected {want}"
for p in new:
    c = [r for r in ana["circuits"] if r["season"] == p["year"] and r["circuit"] == p["name"]]
    assert c and c[0]["winner"], f"{p['year']} {p['name']}: no winner in the analysis"
for n in ANALYSIS:
    assert len(ana[n]) >= len(rows(DATA, n)), f"{n} lost rows"
for n in REC_SEASON:
    assert {r["season"] for r in rec[n]} >= {r["season"] for r in rows(DATA, n)}, f"{n} lost a season"
for n in ANALYSIS:
    save(n, ana[n])
save("tyre_age", rows(OUT, "tyre_age"))
# undercuts / overcuts: recompute from the earliest new season on, keep the older seasons as published
y0 = min(p["year"] for p in new)
run("undercut.py", OC, OUT, str(y0), env={"F1_OUTLINES": DATA})
old_uc = [r for r in rows(DATA, "undercuts") if r["season"] < y0] if os.path.exists(os.path.join(DATA, "undercuts.json")) else []
save("undercuts", old_uc + rows(OUT, "undercuts"))
for n in rec:
    save(n, rec[n])
if refit:
    for n in SIM:
        save(n, rows(OUT, n))
json.dump(traces, open(state_path, "w", encoding="utf-8"), separators=(",", ":"))
shutil.copytree(HC, os.path.join(HERE, "cache", "jolpica"), dirs_exist_ok=True)  # refreshed records for the next run
names = ", ".join(f'{p["year"]} {p["name"]}' for p in new)
print("\nadded:", names, flush=True)
output(changed="true", races=names)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write(f"### 추가한 경기\n{names}\n\n시뮬레이터 다시 맞춤: {'예' if refit else '아니요 (최신 시즌 경기 4개 미만)'}\n")
