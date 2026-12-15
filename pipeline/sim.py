"""Qualifying-lap simulator: every 2023-2026 team car plus famous cars of the past, on every circuit in the sensor data.

Model (quasi-steady-state point mass, the standard first-order lap-time simulation):
  * track = curvature every 5 m along the real pole lap (analyze.py -> _sim_traces.json)
  * a car = mass, engine power, downforce (ClA), drag (CdA), tyre grip (mu)
  * corner limit:  m v^2 |k| = mu (m g + 1/2 rho ClA v^2)
  * accelerating:  a = min(P / (m v), grip left after cornering) - drag / m
  * braking:       a = grip left after cornering + drag / m
  * lap time = the slowest of the three speed limits at every point, integrated over the lap
What a point-mass model leaves out (gears, kerbs, driver, tyre temperature, the 2026 energy limits) is absorbed by one
factor per circuit, fitted so the season's reference car reproduces its real lap there.
Team cars: power, ClA and mu fitted to that team's real best qualifying laps of the season.
Famous cars: public specifications; 2013, 2016 and 2020 cars are also fitted to their real qualifying laps (Jolpica).
Usage: F1_SEED=<site data dir> python -I sim.py <openf1_cache> <jolpica_cache> <out_dir>
Reads the track traces from <out_dir>/_sim_traces.json (update.py keeps them in pipeline/state/sim_traces.json).
"""
import sys, os, json, math, statistics as stt
import numpy as np
from scipy.optimize import least_squares

OC, HC, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
S = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, S)
sys.argv = ["analyze.py", OC, OUT]
import analyze as A  # noqa: E402  (circuit names, masses)
sys.argv = ["history_analyze.py", HC, OUT]
import history_analyze as H  # noqa: E402  (Jolpica cache readers)

G, RHO, VCAP = 9.81, 1.2, 105.0
LD = 3.6  # lift/drag ratio assumed for the team cars (drag follows downforce)

# chassis names of the team cars (team name in OpenF1, season) -> name
CHASSIS = {("Red Bull", 2023): "RB19", ("Red Bull", 2024): "RB20", ("Red Bull", 2025): "RB21", ("Red Bull", 2026): "RB22",
           ("McLaren", 2023): "MCL60", ("McLaren", 2024): "MCL38", ("McLaren", 2025): "MCL39", ("McLaren", 2026): "MCL40",
           ("Ferrari", 2023): "SF-23", ("Ferrari", 2024): "SF-24", ("Ferrari", 2025): "SF-25", ("Ferrari", 2026): "SF-26",
           ("Mercedes", 2023): "W14", ("Mercedes", 2024): "W15", ("Mercedes", 2025): "W16", ("Mercedes", 2026): "W17",
           ("Aston Martin", 2023): "AMR23", ("Aston Martin", 2024): "AMR24", ("Aston Martin", 2025): "AMR25", ("Aston Martin", 2026): "AMR26",
           ("Alpine", 2023): "A523", ("Alpine", 2024): "A524", ("Alpine", 2025): "A525", ("Alpine", 2026): "A526",
           ("Williams", 2023): "FW45", ("Williams", 2024): "FW46", ("Williams", 2025): "FW47", ("Williams", 2026): "FW48",
           ("Haas", 2023): "VF-23", ("Haas", 2024): "VF-24", ("Haas", 2025): "VF-25", ("Haas", 2026): "VF-26"}

# pre-1994 qualifying laps are not in the Jolpica data: the team's best lap from the English Wikipedia
# race pages' qualifying tables, (seconds, circuit length then in km); only circuits whose layout is close to today's
HIST_1988 = {"Monte Carlo": (83.998, 3.328), "Monza": (85.974, 5.800), "Suzuka": (101.853, 5.860),
             "Montreal": (81.681, 4.390), "Spa-Francorchamps": (113.718, 6.940)}
HIST_1992 = {"Monte Carlo": (79.495, 3.328), "Monza": (82.221, 5.800), "Suzuka": (97.360, 5.860),
             "Montreal": (79.872, 4.430), "Spa-Francorchamps": (110.545, 6.940), "Interlagos": (75.703, 4.325)}
