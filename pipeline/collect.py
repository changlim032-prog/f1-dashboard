"""Collect raw OpenF1 + MultiViewer data into a JSON disk cache.
Usage: python -I collect.py <cache_dir> [event_filter]
"""
import sys, os, json, time, hashlib, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone
sys.stdout.reconfigure(encoding="utf-8")
CACHE = sys.argv[1]
ONLY = sys.argv[2] if len(sys.argv) > 2 else None
os.makedirs(CACHE, exist_ok=True)
BASE = "https://api.openf1.org/v1/"
_last = [0.0]


_FF1 = []


def _ff1():
    """2018-2022 sessions come from the FastF1 store (ff1_store.py) when F1_FF1 names it."""
    if not _FF1:
        st = None
        if os.environ.get("F1_FF1"):
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import ff1_store
            st = ff1_store.Store(os.environ["F1_FF1"])
        _FF1.append(st)
    return _FF1[0]


def get(endpoint, **params):
    st = _ff1()
    if st is not None and ((endpoint == "sessions" and int(params.get("year", 9999)) < 2023)
                           or int(params.get("session_key", 0) or 0) >= 2_000_000):
        return st.get(endpoint, **params)
    url = BASE + endpoint + "?" + urllib.parse.urlencode(params, safe="<>:+")
    key = hashlib.md5(url.encode()).hexdigest()
    path = os.path.join(CACHE, key + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    data = None
    for attempt in range(6):
        wait = 2.1 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-analysis-script"})
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                data = []
                break
            print("HTTP", e.code, url, flush=True)
            time.sleep(10 * (attempt + 1))
        except Exception as e:
            print("ERR", e, url, flush=True)
            time.sleep(10 * (attempt + 1))
    if data is None:
        print("GAVE UP", url, flush=True)
        return []
    tmp = f"{path}.{os.getpid()}.tmp"  # write then rename, so a second collector never reads a half-written file
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)
    return data


def get_mv(circuit_key, year):
    path = os.path.join(CACHE, f"mv_{circuit_key}_{year}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    url = f"https://api.multiviewer.app/api/v1/circuits/{circuit_key}/{year}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "f1-analysis-script"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        print("MV fail", circuit_key, year, e)
        data = {}
    json.dump(data, open(path, "w", encoding="utf-8"))
    return data


def iso_add(iso, secs):
    return (datetime.fromisoformat(iso) + timedelta(seconds=secs)).isoformat()


def sessions(year, name):
    return [s for s in get("sessions", year=year, session_name=name) if not s.get("is_cancelled")]


def best_laps_by_team(sk):
    laps = get("laps", session_key=sk)
    drivers = get("drivers", session_key=sk)
    team_of = {d["driver_number"]: d.get("team_name") for d in drivers}
    best = {}
    for l in laps:
        if not l.get("lap_duration") or l.get("is_pit_out_lap") or not l.get("date_start"):
            continue
        t = team_of.get(l["driver_number"])
        if t is None:
            continue
        if t not in best or l["lap_duration"] < best[t]["lap_duration"]:
            best[t] = l
    return best


def best_laps_by_driver(sk):
    best = {}
    for l in get("laps", session_key=sk):
        if not l.get("lap_duration") or l.get("is_pit_out_lap") or not l.get("date_start"):
            continue
        dn = l["driver_number"]
        if dn not in best or l["lap_duration"] < best[dn]["lap_duration"]:
            best[dn] = l
    return best


def collect_quali(sk, full=True):
    best = best_laps_by_team(sk)
    if not full:
        return
    get("session_result", session_key=sk)
    # every driver's best lap (the team's best is among them), for the per-driver view
    for t, l in list(best.items()) + list(best_laps_by_driver(sk).items()):
        a = iso_add(l["date_start"], -2)
        b = iso_add(l["date_start"], l["lap_duration"] + 2)
        dn = l["driver_number"]
        get("car_data", session_key=sk, driver_number=dn, **{"date>": a, "date<": b})
        get("location", session_key=sk, driver_number=dn, **{"date>": a, "date<": b})


def collect_race(sk):
    get("laps", session_key=sk)
    get("drivers", session_key=sk)
    get("stints", session_key=sk)
    get("pit", session_key=sk)
    ov = get("overtakes", session_key=sk)
    # whole-race location for every driver who made an overtake (one request each)
    for dn in sorted({o["overtaking_driver_number"] for o in ov}):
        get("location", session_key=sk, driver_number=dn)


YEARS = [int(y) for y in (sys.argv[3] if len(sys.argv) > 3 else "2023,2024,2025,2026").split(",")]


def main():
    q = {y: {s["circuit_key"]: s for s in sessions(y, "Qualifying")} for y in [YEARS[0] - 1] + YEARS}
    r = {y: {s["circuit_key"]: s for s in sessions(y, "Race")} for y in YEARS}
    now = datetime.now(timezone.utc)
    plan = []
    for y in YEARS:  # every completed race of each season; q_prev = same circuit's qualifying a year earlier
        for ck, s in sorted(r[y].items(), key=lambda kv: kv[1]["date_start"]):
            if datetime.fromisoformat(s["date_end"]) < now:
                plan.append(dict(year=y, ck=ck, name=s["circuit_short_name"], q=q[y].get(ck, {}).get("session_key"),
                                 r=s["session_key"], q_prev=q[y - 1].get(ck, {}).get("session_key"), date=s["date_start"][:10]))
    json.dump(plan, open(os.path.join(CACHE, "plan.json"), "w"), indent=1)
    order = list(reversed(plan)) if ONLY == "REV" else plan
    for p in order:
        if ONLY and ONLY not in ("REV", "FWD") and ONLY not in p["name"]:
            continue
        t = time.time()
        get_mv(p["ck"], p["year"])
        if p["q"]:
            collect_quali(p["q"])
        if p["r"]:
            collect_race(p["r"])
        if p["q_prev"]:
            collect_quali(p["q_prev"], full=False)
        print(f"done {p['year']} {p['name']} in {time.time()-t:.0f}s", flush=True)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()
