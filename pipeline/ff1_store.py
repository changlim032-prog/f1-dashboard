"""2018-2022 seasons from FastF1 (F1 live-timing archive), served in OpenF1's shape.

OpenF1 starts in 2023. For earlier seasons this file
  build : downloads each qualifying and race with FastF1 and keeps only what the analysis needs
          (laps, drivers, results, stints, pit stops, derived overtakes, telemetry of every
          driver's best qualifying lap, race positions), then deletes FastF1's own raw cache;
  serve : answers collect.get() for those sessions from the stored files, so analyze.py,
          tyre_age.py and undercut.py run unchanged (collect.py routes here when F1_FF1 is set).

The F1 archive needs an F1TV account (Access or higher):  python -m fastf1 auth f1tv --authenticate
Build (needs fastf1 and pandas<3):  python ff1_store.py build <store_dir> <first_year> <last_year> <openf1_cache>
Session keys are synthetic: year*1000 + round*10 + (1 qualifying, 2 race), far above OpenF1's keys.
"""
import os, sys, json, shutil
from datetime import datetime, timezone
import numpy as np

KEY_MIN = 2_000_000
HIER18 = ["HYPERSOFT", "ULTRASOFT", "SUPERSOFT", "SOFT", "MEDIUM", "HARD", "SUPERHARD"]  # 2018 named compounds, softest first


def is_ff1_key(sk):
    try:
        return int(sk) >= KEY_MIN
    except (TypeError, ValueError):
        return False


def iso(t):
    return datetime.fromtimestamp(float(t), timezone.utc).isoformat()