LENGTH_NOW = {"Monte Carlo": 3.337, "Monza": 5.793, "Suzuka": 5.807, "Montreal": 4.361, "Spa-Francorchamps": 7.004,
              "Interlagos": 4.309}

# famous cars: public specifications (rounded) + era estimates for aero and grip.
# cal = (Jolpica constructorId, season) when the car's real qualifying laps are in the records data
LEGENDS = [
    dict(key="mp4-4", name="McLaren MP4/4", year=1988, team="McLaren", colour="#E10600", mass=630, power_kw=510,
         cla=2.8, cda=1.0, mu=1.65, cal=None, hist=HIST_1988,
         note="혼다 1.5L V6 터보(예선 약 680마력), 16전 15승. 레이아웃이 지금과 비슷한 서킷의 1988년 예선 기록(위키백과)에 서킷 길이 차이를 보정해 맞춤"),
    dict(key="fw14b", name="Williams FW14B", year=1992, team="Williams", colour="#1E5BC6", mass=595, power_kw=560,
         cla=3.4, cda=1.1, mu=1.7, cal=None, hist=HIST_1992,
         note="르노 3.5L V10(약 750마력), 액티브 서스펜션, 16전 10승. 레이아웃이 지금과 비슷한 서킷의 1992년 예선 기록(위키백과)에 서킷 길이 차이를 보정해 맞춤"),
    dict(key="f2004", name="Ferrari F2004", year=2004, team="Ferrari", colour="#DC0000", mass=620, power_kw=690,
         cla=3.8, cda=1.15, mu=1.75, cal=None,
         note="3.0L V10(약 920마력), 18전 15승. 2004년 예선은 레이스 연료를 싣고 달려 보정에 쓸 수 없어 제원으로만 계산"),
    dict(key="rb9", name="Red Bull RB9", year=2013, team="Red Bull", colour="#1E41FF", mass=652, power_kw=590,
         cla=4.2, cda=1.25, mu=1.65, cal=("red_bull", 2013),
         note="르노 2.4L V8 + KERS, 후반기 9연승. 2013년 실제 예선 기록으로 보정"),
    dict(key="w07", name="Mercedes W07", year=2016, team="Mercedes", colour="#00D2BE", mass=712, power_kw=670,
         cla=3.9, cda=1.2, mu=1.65, cal=("mercedes", 2016),
         note="1.6L V6 터보 하이브리드, 21전 19승. 2016년 실제 예선 기록으로 보정"),
    dict(key="w11", name="Mercedes W11", year=2020, team="Mercedes", colour="#00D2BE", mass=756, power_kw=750,
         cla=5.0, cda=1.35, mu=1.75, cal=("mercedes", 2020),
         note="1.6L V6 터보 하이브리드(1000마력 이상), 17전 13승. 2020년 실제 예선 기록으로 보정"),
]
# circuits whose layout changed: records before that season are not comparable with today's track
LAYOUT_SINCE = {"Melbourne": 2022, "Catalunya": 2023, "Singapore": 2023, "Yas Marina Circuit": 2021}


def simulate(k, ds, car, keep_v=False):
    m, P, cla, cda, mu = car["mass"], car["power_kw"] * 1000, car["cla"], car["cda"], car["mu"]
    n = len(k)
    akl = mu * RHO * cla / (2 * m)
    vc = [0.0] * n
    for i, ki in enumerate(k):
        den = abs(ki) - akl
        vc[i] = min(math.sqrt(mu * G / den), VCAP) if den > 1e-9 else VCAP
    i0 = min(range(n), key=vc.__getitem__)  # start at the slowest apex, so one pass each way closes the lap
    c_aero, c_drag = 0.5 * RHO * cla / m, 0.5 * RHO * cda / m
    fwd = [0.0] * n
    vv = vc[i0]
    for j in range(n):
        i = (i0 + j) % n
        if vc[i] < vv:
            vv = vc[i]
        fwd[i] = vv
        v2 = vv * vv
        amax = mu * (G + c_aero * v2)
        alat = v2 * abs(k[i])
        agrip = math.sqrt(amax * amax - alat * alat) if amax > alat else 0.0
        a = min(P / (m * max(vv, 5.0)), agrip) - c_drag * v2
        vv = math.sqrt(max(v2 + 2 * a * ds, 1.0))
    bwd = [0.0] * n
    vv = vc[i0]
    for j in range(n):
        i = (i0 - j) % n
        if vc[i] < vv:
            vv = vc[i]
        bwd[i] = vv
        v2 = vv * vv
        amax = mu * (G + c_aero * v2)
        alat = v2 * abs(k[i])
        agrip = math.sqrt(amax * amax - alat * alat) if amax > alat else 0.0
        vv = math.sqrt(v2 + 2 * (agrip + c_drag * v2) * ds)
    v = [min(a, b) for a, b in zip(fwd, bwd)]
    t = sum(ds / x for x in v)
    return (t, v) if keep_v else t


FREE = ("power_kw", "cla", "mu")


def fit(car, items, prior, free=FREE, tie_cda=True):
    """items: [(track, factor, target_seconds)]; prior: {parameter: % change that costs as much as a 1 % lap error}.
    Grip and downforce can stand in for each other on most laps, so each is held near a physical value."""
    base = dict(car)
    pri = [prior[f] for f in free]

    def make(x):
        c = dict(base)
        for f, xi in zip(free, x):
            c[f] = base[f] * math.exp(xi)
        if tie_cda and "cla" in free:
            c["cda"] = base["cda"] * c["cla"] / base["cla"]
        return c

    def res(x):
        c = make(x)
        r = [100 * (simulate(tr["k"], tr["ds"], c) * f / tgt - 1) for tr, f, tgt in items]
        return r + [100 * xi / p for xi, p in zip(x, pri)]

    sol = least_squares(res, np.zeros(len(free)), diff_step=2e-3, x_scale=0.05, max_nfev=60)
    c = make(sol.x)
    errs = [100 * (simulate(tr["k"], tr["ds"], c) * f / tgt - 1) for tr, f, tgt in items]
    return c, errs


def trim(items, car, tol=3.0):
    """Drop laps far off the rest (a wet session, a crash in Q1): ratio sim/real more than tol % from the median."""
    rat = [simulate(tr["k"], tr["ds"], car) * f / tgt for tr, f, tgt in items]
    m = stt.median(rat)
    return [it for it, r in zip(items, rat) if abs(r / m - 1) * 100 <= tol]


def jolpica_best(cid_team, year):
    """{OpenF1 circuit name: the team's best qualifying lap (s)} for one season from the records cache."""
    q = H.merge(H.paged(f"{year}/qualifying"), "QualifyingResults")
    out = {}
    for rnd, race in q.items():
        name = A.CID.get(race["Circuit"]["circuitId"])
        if not name or LAYOUT_SINCE.get(name, 0) > year:
            continue
        ts = [H.secs(r.get(k)) for r in race["QualifyingResults"] if r["Constructor"]["constructorId"] == cid_team
              for k in ("Q1", "Q2", "Q3")]
        ts = [t for t in ts if t]
        if ts and name not in out:
            out[name] = min(ts)
    return out