def epoch(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ------------------------------------------------------------------ serve
class Store:
    def __init__(self, root):
        self.root = root
        self._meta = {}
        self._sessions = None

    def sessions(self, year, name):
        if self._sessions is None:
            p = os.path.join(self.root, "sessions.json")
            self._sessions = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []
        return [s for s in self._sessions if s["year"] == int(year) and s["session_name"] == name]

    def meta(self, sk):
        sk = int(sk)
        if sk not in self._meta:
            p = os.path.join(self.root, str(sk), "meta.json")
            self._meta[sk] = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        return self._meta[sk]

    def get(self, endpoint, **params):
        if endpoint == "sessions":
            return self.sessions(params.get("year"), params.get("session_name"))
        sk = int(params["session_key"])
        m = self.meta(sk)
        if endpoint in ("laps", "drivers", "session_result", "stints", "pit", "overtakes"):
            rows = m.get(endpoint, [])
            if "driver_number" in params:
                rows = [r for r in rows if r.get("driver_number") == int(params["driver_number"])]
            return rows
        if endpoint in ("car_data", "location"):
            dn = int(params["driver_number"])
            p = os.path.join(self.root, str(sk), f"tel_{dn}.npz")
            if not os.path.exists(p):
                return []
            z = np.load(p)
            pre = "c_" if endpoint == "car_data" else "p_"
            t = z[pre + "t"]
            lo = epoch(params["date>"]) if "date>" in params else -1e18
            hi = epoch(params["date<"]) if "date<" in params else 1e18
            k = (t > lo) & (t < hi)
            if endpoint == "car_data":
                cols = ("speed", "throttle", "brake", "n_gear", "rpm", "drs")
                arr = [z["c_" + c][k] for c in cols]
                return [dict(date=iso(tt), driver_number=dn, session_key=sk, **{c: int(a[i]) for c, a in zip(cols, arr)})
                        for i, tt in enumerate(t[k])]
            x, y, zz = z["p_x"][k], z["p_y"][k], z["p_z"][k]
            return [dict(date=iso(tt), driver_number=dn, session_key=sk, x=int(x[i]), y=int(y[i]), z=int(zz[i]))
                    for i, tt in enumerate(t[k])]
        return []


# ------------------------------------------------------------------ build
def td(v):
    """pandas Timedelta / NaT -> seconds or None"""
    try:
        s = v.total_seconds()
        return None if s != s else float(s)
    except Exception:
        return None


def num(v):
    try:
        f = float(v)
        return None if f != f else f
    except Exception:
        return None


def ts_of(v):
    """naive UTC pandas Timestamp -> epoch seconds or None"""
    try:
        if v is None or v != v:
            return None
        return v.to_pydatetime().replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return None


def compound_map(year, laps_list):
    """2018 used seven named compounds; map the weekend's three onto SOFT / MEDIUM / HARD like later seasons."""
    if year != 2018:
        return lambda c: c
    used = sorted({l.Compound for l in laps_list if l.Compound in HIER18}, key=HIER18.index)
    m = {}
    if len(used) >= 3:
        m = {used[0]: "SOFT", used[1]: "MEDIUM", used[2]: "HARD"}
        for c in used[3:]:
            m[c] = "HARD"
    elif len(used) == 2:
        m = {used[0]: "SOFT", used[1]: "MEDIUM" if HIER18.index(used[1]) - HIER18.index(used[0]) == 1 else "HARD"}
    elif used:
        m = {used[0]: "SOFT"}
    return lambda c: m.get(c, c)


def session_t0(s):
    """epoch seconds of session time 0: from the telemetry clock when it loaded, else from the session's
    scheduled UTC start minus the session time at which it started (a session without car data)"""
    try:
        return s.t0_date.to_pydatetime().replace(tzinfo=timezone.utc).timestamp()
    except Exception:
        return ts_of(s.date) - (td(s.session_start_time) or 0)


def derive_overtakes(L, res, t0, sk):
    """Position swaps between cars on the same lap, from the order they cross each timing line
    (sector 1, sector 2, finish line; the grid before lap 1). OpenF1's overtakes are position changes
    too; analyze.py drops the ones caused by pit stops, retirements and lap 1 in the same way."""
    cross = {}  # dn -> {(lap, k): session time}
    pit_at = {}  # dn -> {lap: session time inside that car's pit visit} for in-laps and out-laps
    for l in L.itertuples():
        dn, ln = int(l.DriverNumber), int(l.LapNumber)
        if td(l.PitInTime) is not None:
            pit_at.setdefault(dn, {})[ln] = td(l.PitInTime) + 1
        if td(l.PitOutTime) is not None and ln > 1:
            pit_at.setdefault(dn, {})[ln] = td(l.PitOutTime) - 1
        for k, v in ((1, l.Sector1SessionTime), (2, l.Sector2SessionTime), (3, l.Time)):
            t = td(v)
            if t is not None:
                cross.setdefault(dn, {})[(ln, k)] = t
    grid = {}
    for r in res.itertuples():
        g = num(r.GridPosition)
        grid[int(r.DriverNumber)] = g if g and g > 0 else 30
    drv = sorted(cross)
    out = []
    for i, a in enumerate(drv):
        for b in drv[i + 1:]:
            ca, cb = cross[a], cross[b]
            prev = (grid[a] - grid[b]) if a in grid and b in grid else None  # <0: a ahead at the start
            for key in sorted(set(ca) & set(cb)):
                d = ca[key] - cb[key]  # <0: a crossed first
                if d == 0:
                    continue
                if prev is not None and (prev < 0) != (d < 0):
                    win, lose = (a, b) if d < 0 else (b, a)
                    t = cb[key] if win == a else ca[key]
                    for dn in (a, b):  # a swap on a car's in-lap or out-lap is a pit stop: date it inside the pit visit
                        for ln in (key[0], key[0] - 1):
                            if ln in pit_at.get(dn, {}):
                                t = pit_at[dn][ln]
                    out.append(dict(session_key=sk, overtaking_driver_number=win, overtaken_driver_number=lose,
                                    date=iso(t0 + t), position=None))
                prev = d
    out.sort(key=lambda o: o["date"])
    return out


def load(fastf1, year, rnd, kind, **kw):
    """Session.load that waits out FastF1's own 500-requests-per-hour limit instead of skipping the session"""
    import time
    for _ in range(12):
        s = fastf1.get_session(year, rnd, kind)
        try:
            s.load(weather=False, messages=False, **kw)
            return s
        except Exception as e:
            if "RateLimit" not in type(e).__name__:
                raise
            print("  rate limit, waiting 5 min", flush=True)
            time.sleep(300)
    raise RuntimeError("rate limit did not clear")


def build_session(fastf1, year, rnd, kind, sk, out, cmap, short):
    """kind 'Q' or 'R' -> out/<sk>/meta.json + tel_<dn>.npz; returns the session dict."""
    s = load(fastf1, year, rnd, kind, laps=True, telemetry=True)
    L, res = s.laps, s.results
    t0 = session_t0(s)
    d = os.path.join(out, str(sk))
    os.makedirs(d, exist_ok=True)
    drivers = [dict(driver_number=int(r.DriverNumber), name_acronym=r.Abbreviation, team_name=r.TeamName,
                    team_colour=(r.TeamColor or "888888"), full_name=r.FullName, session_key=sk) for r in res.itertuples()]
    laps = []
    for l in L.itertuples():
        st = t0 + td(l.LapStartTime) if td(l.LapStartTime) is not None else None  # LapStartDate needs telemetry
        laps.append(dict(session_key=sk, driver_number=int(l.DriverNumber), lap_number=int(l.LapNumber),
                         lap_duration=td(l.LapTime), date_start=iso(st) if st else None,
                         is_pit_out_lap=td(l.PitOutTime) is not None,
                         duration_sector_1=td(l.Sector1Time), duration_sector_2=td(l.Sector2Time), duration_sector_3=td(l.Sector3Time),
                         st_speed=num(l.SpeedST), i1_speed=num(l.SpeedI1), i2_speed=num(l.SpeedI2)))
    if kind == "Q":
        result = [dict(session_key=sk, driver_number=int(r.DriverNumber), position=int(r.Position) if num(r.Position) else None,
                       duration=[td(r.Q1), td(r.Q2), td(r.Q3)]) for r in res.itertuples()]
    else:
        result = [dict(session_key=sk, driver_number=int(r.DriverNumber), position=int(r.Position) if num(r.Position) else None,
                       grid_position=int(r.GridPosition) if num(r.GridPosition) else None,
                       number_of_laps=int(r.Laps) if num(r.Laps) else None, duration=td(r.Time),
                       dnf=not str(r.Status).startswith(("Finished", "+"))) for r in res.itertuples()]
    stints, pits, ovs = [], [], []
    if kind == "R":
        by_drv = {}
        for l in L.itertuples():
            by_drv.setdefault(int(l.DriverNumber), []).append(l)
        for dn, ls in by_drv.items():
            ls.sort(key=lambda l: l.LapNumber)
            cur = None
            for l in ls:
                sn = num(l.Stint)
                if cur is None or sn != cur["_sn"]:
                    if cur:
                        stints.append({k: v for k, v in cur.items() if k != "_sn"})
                    life = num(l.TyreLife)
                    cur = dict(session_key=sk, driver_number=dn, stint_number=int(sn) if sn else len(stints) + 1,
                               lap_start=int(l.LapNumber), lap_end=int(l.LapNumber),
                               compound=cmap(l.Compound) if isinstance(l.Compound, str) else None,
                               tyre_age_at_start=int(life - 1) if life else 0, _sn=sn)
                cur["lap_end"] = int(l.LapNumber)
            if cur:
                stints.append({k: v for k, v in cur.items() if k != "_sn"})
            for i, l in enumerate(ls):  # pit stop: the in-lap has PitInTime, the next lap has PitOutTime
                pin = td(l.PitInTime)
                if pin is None or i + 1 >= len(ls):
                    continue
                pout = td(ls[i + 1].PitOutTime)
                pits.append(dict(session_key=sk, driver_number=dn, lap_number=int(l.LapNumber), date=iso(t0 + pin),
                                 pit_duration=round(pout - pin, 3) if pout and pout > pin else None))
        ovs = derive_overtakes(L, res, t0, sk)
    # telemetry: qualifying = each driver's best lap (+-3 s); race = positions for the whole race
    best = {}
    for l in laps:
        if not l["lap_duration"] or l["is_pit_out_lap"] or not l["date_start"]:
            continue
        if l["driver_number"] not in best or l["lap_duration"] < best[l["driver_number"]]["lap_duration"]:
            best[l["driver_number"]] = l
    for dn_s in s.drivers:
        dn = int(dn_s)
        try:
            car, pos = s.car_data[dn_s], s.pos_data[dn_s]
        except Exception:  # no telemetry for this car (or this session)
            continue
        ct = np.array([ts_of(v) for v in car["Date"]], float)
        pt = np.array([ts_of(v) for v in pos["Date"]], float)
        if kind == "Q":
            if dn not in best:
                continue
            a = epoch(best[dn]["date_start"]) - 3
            b = a + 6 + best[dn]["lap_duration"]
            kc, kp = (ct > a) & (ct < b), (pt > a) & (pt < b)
        else:
            kc, kp = np.zeros(len(ct), bool), np.ones(len(pt), bool)
        np.savez_compressed(os.path.join(d, f"tel_{dn}.npz"),
                            c_t=ct[kc], c_speed=car["Speed"].to_numpy(float)[kc], c_throttle=car["Throttle"].to_numpy(float)[kc],
                            c_brake=car["Brake"].to_numpy(float)[kc] * 100, c_n_gear=car["nGear"].to_numpy(float)[kc],
                            c_rpm=car["RPM"].to_numpy(float)[kc], c_drs=car["DRS"].to_numpy(float)[kc],
                            p_t=pt[kp], p_x=pos["X"].to_numpy(float)[kp], p_y=pos["Y"].to_numpy(float)[kp], p_z=pos["Z"].to_numpy(float)[kp])
    json.dump(dict(laps=laps, drivers=drivers, session_result=result, stints=stints, pit=pits, overtakes=ovs),
              open(os.path.join(d, "meta.json"), "w", encoding="utf-8"))
    last = max((epoch(l["date_start"]) + (l["lap_duration"] or 0) for l in laps if l["date_start"]), default=t0 + 3600)
    return dict(session_key=sk, year=year, session_name="Qualifying" if kind == "Q" else "Race",
                circuit_key=int(s.session_info["Meeting"]["Circuit"]["Key"]), circuit_short_name=short,
                meeting_name=s.event.EventName, location=s.event.Location, country_name=s.event.Country,
                date_start=iso(ts_of(s.date) or t0), date_end=iso(last + 120), is_cancelled=False, source="fastf1")


def build(root, y0, y1, openf1_cache):
    import fastf1
    cache = os.path.join(root, "_fastf1_cache")
    os.makedirs(cache, exist_ok=True)
    fastf1.Cache.enable_cache(cache)
    fastf1.set_log_level("WARNING")
    # OpenF1's name for every circuit still raced since 2023, so a circuit keeps one name across all seasons
    sys.argv = [sys.argv[0], openf1_cache]
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import collect
    of1 = {}
    for y in (2023, 2024, 2025, 2026):
        for s in collect.sessions(y, "Race"):
            of1[s["circuit_key"]] = (s["circuit_short_name"], s.get("location"))
    p = os.path.join(root, "sessions.json")
    sessions = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else []
    have = {s["session_key"] for s in sessions}
    for year in range(y0, y1 + 1):
        while True:
            try:
                sched = fastf1.get_event_schedule(year, include_testing=False)
                break
            except Exception as e:
                if "RateLimit" not in type(e).__name__:
                    raise
                print("  rate limit, waiting 5 min", flush=True)
                __import__("time").sleep(300)
        seen = {}
        for ev in sched.itertuples():
            rnd = int(ev.RoundNumber)
            if os.environ.get("F1_FF1_ROUNDS") and str(rnd) not in os.environ["F1_FF1_ROUNDS"].split(","):
                continue  # test runs: only these rounds
            skq, skr = year * 1000 + rnd * 10 + 1, year * 1000 + rnd * 10 + 2
            old = [s for s in sessions if s["session_key"] == skr]
            if old:
                base = old[0]["circuit_short_name"].rsplit(" II", 1)[0]
                seen[base] = seen.get(base, 0) + 1
            if skq in have and skr in have:
                continue
            try:
                probe = load(fastf1, year, rnd, "R", laps=False, telemetry=False)
                ck = int(probe.session_info["Meeting"]["Circuit"]["Key"])
                short = probe.session_info["Meeting"]["Circuit"]["ShortName"]
                if ck in of1 and of1[ck][1] == probe.event.Location:  # a key can be reused for a new circuit (149: Mugello, later Jeddah)
                    short = of1[ck][0]
            except Exception as e:
                print("skip", year, rnd, ev.EventName, repr(e)[:120], flush=True)
                continue
            if not old:
                seen[short] = seen.get(short, 0) + 1
            if seen[short] >= 2:  # a second race at one circuit in a season (2020-21 double headers)
                short = short + " II"
            laps_all = []
            for kind in ("Q", "R"):
                try:
                    pre = load(fastf1, year, rnd, kind, laps=True, telemetry=False)
                    laps_all += list(pre.laps.itertuples())
                except Exception:
                    pass
            cmap = compound_map(year, laps_all)
            done = []
            for kind, sk in (("Q", skq), ("R", skr)):
                if sk in have:
                    continue
                try:
                    sessions.append(build_session(fastf1, year, rnd, kind, sk, root, cmap, short))
                    have.add(sk); done.append(kind)
                except Exception as e:
                    print("  failed", year, ev.EventName, kind, repr(e)[:160], flush=True)
            json.dump(sessions, open(p, "w", encoding="utf-8"), indent=0)
            shutil.rmtree(os.path.join(cache, str(year)), ignore_errors=True)  # FastF1's raw copy is no longer needed
            print(f"done {year} R{rnd} {short} {''.join(done) or '-'}", flush=True)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    if len(sys.argv) >= 6 and sys.argv[1] == "build":
        build(os.path.abspath(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), os.path.abspath(sys.argv[5]))
    else:
        print(__doc__)