def main():
    traces = json.load(open(os.path.join(OUT, "_sim_traces.json"), encoding="utf-8"))
    REFIT = max(t["season"] for t in traces)  # only the latest season is refitted; earlier ones keep the published fit
    newest = {}
    for t in traces:
        newest[t["circuit"]] = max(newest.get(t["circuit"], 0), t["season"])
    # an older season's track is needed only while it is still the newest lap of its circuit
    traces = [t for t in traces if t["season"] >= REFIT or t["season"] == newest[t["circuit"]]]
    circ = {(c["season"], c["circuit"]): c for c in json.load(open(os.path.join(OUT, "circuits.json"), encoding="utf-8"))["rows"]}
    tev = json.load(open(os.path.join(OUT, "team_events.json"), encoding="utf-8"))["rows"]
    tr_by = {(t["season"], t["circuit"]): t for t in traces}
    seasons = sorted({t["season"] for t in traces})
    # 1. season reference car fitted to the reference lap of every dry qualifying -> one factor per circuit
    factor, ref_cars = {}, {}
    old_tracks = json.load(open(os.path.join(os.environ["F1_SEED"], "sim_tracks.json"), encoding="utf-8"))["rows"]
    stored = {(r["season"], r["circuit"]): r["factor"] for r in old_tracks}
    for t in traces:  # earlier seasons keep the circuit factors of the published fit
        if t["season"] < REFIT:
            factor[(t["season"], t["circuit"])] = stored[(t["season"], t["circuit"])]
    for s in [x for x in seasons if x >= REFIT]:
        items = [(t, 1.0, t["lap"]) for t in traces if t["season"] == s and not circ.get((s, t["circuit"]), {}).get("mixed_quali")]
        # starting point: about 1000 hp; 2026 cars run less downforce on narrower tyres
        cla0, mu0 = (4.0, 1.75) if s >= 2026 else (4.8, 1.8)
        car = dict(mass=A.car_mass(s), power_kw=750, cla=cla0, cda=cla0 / LD, mu=mu0)
        car, errs = fit(car, items, prior=dict(power_kw=15, cla=20, mu=5))
        ref_cars[s] = car
        for t in traces:
            if t["season"] == s:
                factor[(s, t["circuit"])] = t["lap"] / simulate(t["k"], t["ds"], car)
        f = [factor[(s, t["circuit"])] for t in traces if t["season"] == s]
        print(f"season {s}: P={car['power_kw']:.0f}kW ClA={car['cla']:.2f} mu={car['mu']:.2f}  circuit factors "
              f"{min(f):.3f}..{max(f):.3f}", flush=True)
    # the track used for every car: the latest season's lap of each circuit
    latest = {}
    for t in traces:
        if t["circuit"] not in latest or t["season"] > latest[t["circuit"]]["season"]:
            latest[t["circuit"]] = t
    cars = []
    real = {}  # car key -> {circuit: the car's real best qualifying lap there (on today's length)}
    # 2. team cars of every season
    groups = {}
    for r in tev:
        if (r["season"], r["circuit"]) in tr_by and not circ.get((r["season"], r["circuit"]), {}).get("mixed_quali"):
            groups.setdefault((r["season"], r["team"]), []).append(r)
    for oc in json.load(open(os.path.join(os.environ["F1_SEED"], "sim_cars.json"), encoding="utf-8"))["rows"]:
        if oc["kind"] == "team" and oc["year"] < REFIT:  # earlier seasons' cars keep their fitted values
            cars.append(dict(oc))
            real[oc["key"]] = {r["circuit"]: r["lap"] for r in tev if r["season"] == oc["year"] and r["team"] == oc["team"]
                               and latest.get(r["circuit"], {}).get("season") == oc["year"]}
    for (s, team), rows in sorted(groups.items()):
        if s < REFIT:
            continue
        if len(rows) < 4:
            continue
        items = [(tr_by[(s, r["circuit"])], factor[(s, r["circuit"])], r["lap"]) for r in rows]
        base = dict(ref_cars[s])
        items = trim(items, base)
        car, errs = fit(base, items, prior=dict(power_kw=8, cla=8, mu=3))
        short = next((k for k in ("Red Bull", "McLaren", "Ferrari", "Mercedes", "Aston Martin", "Alpine", "Williams", "Haas")
                      if k in team), None)
        chassis = CHASSIS.get((short, s))
        real[f"{s}|{team}"] = {r["circuit"]: r["lap"] for r in rows if latest.get(r["circuit"], {}).get("season") == s}
        cars.append(dict(key=f"{s}|{team}", name=f"{team} {s}" + (f" ({chassis})" if chassis else ""), year=s, team=team,
                         kind="team", colour=rows[-1]["colour"], cal_n=len(items),
                         cal_err=round(float(np.median(np.abs(errs))), 2),
                         note=f"{s}년 실제 예선 최고 랩 {len(items)}개로 출력·다운포스·접지력을 맞춤", **car))
        print(f"  {s} {team}: P={car['power_kw']:.0f} ClA={car['cla']:.2f} mu={car['mu']:.3f} err {np.median(np.abs(errs)):.2f}%", flush=True)
    # 3. famous cars
    for L in LEGENDS:
        car = {k: L[k] for k in ("mass", "power_kw", "cla", "cda", "mu")}
        n, err = 0, None
        best = jolpica_best(*L["cal"]) if L["cal"] else {}
        prior = dict(power_kw=10, cla=15, mu=5)
        if L.get("hist"):  # older layouts: scale the lap by today's length / that year's length
            best = {c: t * LENGTH_NOW[c] / km for c, (t, km) in L["hist"].items()}
            prior = dict(power_kw=8, cla=30, mu=10)
        real[L["key"]] = best
        items = [(latest[c], factor[(latest[c]["season"], c)], t) for c, t in best.items() if c in latest]
        if len(items) >= 3:
            items = trim(items, car, tol=4.0)
            car, errs = fit(car, items, prior=prior)
            n, err = len(items), round(float(np.median(np.abs(errs))), 2)
        cars.append(dict(key=L["key"], name=L["name"], year=L["year"], team=L["team"], kind="legend", colour=L["colour"],
                         cal_n=n, cal_err=err, note=L["note"], **car))
        print(f"  legend {L['name']}: P={car['power_kw']:.0f} ClA={car['cla']:.2f} mu={car['mu']:.3f} cal {n} err {err}", flush=True)
    for c in cars:
        c["power_hp"] = round(c["power_kw"] * 1.341)
        for f in ("power_kw", "cla", "cda", "mu"):
            c[f] = round(c[f], 3 if f == "mu" else 2)
        c["mass"] = round(c["mass"])
        c["ld"] = round(c["cla"] / c["cda"], 2)
        c["downforce_kg_250"] = round(0.5 * RHO * c["cla"] * (250 / 3.6) ** 2 / G)  # downforce at 250 km/h, in kg
        c["corner_g_250"] = round(c["mu"] * (1 + 0.5 * RHO * c["cla"] * (250 / 3.6) ** 2 / (c["mass"] * G)), 2)
    # 4. every car on every circuit
    results, tracks = [], []
    for cname, t in sorted(latest.items()):
        f = factor[(t["season"], cname)]
        c0 = circ.get((t["season"], cname), {})
        tracks.append(dict(circuit=cname, name_ko=A.KO_NAME.get(cname, cname), season=t["season"], length_km=round(t["length"] / 1000, 3),
                           pole=c0.get("pole"), pole_txt=c0.get("pole_txt"), pole_driver=c0.get("pole_driver"),
                           pole_team=c0.get("pole_team"), wet=bool(c0.get("mixed_quali")), factor=round(f, 4),
                           v_real=json.dumps([round(x) for x in t["v"][::5]])))
        times = []
        for c in cars:
            lap, v = simulate(t["k"], t["ds"], c, keep_v=True)
            lap *= f
            times.append(lap)
            rl = real.get(c["key"], {}).get(cname)
            results.append(dict(key=f"{c['key']}|{cname}", car=c["key"], circuit=cname, time=round(lap, 3), time_txt=A.fmt_lap(lap),
                                real=round(rl, 3) if rl else None, real_txt=A.fmt_lap(rl) if rl else None,
                                vmax=round(max(v) * 3.6), vmin=round(min(v) * 3.6),
                                v=json.dumps([round(x * 3.6) for x in v[::5]])))
        rows = results[-len(cars):]
        order = sorted(rows, key=lambda r: r["time"])
        for i, r in enumerate(order):
            r["gap"] = round(r["time"] - order[0]["time"], 3)
            r["rank"] = i + 1
        print(f"{cname}: done", flush=True)
    meta = [{"label": "sim.py", "value": open(__file__, encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Input", "value": "analyze.py track traces and team qualifying laps (OpenF1), Jolpica records for 2013/2016/2020, public car specifications"}]
    for nm, rows in [("sim_cars", cars), ("sim_tracks", tracks), ("sim_results", results)]:
        json.dump({"rows": rows, "meta": meta}, open(os.path.join(OUT, nm + ".json"), "w", encoding="utf-8"), ensure_ascii=False)
        print(nm, len(rows))


if __name__ == "__main__":
    main()
