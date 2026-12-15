"""F1 2026/2027 circuit and team analysis from OpenF1 timing data.

Inputs : OpenF1 API (laps, car_data, location, stints, pit, overtakes, drivers,
         session_result) and MultiViewer circuit info (corner positions, outline),
         cached as JSON by collect.py.
Outputs: one JSON file per dataset, {rows, meta}, in <out_dir>.
Usage  : F1_SEED=<site data dir> python -I analyze.py <cache_dir> <out_dir> [name_filter]
Incremental: only the plan.json entries marked "full" are analysed from the cache; every other event's rows
come from the published data in F1_SEED, and the season summaries are rebuilt over both.
"""
import sys, os, json, math
from datetime import datetime
import numpy as np
from scipy.interpolate import UnivariateSpline

sys.stdout.reconfigure(encoding="utf-8")
CACHE, OUT = sys.argv[1], sys.argv[2]
ONLY = sys.argv[3] if len(sys.argv) > 3 else None
sys.argv = [sys.argv[0], CACHE]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect  # noqa: E402  (shared cached fetcher)
get, get_mv = collect.get, collect.get_mv


class Missing(Exception):
    pass


if os.environ.get("F1_OFFLINE"):  # preview mode: skip events whose data is not cached yet
    import hashlib, urllib.parse

    def get(endpoint, **params):
        url = collect.BASE + endpoint + "?" + urllib.parse.urlencode(params, safe="<>:+")
        if endpoint != "session_result" and not os.path.exists(os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest() + ".json")):
            raise Missing(url)
        return collect.get(endpoint, **params)
os.makedirs(OUT, exist_ok=True)
G = 9.81
KSIGN = 1.0             # sign so that ks > 0 means a left-hand bend (checked on a clockwise and an anticlockwise circuit)
FUEL_KG = 70.0         # assumed 2026 race fuel load (kg); 2025 races use 100 kg
FUEL_S_PER_KG = 0.03    # rule-of-thumb lap-time cost of fuel mass (s per kg)

KO_NAME = {
    "Melbourne": "호주 · 앨버트 파크", "Shanghai": "중국 · 상하이", "Suzuka": "일본 · 스즈카",
    "Miami": "마이애미", "Montreal": "캐나다 · 몬트리올", "Monte Carlo": "모나코",
    "Catalunya": "바르셀로나-카탈루냐", "Spielberg": "오스트리아 · 레드불 링", "Silverstone": "영국 · 실버스톤",
    "Spa-Francorchamps": "벨기에 · 스파", "Hungaroring": "헝가리 · 헝가로링", "Zandvoort": "네덜란드 · 잔드보르트",
    "Monza": "이탈리아 · 몬차", "Madring": "스페인 · 마드링(마드리드)", "Baku": "아제르바이잔 · 바쿠",
    "Kuala Lumpur": "말레이시아 · 세팡(바레인 대체)", "Singapore": "싱가포르 · 마리나 베이", "Austin": "미국 · COTA",
    "Mexico City": "멕시코시티", "Interlagos": "브라질 · 인테를라고스", "Sakhir": "바레인 · 사키르",
    "Jeddah": "사우디 · 제다", "Las Vegas": "라스베이거스", "Lusail": "카타르 · 루사일",
    "Yas Marina Circuit": "아부다비 · 야스 마리나", "Imola": "이탈리아 · 이몰라",
    "Portimao": "포르투갈 · 포르티망", "Istanbul": "튀르키예 · 이스탄불",
    # 2018-2022 (FastF1); "II" = the second race at one circuit in a season
    "Paul Ricard": "프랑스 · 폴 리카르", "Hockenheim": "독일 · 호켄하임", "Sochi": "러시아 · 소치",
    "Mugello": "이탈리아 · 무젤로", "Nürburgring": "독일 · 뉘르부르크링", "Algarve": "포르투갈 · 포르티망",
    "Spielberg II": "오스트리아 · 레드불 링 (두 번째 경기)", "Silverstone II": "영국 · 실버스톤 (두 번째 경기)",
    "Sakhir Outer Track": "바레인 · 사키르 바깥 코스", "Losail": "카타르 · 루사일",
}
# Jolpica/Ergast circuitId -> OpenF1 circuit_short_name (to borrow earlier-year poles from the records data)
CID = {"albert_park": "Melbourne", "shanghai": "Shanghai", "suzuka": "Suzuka", "miami": "Miami", "villeneuve": "Montreal",
       "monaco": "Monte Carlo", "catalunya": "Catalunya", "red_bull_ring": "Spielberg", "silverstone": "Silverstone",
       "spa": "Spa-Francorchamps", "hungaroring": "Hungaroring", "zandvoort": "Zandvoort", "monza": "Monza",
       "madring": "Madring", "baku": "Baku", "sepang": "Kuala Lumpur", "marina_bay": "Singapore", "americas": "Austin",
       "rodriguez": "Mexico City", "interlagos": "Interlagos", "bahrain": "Sakhir", "jeddah": "Jeddah",
       "vegas": "Las Vegas", "losail": "Lusail", "yas_marina": "Yas Marina Circuit", "imola": "Imola",
       "portimao": "Portimao", "istanbul": "Istanbul",
       "ricard": "Paul Ricard", "hockenheimring": "Hockenheim", "sochi": "Sochi", "mugello": "Mugello", "nurburgring": "Nürburgring"}
# 2027 calendar (formula1.com, 16 Sep 2026): circuits by OpenF1 short name, with round
CAL27 = {"Sakhir": 1, "Jeddah": 2, "Melbourne": 3, "Suzuka": 4, "Shanghai": 5, "Miami": 6, "Montreal": 7,
         "Monte Carlo": 8, "Portimao": 9, "Silverstone": 10, "Spielberg": 11, "Spa-Francorchamps": 12,
         "Hungaroring": 13, "Monza": 14, "Madring": 15, "Baku": 16, "Istanbul": 17, "Singapore": 18,
         "Austin": 19, "Mexico City": 20, "Interlagos": 21, "Las Vegas": 22, "Lusail": 23, "Yas Marina Circuit": 24}
# 2026 calendar as raced (formula1.com results): Bahrain moved to Sepang, Saudi cancelled
CAL26 = {"Melbourne": 1, "Shanghai": 2, "Suzuka": 3, "Miami": 4, "Montreal": 5, "Monte Carlo": 6, "Catalunya": 7,
         "Spielberg": 8, "Silverstone": 9, "Spa-Francorchamps": 10, "Hungaroring": 11, "Zandvoort": 12, "Monza": 13,
         "Madring": 14, "Baku": 15, "Kuala Lumpur": 16, "Singapore": 17, "Austin": 18, "Mexico City": 19,
         "Interlagos": 20, "Las Vegas": 21, "Lusail": 22, "Yas Marina Circuit": 23}


def ts(iso):
    return datetime.fromisoformat(iso).timestamp()


def fmt_lap(sec):
    if sec is None or not np.isfinite(sec):
        return None
    m = int(sec // 60)
    return f"{m}:{sec - 60 * m:06.3f}"


# ---------------------------------------------------------------- telemetry
def lap_trace(sk, lap):
    """Smoothed path + speed for one lap -> dict of numpy arrays on a 0.05 s grid."""
    a = collect.iso_add(lap["date_start"], -2)
    b = collect.iso_add(lap["date_start"], lap["lap_duration"] + 2)
    dn = lap["driver_number"]
    car = get("car_data", session_key=sk, driver_number=dn, **{"date>": a, "date<": b})
    loc = get("location", session_key=sk, driver_number=dn, **{"date>": a, "date<": b})
    if len(car) < 50 or len(loc) < 50:
        return None
    car = sorted(car, key=lambda r: r["date"]); loc = sorted(loc, key=lambda r: r["date"])
    # frozen feed: throttle/brake read 104 while the car-data stream is dropped -> drop those samples
    car = [r for r in car if (r.get("throttle") or 0) <= 100 and (r.get("brake") or 0) <= 100]
    if len(car) < 30:
        return None
    t0 = ts(lap["date_start"]); t1 = t0 + lap["lap_duration"]
    tc = np.array([ts(r["date"]) for r in car]); vc = np.array([r["speed"] for r in car], float)
    thr = np.array([r["throttle"] or 0 for r in car], float); brk = np.array([r["brake"] or 0 for r in car], float)
    tl = np.array([ts(r["date"]) for r in loc]); xl = np.array([r["x"] for r in loc], float) / 10
    yl = np.array([r["y"] for r in loc], float) / 10
    keep = np.r_[True, np.diff(tl) > 1e-3]
    tl, xl, yl = tl[keep], xl[keep], yl[keep]
    keep = np.r_[True, np.diff(tc) > 1e-3]
    tc, vc, thr, brk = tc[keep], vc[keep], thr[keep], brk[keep]
    sig = 1.2  # metres of position noise assumed for the smoothing spline
    sx = UnivariateSpline(tl, xl, k=4, s=len(tl) * sig ** 2)
    sy = UnivariateSpline(tl, yl, k=4, s=len(tl) * sig ** 2)
    t = np.arange(t0, t1, 0.05)
    x, y = sx(t), sy(t)
    dx, dy, ddx, ddy = sx.derivative(1)(t), sy.derivative(1)(t), sx.derivative(2)(t), sy.derivative(2)(t)
    kappa = (dx * ddy - dy * ddx) / np.maximum((dx * dx + dy * dy) ** 1.5, 1e-6)
    v = np.interp(t, tc, vc) / 3.6
    gap = np.minimum(np.abs(t[:, None] - tc[None, :]).min(axis=1), 9) if len(tc) < 4000 else np.zeros_like(t)
    valid = gap <= 0.8
    v[~valid] = np.nan
    alat = np.clip(np.abs(v * v * kappa) / G, 0, 8)
    # longitudinal: derivative of a smoothed measured speed
    sv = UnivariateSpline(tc, vc / 3.6, k=3, s=len(tc) * 0.5 ** 2)
    along = sv.derivative(1)(t) / G
    along[~valid] = np.nan
    s = np.r_[0, np.cumsum(np.hypot(np.diff(x), np.diff(y)))]
    m = (tc >= t0) & (tc <= t1)
    ml = (tl >= t0) & (tl <= t1)
    return dict(t=t - t0, x=x, y=y, s=s, v=v * 3.6, coverage=float(valid.mean()), alat=alat, along=along, kappa=np.abs(kappa),
                ks=kappa * KSIGN, thr=np.interp(t, tc, thr), rx=xl[ml], ry=yl[ml],
                full_throttle=float(np.mean(thr[m] >= 99)) if m.any() else None,
                brake_frac=float(np.mean(brk[m] > 0)) if m.any() else None)


# minimum car weight with driver (kg) by season, plus ~10 kg of qualifying fuel
MASS = {2018: 733, 2019: 743, 2020: 746, 2021: 752, 2022: 798, 2023: 798, 2024: 798, 2025: 800, 2026: 768}
TREAD = {2026: (280, 375)}  # front, rear tyre width (mm); 305 / 405 before 2026
SIM_DS = 5.0  # metres between track points handed to the lap simulator


def car_mass(season):
    return MASS.get(season, MASS[max(MASS)] if season > max(MASS) else 800) + 10  # later seasons: the latest value


def wheel_loads(tr, season):
    """Estimated share of tyre work done by each wheel over one lap (FL, FR, RL, RR, % of the total).
    Not a measurement: a quasi-static load model on the measured speed and path.
      vertical load per wheel = static weight + downforce (front 45 %), shifted to the outside wheels by
      cornering (centre of gravity 0.30 m, track 1.6 m) and to the front or rear by braking/accelerating (wheelbase 3.6 m);
      cornering and braking forces are shared in proportion to vertical load, driving force only by the rear wheels;
      tyre work ~ force^2 / load x speed (a more loaded tyre slides less for the same force)."""
    m = car_mass(season)
    v = tr["v"] / 3.6
    ok = ~np.isnan(v) & ~np.isnan(tr["along"])
    if ok.mean() < 0.8:
        return None
    v, ay, ax = v[ok], (v[ok] ** 2) * tr["ks"][ok], tr["along"][ok] * G
    ay = np.clip(ay, -6 * G, 6 * G); ax = np.clip(ax, -6 * G, 3 * G)
    h, track, wb, front, cla, cda = 0.30, 1.6, 3.6, 0.45, 4.5, 1.2
    fz = m * G + 0.5 * 1.2 * cla * v * v
    dlat = m * ay * h / track / 2          # per axle; ay > 0 = left bend -> right-hand wheels loaded
    dlon = m * ax * h / wb / 2             # per wheel; ax > 0 = accelerating -> rear loaded
    Fz = np.c_[fz * front / 2 - dlat - dlon, fz * front / 2 + dlat - dlon,
               fz * (1 - front) / 2 - dlat + dlon, fz * (1 - front) / 2 + dlat + dlon]
    Fz = np.maximum(Fz, 0.05 * m * G / 4)
    share = Fz / Fz.sum(axis=1, keepdims=True)
    Fy = np.abs(m * ay)[:, None] * share
    drive = np.maximum(m * ax + 0.5 * 1.2 * cda * v * v, 0)
    brake = np.maximum(-m * ax - 0.5 * 1.2 * cda * v * v, 0)
    rear = Fz[:, 2:] / Fz[:, 2:].sum(axis=1, keepdims=True)
    Fx = brake[:, None] * share
    Fx[:, 2:] += drive[:, None] * rear
    work = ((Fy ** 2 + Fx ** 2) / Fz * v[:, None]).sum(axis=0)
    lat_part = ((Fy ** 2) / Fz * v[:, None]).sum() / max(work.sum(), 1e-9)
    fw, rw = TREAD.get(season, TREAD[max(TREAD)] if season > max(TREAD) else (305, 405))
    work = work / np.array([fw, fw, rw, rw])   # spread over the tyre's width: the wider rear tyre wears slower for the same work
    pct = work / work.sum() * 100
    return dict(fl=round(float(pct[0]), 1), fr=round(float(pct[1]), 1), rl=round(float(pct[2]), 1), rr=round(float(pct[3]), 1),
                top=["FL", "FR", "RL", "RR"][int(np.argmax(pct))], corner_pct=round(float(lat_part) * 100))


def sim_curvature(tr):
    """Track curvature every SIM_DS metres for the lap simulator: heading change of the path smoothed over ~45 m,
    capped where the real car's speed shows the bend cannot have been that tight (no car corners above 6 g)."""
    from scipy.signal import savgol_filter
    grid = np.arange(0, tr["s"][-1], SIM_DS)
    xs = savgol_filter(np.interp(grid, tr["s"], tr["x"]), 9, 3, mode="wrap")
    ys = savgol_filter(np.interp(grid, tr["s"], tr["y"]), 9, 3, mode="wrap")
    head = np.unwrap(np.arctan2(np.gradient(ys), np.gradient(xs)))
    k = savgol_filter(np.gradient(head) / SIM_DS, 7, 2, mode="wrap") * KSIGN
    vv = tr["v"].copy(); okv = ~np.isnan(vv)
    v = np.interp(grid, tr["s"], np.interp(tr["s"], tr["s"][okv], vv[okv]))
    kmax = 6 * G / np.maximum(v / 3.6, 10) ** 2
    return np.clip(k, -kmax, kmax), v


ACC_BINS = list(range(200, 290, 10))


def acc_bins(tr):
    """Mean longitudinal acceleration (g) at full throttle in 10 km/h speed bands from 200 to 290 km/h."""
    v, a, th = tr["v"], tr["along"], tr["thr"]
    out = {}
    for b in ACC_BINS:
        m = (th >= 98) & (v >= b) & (v < b + 10) & ~np.isnan(a)
        if m.sum() >= 4:
            out[b] = float(np.mean(a[m]))
    return out


def project(trace, px, py):
    d = np.hypot(trace["x"] - px, trace["y"] - py)
    i = int(np.argmin(d))
    return trace["s"][i], float(d[i])


def corner_metrics(trace, corners):
    """Min speed per corner, searched between the midpoints to the neighbouring corners (max 120 m)."""
    out = {}
    L = trace["s"][-1]
    proj = []
    for c in corners:
        sc, d = project(trace, c["px"], c["py"])
        if d <= 80:
            proj.append((c["number"], sc))
    proj.sort(key=lambda p: p[1])
    c_xy = {c["number"]: (c["px"], c["py"]) for c in corners}
    for k, (num, sc) in enumerate(proj):
        prev_s = proj[k - 1][1] if len(proj) > 1 else sc - 240
        next_s = proj[(k + 1) % len(proj)][1] if len(proj) > 1 else sc + 240
        back = min(((sc - prev_s) % L) / 2, 120) if len(proj) > 1 else 120
        fwd = min(((next_s - sc) % L) / 2, 120) if len(proj) > 1 else 120
        ds = (trace["s"] - sc + L / 2) % L - L / 2
        w = np.where((ds >= -max(back, 15)) & (ds <= max(fwd, 15)))[0]
        if len(w) == 0:
            continue
        vw = trace["v"][w]
        if np.isnan(vw).mean() > 0.2:
            continue
        i = w[int(np.nanargmin(vw))]
        j = int(np.argmin(np.hypot(trace["x"] - c_xy[num][0], trace["y"] - c_xy[num][1])))
        if np.isnan(trace["v"][j]):
            continue
        # exit acceleration: speed gained over the 1.5 s after the slowest point (grid step 0.05 s)
        n = len(trace["v"]); a = i + 30
        exit_g = float((trace["v"][a] - trace["v"][i]) / 3.6 / 1.5 / G) if a < n and not np.isnan(trace["v"][a]) else None
        # braking: speed shed and peak deceleration in the 3 s before the slowest point
        b0 = max(0, i - 60)
        pre, apre = trace["v"][b0:i], trace["along"][b0:i]
        drop = float(np.nanmax(pre) - trace["v"][i]) if i - b0 >= 20 and not np.all(np.isnan(pre)) else 0.0
        brake_pk = float(min(-np.nanmin(apre), 6.0)) if i - b0 >= 20 and not np.all(np.isnan(apre)) else None
        out[num] = dict(s=float(sc), vmin=float(trace["v"][i]), vapex=float(trace["v"][j]),
                        ax=float(trace["x"][j]), ay=float(trace["y"][j]), exit_g=exit_g, drop=drop, brake_pk=brake_pk)
    return out


def detect_corners(tr):
    """Corner list from one lap trace: speed minima (>= 20 km/h dip) plus tight high-speed bends (radius < 350 m)."""
    from scipy.signal import find_peaks
    v = tr["v"].copy()
    ok = ~np.isnan(v)
    v[~ok] = np.interp(np.flatnonzero(~ok), np.flatnonzero(ok), v[ok]) if (~ok).any() and ok.any() else v[~ok]
    vmins, _ = find_peaks(-v, prominence=20, distance=40)
    k = np.convolve(tr["kappa"], np.ones(15) / 15, mode="same")
    # thresholds chosen so the counts land near the official numbering on circuits that have one
    # (Madring 21 vs 22, Baku 19 vs 20, Sepang 17 vs 15)
    bends, _ = find_peaks(k, height=1 / 250, distance=40)
    idx = sorted(set(int(i) for i in vmins))
    for b in bends:
        if all(abs(tr["s"][b] - tr["s"][i]) > 140 for i in idx):
            idx.append(int(b))
    idx = sorted(i for i in idx if 30 < tr["s"][i] < tr["s"][-1] - 30)
    return [dict(number=n + 1, letter="", px=float(tr["x"][i]), py=float(tr["y"][i])) for n, i in enumerate(idx)]


def fit_circle(px, py):
    """Algebraic (Kasa) circle fit -> radius in metres, rms residual."""
    A = np.c_[px, py, np.ones_like(px)]
    bb = px * px + py * py
    sol, *_ = np.linalg.lstsq(A, bb, rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    r = math.sqrt(max(sol[2] + cx * cx + cy * cy, 0))
    res = float(np.sqrt(np.mean((np.hypot(px - cx, py - cy) - r) ** 2)))
    return r, res


def apex_radius(traces, ax, ay, v_kmh):
    """Radius of the racing line at an apex, from all teams' raw position points pooled."""
    w = min(max(v_kmh / 3.6 * 0.6, 20), 60)
    xs, ys = [], []
    for tr in traces:
        m = np.hypot(tr["rx"] - ax, tr["ry"] - ay) <= w
        xs.append(tr["rx"][m]); ys.append(tr["ry"][m])
    xs, ys = np.concatenate(xs), np.concatenate(ys)
    if len(xs) < 12:
        return None
    r, res = fit_circle(xs - ax, ys - ay)
    if r < 8 or res > 4:
        return None
    return r


# ---------------------------------------------------------------- per-event
def best_by_team(laps, team_of):
    best = {}
    for l in laps:
        if not l.get("lap_duration") or l.get("is_pit_out_lap") or not l.get("date_start"):
            continue
        tm = team_of.get(l["driver_number"])
        if tm and (tm not in best or l["lap_duration"] < best[tm]["lap_duration"]):
            best[tm] = l
    return best


def official_pole(sk):
    res = get("session_result", session_key=sk)
    for r in res:
        if r.get("position") == 1:
            dur = r.get("duration")
            if isinstance(dur, list):
                vals = [d for d in dur if d]
                return (min(vals) if vals else None), r.get("driver_number")
            return dur, r.get("driver_number")
    return None, None


def quali(p):
    sk = p["q"]
    laps = get("laps", session_key=sk)
    drivers = get("drivers", session_key=sk)
    team_of = {d["driver_number"]: d.get("team_name") for d in drivers}
    colour = {d.get("team_name"): "#" + (d.get("team_colour") or "888888") for d in drivers}
    name_of = {d["driver_number"]: d.get("name_acronym") for d in drivers}
    best = best_by_team(laps, team_of)
    if not best:  # OpenF1 has no lap timing for a few sessions (e.g. Baku 2025 qualifying)
        return None
    pole_t, pole_dn = official_pole(sk)
    lap_min = min(l["lap_duration"] for l in best.values())
    if not pole_t or abs(pole_t - lap_min) > 3:
        pole_t = lap_min
    secs = [[l.get(f"duration_sector_{i}") for l in laps if l.get(f"duration_sector_{i}")] for i in (1, 2, 3)]
    ideal = sum(min(s) for s in secs) if all(secs) else None
    st = {}
    for l in laps:
        tm = team_of.get(l["driver_number"])
        if tm and l.get("st_speed"):
            st[tm] = max(st.get(tm, 0), l["st_speed"])
    mv = get_mv(p["ck"], p["year"])
    rot = float(mv.get("rotation") or 0)
    corners = [dict(number=c["number"], letter=c.get("letter") or "", px=c["trackPosition"]["x"] / 10,
                    py=c["trackPosition"]["y"] / 10) for c in (mv.get("corners") or [])]
    teams = {}
    traces = {}
    for tm, l in best.items():
        tr = lap_trace(sk, l)
        if tr is not None:
            traces[tm] = tr
    auto = False
    if not corners and traces:  # no MultiViewer corner list (e.g. Sepang 2026) -> detect corners on the fastest well-covered trace
        cand = [k for k in traces if traces[k]["coverage"] >= 0.9] or list(traces)
        corners = detect_corners(traces[min(cand, key=lambda k: best[k]["lap_duration"])])
        auto = True
    for tm, tr in traces.items():
        l = best[tm]
        teams[tm] = dict(lap=l["lap_duration"], driver=name_of.get(l["driver_number"]), st=st.get(tm),
                         vmax=float(np.nanmax(tr["v"])), ft=tr["full_throttle"], corners=corner_metrics(tr, corners),
                         brake_g=float(-np.nanmin(tr["along"])), cov=tr["coverage"], colour=colour.get(tm), acc=acc_bins(tr))
    # every driver's own best lap (the per-driver view); the team's best lap trace is reused
    best_d, st_d = {}, {}
    for l in laps:
        if l.get("st_speed"):
            st_d[l["driver_number"]] = max(st_d.get(l["driver_number"], 0), l["st_speed"])
        if not l.get("lap_duration") or l.get("is_pit_out_lap") or not l.get("date_start"):
            continue
        dn = l["driver_number"]
        if dn not in best_d or l["lap_duration"] < best_d[dn]["lap_duration"]:
            best_d[dn] = l
    drivers_m = {}
    for dn, l in best_d.items():
        tm = team_of.get(dn)
        if tm is None:
            continue
        if tm in traces and best.get(tm) is l:
            tr = traces[tm]
        else:
            try:
                tr = lap_trace(sk, l)
            except Missing:
                tr = None
        if tr is None:
            continue
        drivers_m[dn] = dict(lap=l["lap_duration"], driver=name_of.get(dn), team=tm, st=st_d.get(dn),
                             vmax=float(np.nanmax(tr["v"])), ft=tr["full_throttle"], corners=corner_metrics(tr, corners),
                             brake_g=float(-np.nanmin(tr["along"])), cov=tr["coverage"], colour=colour.get(tm), acc=acc_bins(tr))
    good = [k for k in teams if teams[k]["cov"] >= 0.9]
    ref_team = min(good or list(teams), key=lambda k: teams[k]["lap"]) if teams else None
    if ref_team:
        for num, m in teams[ref_team]["corners"].items():
            R = apex_radius(list(traces.values()), m["ax"], m["ay"], m["vapex"])
            for t in list(teams.values()) + list(drivers_m.values()):
                if num in t["corners"]:
                    t["corners"][num]["radius"] = R
    prev = None
    if p.get("q_prev"):
        prev, _ = official_pole(p["q_prev"])
        if not prev:
            pl = [l["lap_duration"] for l in get("laps", session_key=p["q_prev"]) if l.get("lap_duration")]
            prev = min(pl) if pl else None
    fastest = lap_min
    return dict(pole=pole_t, pole_driver=name_of.get(pole_dn), pole_team=team_of.get(pole_dn), ideal=ideal, teams=teams, drivers=drivers_m,
                ref=ref_team, auto=auto,
                fastest=fastest, mixed=bool(pole_t - fastest > 0.4),
                trace=traces.get(ref_team), corners=corners, rot=rot, mv=mv, prev_pole=prev,
                st_max=max(st.values()) if st else None)


def race(p, qd):
    sk = p["r"]
    laps = get("laps", session_key=sk)
    drivers = get("drivers", session_key=sk)
    team_of = {d["driver_number"]: d.get("team_name") for d in drivers}
    stints = get("stints", session_key=sk)
    pits = get("pit", session_key=sk)
    ovs = get("overtakes", session_key=sk)
    res = get("session_result", session_key=sk)
    name_of = {d["driver_number"]: d.get("name_acronym") for d in drivers}
    winner = next((r["driver_number"] for r in res if r.get("position") == 1), None)
    nlaps = max((l["lap_number"] for l in laps if l.get("lap_duration")), default=0)
    # lap start times per driver
    lap_t = {}
    for l in laps:
        if l.get("date_start"):
            lap_t.setdefault(l["driver_number"], []).append((ts(l["date_start"]), l["lap_number"],
                                                              l.get("lap_duration")))
    for v in lap_t.values():
        v.sort()
    last_t = {dn: v[-1][0] + (v[-1][2] or 0) for dn, v in lap_t.items()}

    def lap_at(dn, t):
        n = None
        for t0, ln, _ in lap_t.get(dn, []):
            if t0 <= t:
                n = ln
        return n

    pit_win = {}
    for pt in pits:
        if pt.get("date"):
            t = ts(pt["date"]); dur = pt.get("lane_duration") or pt.get("pit_duration") or 25
            pit_win.setdefault(pt["driver_number"], []).append((t - 15, t + dur + 25))

    def in_pit(dn, t):
        return any(a <= t <= b for a, b in pit_win.get(dn, []))

    # where each pass happened: both cars' track progress, find where the order flipped
    tr = qd["trace"] if qd else None
    L = float(tr["s"][-1]) if tr is not None else None
    corner_s, tree = [], None
    if tr is not None:
        from scipy.spatial import cKDTree
        tree = cKDTree(np.c_[tr["x"], tr["y"]])
        for c in qd["corners"]:
            sc, d = project(tr, c["px"], c["py"])
            if d < 80:
                corner_s.append((c["number"], sc))
    loc_cache = {}

    def track(dn):
        if dn not in loc_cache:
            rows = get("location", session_key=sk, driver_number=dn) if tree is not None else []
            if rows:
                arr = np.array([(ts(r["date"]), r["x"] / 10, r["y"] / 10) for r in rows])
                arr = arr[np.argsort(arr[:, 0])]
                d, i = tree.query(arr[:, 1:3])
                loc_cache[dn] = (arr[:, 0], tr["s"][i], d, arr[:, 1], arr[:, 2])
            else:
                loc_cache[dn] = None
        return loc_cache[dn]

    def window(dn, t0, t1):
        tk = track(dn)
        if tk is None:
            return None
        T, S_, D, X, Y = tk
        m = (T >= t0) & (T <= t1)
        if m.sum() < 6:
            return None
        return T[m], np.unwrap(S_[m], period=L), D[m], X[m], Y[m]

    counts = {"track": 0, "lap1": 0, "pit": 0, "retire": 0, "offtrack": 0, "located": 0}
    by_corner = {}
    pts = []
    for o in ovs:
        t = ts(o["date"]); a, b = o["overtaking_driver_number"], o["overtaken_driver_number"]
        if in_pit(a, t) or in_pit(b, t):
            counts["pit"] += 1; continue
        if last_t.get(b, 1e18) < t + 60 and b != winner:
            counts["retire"] += 1; continue
        ln = lap_at(a, t)
        if ln is None or ln <= 1:
            counts["lap1"] += 1; continue
        counts["track"] += 1
        if tr is None or not corner_s:
            continue
        wa, wb = window(a, t - 25, t + 3), window(b, t - 25, t + 3)
        if wa is None or wb is None:
            continue
        g0, g1 = max(wa[0][0], wb[0][0]), min(wa[0][-1], wb[0][-1])
        if g1 - g0 < 3:
            continue
        grid = np.arange(g0, g1, 0.1)
        sa, sb = np.interp(grid, wa[0], wa[1]), np.interp(grid, wb[0], wb[1])
        gap = sa - sb
        gap -= np.round(gap[-1] / L) * L
        flips = np.where((gap[:-1] < 0) & (gap[1:] >= 0))[0]
        if len(flips) == 0:
            continue
        j = flips[-1]
        tc = grid[j]
        s_pass = float(sb[j] % L)
        dist_off = float(np.interp(tc, wa[0], wa[2]))
        if dist_off > 40:
            counts["offtrack"] += 1; continue
        x = float(np.interp(tc, wa[0], wa[3])); y = float(np.interp(tc, wa[0], wa[4]))
        # a pass belongs to the corner the cars are heading into, unless it finished within 50 m after a corner
        behind = [cs for cs in corner_s if (s_pass - cs[1]) % L <= 50]
        best_c = (min(behind, key=lambda cs: (s_pass - cs[1]) % L) if behind
                  else min(corner_s, key=lambda cs: (cs[1] - s_pass) % L))[0]
        counts["located"] += 1
        by_corner[best_c] = by_corner.get(best_c, 0) + 1
        pts.append((round(x, 1), round(y, 1), best_c, ln, a, b))
    # tyre degradation
    lap_by = {(l["driver_number"], l["lap_number"]): l for l in laps}
    allv = [l["lap_duration"] for l in laps if l.get("lap_duration") and l["lap_number"] > 1]
    med = float(np.median(allv)) if allv else None
    wet_laps = sum((s["lap_end"] - s["lap_start"] + 1) for s in stints
                   if s.get("compound") in ("INTERMEDIATE", "WET") and s.get("lap_end") and s.get("lap_start"))
    tot_laps = sum((s["lap_end"] - s["lap_start"] + 1) for s in stints if s.get("lap_end") and s.get("lap_start"))
    wet = tot_laps > 0 and wet_laps / tot_laps > 0.2
    fuel_total = FUEL_KG if p["year"] >= 2026 else 100.0
    fuel_gain = FUEL_S_PER_KG * fuel_total / max(nlaps, 1)
    degs = []
    for s_ in stints:
        cmpd = s_.get("compound")
        if cmpd not in ("SOFT", "MEDIUM", "HARD") or not s_.get("lap_start") or not s_.get("lap_end"):
            continue
        xs, ys = [], []
        for ln in range(s_["lap_start"] + 1, s_["lap_end"]):  # drop out-lap and in-lap
            l = lap_by.get((s_["driver_number"], ln))
            if not l or not l.get("lap_duration") or l.get("is_pit_out_lap") or ln <= 1:
                continue
            if med and l["lap_duration"] > med * 1.07:
                continue
            xs.append((s_.get("tyre_age_at_start") or 0) + ln - s_["lap_start"]); ys.append(l["lap_duration"])
        if len(xs) >= 6:
            xs, ys = np.array(xs, float), np.array(ys, float)
            k, c0 = np.polyfit(xs, ys, 1)
            resid = ys - (k * xs + c0)
            ok = np.abs(resid) < 3 * max(resid.std(), 0.05)
            if ok.sum() >= 6:
                k, c0 = np.polyfit(xs[ok], ys[ok], 1)
            degs.append(dict(compound=cmpd, team=team_of.get(s_["driver_number"]), deg=float(k + fuel_gain),
                             laps=int(s_["lap_end"] - s_["lap_start"] + 1)))
    return dict(counts=counts, by_corner=by_corner, pts=pts, degs=degs, wet=wet, laps=nlaps,
                winner=name_of.get(winner), winner_team=team_of.get(winner), fuel_gain=fuel_gain, names=name_of, team_of=team_of,
                n_overtakes_raw=len(ovs))


# ---------------------------------------------------------------- run all
def classify(v):
    return "저속" if v < 125 else ("중속" if v < 205 else "고속")


def perf_rows(cars, cm, fastest, season):
    """Per-car metrics for one qualifying, each relative to the other cars in `cars` (key -> car dict).
    pu_dg / pu_kw: full-throttle acceleration at 200-290 km/h above the field median, in g and as the extra
    power that acceleration needs (mass x speed x acceleration) -- an engine-power-minus-drag estimate."""
    field = {}
    for t in cars.values():
        for num, c in t["corners"].items():
            field.setdefault(num, []).append(c["vmin"])
    accf = {}
    for b in ACC_BINS:
        vals = [t["acc"][b] for t in cars.values() if b in t["acc"]]
        if len(vals) >= 3:
            accf[b] = float(np.median(vals))
    m = car_mass(season)
    out = {}
    for k, t in cars.items():
        d = {"저속": [], "중속": [], "고속": []}
        hg, trac, brk = [], [], []
        for num, c in t["corners"].items():
            if num in cm:
                d[cm[num]["cls"]].append(c["vmin"] - float(np.mean(field[num])))
                if cm[num]["cls"] == "저속" and c.get("exit_g") is not None:
                    trac.append(c["exit_g"])
                if c.get("drop", 0) >= 80 and c.get("brake_pk") is not None:
                    brk.append(c["brake_pk"])
                if cm[num]["cls"] == "고속" and cm[num]["radius"]:
                    hg.append(min((c["vapex"] / 3.6) ** 2 / cm[num]["radius"] / G, 7.0))
        dg = [(b, t["acc"][b] - accf[b]) for b in accf if b in t["acc"]]
        mean = lambda v, n: round(float(np.mean(v)), n) if v else None
        out[k] = dict(lap=round(t["lap"], 3), gap_pct=round((t["lap"] / fastest - 1) * 100, 2),
                      st=t["st"], vmax=round(t["vmax"]), full_throttle=round((t["ft"] or 0) * 100, 1),
                      low=mean(d["저속"], 1), mid=mean(d["중속"], 1), high=mean(d["고속"], 1),
                      high_g=mean(hg, 1), traction_g=mean(trac, 2), brake_g=mean(brk, 2),
                      pu_dg=mean([x for _, x in dg], 3) if len(dg) >= 3 else None,
                      pu_kw=mean([m * (b + 5) / 3.6 * x * G / 1000 for b, x in dg], 1) if len(dg) >= 3 else None)
    return out


def main():
    plan = json.load(open(os.path.join(CACHE, "plan.json"), encoding="utf-8"))
    plan = [p for p in plan if p.get("full")]
    new_keys = {(p["year"], p["name"]) for p in plan}
    circuits, corners_rows, tyres_rows, team_ev, overtake_pts, outlines = [], [], [], [], [], []
    driver_ev, wheels, sim_tr = [], [], []
    for p in plan:
        if ONLY and not any(o in p["name"] for o in ONLY.split(",")):
            continue
        print("analysing", p["year"], p["name"], flush=True)
        try:
            qd = quali(p) if p["q"] else None
            rd = race(p, qd) if p["r"] else None
        except Missing as e:
            print("  not cached yet, skipped:", str(e)[:110], flush=True)
            continue
        name = p["name"]
        season = p["year"]
        tr = qd["trace"] if qd else None
        # corners
        cm = {}
        if qd and qd["ref"]:
            ref = qd["teams"][qd["ref"]]["corners"]
            for num, m in ref.items():
                vm = [t["corners"][num]["vmin"] for t in qd["teams"].values() if num in t["corners"]]
                R = m.get("radius")
                g = min((m["vapex"] / 3.6) ** 2 / R / G, 7.0) if R else None
                cm[num] = dict(vmin=m["vmin"], vapex=m["vapex"], vmin_best=max(vm), radius=R, glat=g, cls=classify(m["vmin"]), s=m["s"])
        ov = rd["by_corner"] if rd else {}
        for num, m in sorted(cm.items()):
            corners_rows.append(dict(season=season, circuit=name, corner=int(num), cls=m["cls"], vmin=round(m["vmin"], 1), vapex=round(m["vapex"], 1),
                                     vmin_best=round(m["vmin_best"], 1), glat=round(m["glat"], 1) if m["glat"] else None,
                                     radius_m=round(m["radius"]) if m["radius"] else None,
                                     dist_m=round(m["s"]), overtakes=ov.get(num, 0)))
        # team and driver per-event
        if qd:
            for tm, mrow in perf_rows(qd["teams"], cm, qd["fastest"], season).items():
                t = qd["teams"][tm]
                tdeg = [x["deg"] for x in (rd["degs"] if rd and not rd["wet"] else []) if x["team"] == tm]
                team_ev.append(dict(season=season, circuit=name, team=tm, colour=t["colour"], driver=t["driver"], **mrow,
                                    deg=round(float(np.median(tdeg)), 3) if tdeg else None))
            dm = qd["drivers"]
            for dn, mrow in perf_rows(dm, cm, qd["fastest"], season).items():
                t = dm[dn]
                mate = [o for k, o in dm.items() if k != dn and o["team"] == t["team"]]
                driver_ev.append(dict(season=season, circuit=name, key=f"{season}|{name}|{t['driver']}", driver=t["driver"],
                                      team=t["team"], colour=t["colour"], **mrow,
                                      mate=mate[0]["driver"] if mate else None,
                                      mate_gap=round((t["lap"] / mate[0]["lap"] - 1) * 100, 3) if mate else None))
            wl = wheel_loads(tr, season) if tr is not None else None
            if wl:
                wheels.append(dict(season=season, circuit=name, key=f"{season}|{name}", **wl))
            if tr is not None and tr["coverage"] >= 0.85:  # track shape for the lap simulator (sim.py): curvature every 5 m
                ksim, vsim = sim_curvature(tr)
                sim_tr.append(dict(season=season, circuit=name, ds=SIM_DS, length=float(tr["s"][-1]),
                                   k=[round(float(x), 6) for x in ksim], v=[round(float(x), 1) for x in vsim],
                                   lap=float(qd["teams"][qd["ref"]]["lap"]), team=qd["ref"]))
        # tyres
        if rd:
            for cmpd in ("SOFT", "MEDIUM", "HARD"):
                ds = [x for x in rd["degs"] if x["compound"] == cmpd]
                if ds:
                    tyres_rows.append(dict(season=season, circuit=name, compound=cmpd, deg=round(float(np.median([x["deg"] for x in ds])), 3),
                                           stint_laps=float(np.median([x["laps"] for x in ds])), stints=len(ds),
                                           wet_race=rd["wet"]))
            for x, y, c, ln, pa, pb in rd["pts"]:  # who passed whom: by / on (top4 is set by update.py from the standings)
                overtake_pts.append(dict(season=season, circuit=name, x=round(x), y=round(y), corner=c, lap=ln,
                                         by=rd["names"].get(pa), on=rd["names"].get(pb),
                                         by_team=rd["team_of"].get(pa), on_team=rd["team_of"].get(pb), top4=False))
        # outline
        if qd:
            if tr is not None:  # the pole-lap racing line itself (MultiViewer outlines can be partial)
                step = max(1, len(tr["x"]) // 350)
                xs, ys = [float(v) for v in tr["x"][::step]], [float(v) for v in tr["y"][::step]]
            else:
                mv = qd["mv"]
                xs = [v / 10 for v in (mv.get("x") or [])]; ys = [v / 10 for v in (mv.get("y") or [])]
            outlines.append(dict(season=season, circuit=name, rotation=qd["rot"],
                                 x=json.dumps([round(v) for v in xs]),
                                 y=json.dumps([round(v) for v in ys]),
                                 corners=json.dumps([[c["number"], round(c["px"]), round(c["py"])] for c in qd["corners"]])))
        gcs = [kv for kv in cm.items() if kv[1]["glat"] and kv[1]["glat"] <= 5.5]  # skip values flagged uncertain
        hi = max(gcs, key=lambda kv: kv[1]["glat"]) if gcs else (None, None)
        top_ov = sorted(ov.items(), key=lambda kv: -kv[1])[:3]
        degmap = {r["compound"]: r["deg"] for r in tyres_rows if r["circuit"] == name and r["season"] == season}
        circuits.append(dict(
            season=season, key=f"{season}|{name}",
            circuit=name, name_ko=KO_NAME.get(name, name), data_year=p["year"], date=p["date"],
            round_2026=CAL26.get(name), round_2027=CAL27.get(name),
            in_2026=name in CAL26, in_2027=name in CAL27,
            lap_km=round(tr["s"][-1] / 1000, 3) if tr is not None else None,
            corners=len(qd["corners"]) if qd else None, corners_auto=qd["auto"] if qd else None,
            pole=round(qd["pole"], 3) if qd else None, pole_txt=fmt_lap(qd["pole"]) if qd else None,
            pole_driver=qd["pole_driver"] if qd else None, pole_team=qd["pole_team"] if qd else None, mixed_quali=qd["mixed"] if qd else None,
            ideal=round(qd["ideal"], 3) if qd and qd["ideal"] else None,
            ideal_gap=round(qd["pole"] - qd["ideal"], 3) if qd and qd["ideal"] else None,
            prev_pole=round(qd["prev_pole"], 3) if qd and qd["prev_pole"] else None,
            top_speed=round(max([t["vmax"] for t in qd["teams"].values()])) if qd else None,
            speed_trap=qd["st_max"] if qd else None,
            full_throttle=round(float(np.mean([t["ft"] for t in qd["teams"].values() if t["ft"] is not None])) * 100, 1) if qd else None,
            max_brake_g=round(float(np.median([t["brake_g"] for t in qd["teams"].values() if np.isfinite(t["brake_g"])])), 1) if qd else None,
            peak_g=round(hi[1]["glat"], 1) if hi[1] else None, peak_g_corner=int(hi[0]) if hi[0] else None,
            peak_g_speed=round(hi[1]["vapex"]) if hi[1] else None,
            n_low=sum(1 for m in cm.values() if m["cls"] == "저속"), n_mid=sum(1 for m in cm.values() if m["cls"] == "중속"),
            n_high=sum(1 for m in cm.values() if m["cls"] == "고속"),
            overtakes=rd["counts"]["track"] if rd else None, lap1_moves=rd["counts"]["lap1"] if rd else None,
            pit_swaps=rd["counts"]["pit"] if rd else None, located=rd["counts"]["located"] if rd else None, overtakes_raw=rd["n_overtakes_raw"] if rd else None,
            race_laps=rd["laps"] if rd else None, wet_race=rd["wet"] if rd else None,
            hot1=f"T{top_ov[0][0]} ({top_ov[0][1]})" if len(top_ov) > 0 else None,
            hot2=f"T{top_ov[1][0]} ({top_ov[1][1]})" if len(top_ov) > 1 else None,
            hot3=f"T{top_ov[2][0]} ({top_ov[2][1]})" if len(top_ov) > 2 else None,
            deg_soft=degmap.get("SOFT"), deg_medium=degmap.get("MEDIUM"), deg_hard=degmap.get("HARD"),
            winner=rd["winner"] if rd else None, winner_team=rd["winner_team"] if rd else None,
        ))
    SEED = os.environ["F1_SEED"]
    seeded = {}
    for nm, lst in [("circuits", circuits), ("corners", corners_rows), ("tyres", tyres_rows), ("team_events", team_ev),
                    ("overtake_points", overtake_pts), ("outlines", outlines), ("driver_events", driver_ev), ("wheels", wheels)]:
        old = [r for r in json.load(open(os.path.join(SEED, nm + ".json"), encoding="utf-8"))["rows"]
               if (r["season"], r["circuit"]) not in new_keys]
        seeded[nm] = len(old)
        lst[:0] = old
    when = {(c["season"], c["circuit"]): c["date"] for c in circuits}
    for lst in (circuits, corners_rows, tyres_rows, team_ev, overtake_pts, outlines, driver_ev, wheels):
        lst.sort(key=lambda r: (r["season"], when.get((r["season"], r["circuit"]), "")))
    print("seeded", seeded, flush=True)
    # previous-year poles missing from OpenF1 (it starts in 2023) come from the records data (history_analyze.py)
    hp = {}
    hpath = os.path.join(OUT, "_jolpica_poles.json")
    if os.path.exists(hpath):
        for r in json.load(open(hpath, encoding="utf-8")):
            if CID.get(r["cid"]) and r.get("pole"):
                hp[(r["year"], CID[r["cid"]])] = r["pole"]
    for c in circuits:
        if not c["prev_pole"] and hp.get((c["season"] - 1, c["circuit"])):
            c["prev_pole"] = round(hp[(c["season"] - 1, c["circuit"])], 3)
    # predicted pole: previous-year pole x median (this season / last season) ratio of the OTHER circuits in that season
    # a wet qualifying the year before makes the year-on-year ratio meaningless: flag it from the earlier row,
    # or (when that year is outside the sensor data) from a ratio more than 4% off the season median
    mixed = {(c["season"], c["circuit"]): c["mixed_quali"] for c in circuits}
    raw = {}
    for c in circuits:
        if c["pole"] and c["prev_pole"] and not c["mixed_quali"]:
            raw.setdefault(c["season"], {})[c["circuit"]] = c["pole"] / c["prev_pole"]
    for c in circuits:
        rs = raw.get(c["season"], {})
        m = float(np.median(list(rs.values()))) if rs else None
        r = rs.get(c["circuit"])
        if r and m and r / m > 1.04:  # much slower than the season trend: this year's session was wet
            c["mixed_quali"] = True
        c["prev_wet"] = bool(mixed.get((c["season"] - 1, c["circuit"]))) or bool(r and m and r / m < 0.96)
    for c in circuits:  # a wet session found by the ratio also spoils the next year's comparison
        if c["mixed_quali"]:
            nxt = [d for d in circuits if d["season"] == c["season"] + 1 and d["circuit"] == c["circuit"]]
            for d in nxt:
                d["prev_wet"] = True
    ratios = {}
    for c in circuits:
        if c["circuit"] in raw.get(c["season"], {}) and not c["prev_wet"] and not c["mixed_quali"]:
            ratios.setdefault(c["season"], {})[c["circuit"]] = raw[c["season"]][c["circuit"]]
    latest = max(c["season"] for c in circuits)
    raced_latest = {c["circuit"] for c in circuits if c["season"] == latest}
    last_seen = {}
    for c in circuits:
        last_seen[c["circuit"]] = max(last_seen.get(c["circuit"], 0), c["season"])
    for c in circuits:
        rs = ratios.get(c["season"], {})
        others = [r for k, r in rs.items() if k != c["circuit"]]
        c["ratio"] = round(rs[c["circuit"]], 4) if c["circuit"] in rs else None
        c["pred_pole"] = (round(c["prev_pole"] * float(np.median(others)), 3)
                          if c["prev_pole"] and not c["prev_wet"] and len(others) >= 3 else None)
        c["pred_err"] = round(c["pole"] - c["pred_pole"], 3) if c["pred_pole"] and c["pole"] else None
        c["pred_txt"] = fmt_lap(c["pred_pole"]) if c["pred_pole"] else None
        # forecast under the latest rules for a circuit the latest season has not visited yet (its last visit's pole x latest median ratio)
        fc = (c["season"] == latest - 1 and c["circuit"] not in raced_latest and last_seen[c["circuit"]] == c["season"]
              and ratios.get(latest))
        base = c["pred_pole"] if c["mixed_quali"] else c["pole"]  # a wet pole is no base: use the dry estimate
        fc = bool(fc and base)
        c["forecast"] = fc
        c["fc_pole"] = round(base * float(np.median(list(ratios[latest].values()))), 3) if fc else None
        c["fc_txt"] = fmt_lap(c["fc_pole"]) if fc else None
    # season team summary
    teams = {}
    for r in team_ev:
        teams.setdefault((r["season"], r["team"]), []).append(r)

    def med(rows, k):
        v = [r[k] for r in rows if r[k] is not None]
        return round(float(np.median(v)), 3) if v else None

    def mean(rows, k):
        v = [r[k] for r in rows if r[k] is not None]
        return round(float(np.mean(v)), 2) if v else None
    def r1(v):
        return None if v is None else round(v, 1)

    def r2(v):
        return None if v is None else round(v, 2)
    st_field = {}
    for r in team_ev:
        if r["st"]:
            st_field.setdefault((r["season"], r["circuit"]), []).append(r["st"])
    team_rows = []
    for (season, tm), rows in teams.items():
        st_rel = [r["st"] - float(np.median(st_field[(season, r["circuit"])])) for r in rows if r["st"]]
        team_rows.append(dict(season=season, key=f"{season}|{tm}", team=tm, colour=rows[-1]["colour"], events=len(rows),
                              gap_pct=r2(med(rows, "gap_pct")), st_avg=r1(mean(rows, "st")),
                              st_rel=round(float(np.mean(st_rel)), 1) if st_rel else None,
                              st_best=max(r["st"] for r in rows if r["st"]),
                              low=r1(mean(rows, "low")), mid=r1(mean(rows, "mid")), high=r1(mean(rows, "high")),
                              high_g=r1(mean(rows, "high_g")), full_throttle=r1(mean(rows, "full_throttle")),
                              traction_g=r2(mean(rows, "traction_g")), brake_g=r2(mean(rows, "brake_g")),
                              deg=med(rows, "deg"), wins=0, poles=0,
                              pu_kw=r1(mean(rows, "pu_kw")), pu_dg=mean(rows, "pu_dg")))
    for tr_ in team_rows:
        tr_["wins"] = sum(1 for c in circuits if c["season"] == tr_["season"] and c["winner_team"] == tr_["team"])
        tr_["poles"] = sum(1 for c in circuits if c["season"] == tr_["season"] and c.get("pole_team") == tr_["team"])
    # per-driver season summary (a driver who changed team mid-season gets one row per team)
    dgroups = {}
    for r in driver_ev:
        dgroups.setdefault((r["season"], r["driver"], r["team"]), []).append(r)
    driver_rows = []
    for (season, drv, tm), rows in dgroups.items():
        st_rel = [r["st"] - float(np.median(st_field[(season, r["circuit"])])) for r in rows
                  if r["st"] and st_field.get((season, r["circuit"]))]
        mates = sorted({r["mate"] for r in rows if r["mate"]})
        driver_rows.append(dict(season=season, key=f"{season}|{drv}|{tm}", driver=drv, team=tm, colour=rows[-1]["colour"],
                                events=len(rows), mates=", ".join(mates),
                                gap_pct=r2(med(rows, "gap_pct")), mate_gap=med(rows, "mate_gap"),
                                mate_ahead=sum(1 for r in rows if r["mate_gap"] is not None and r["mate_gap"] < 0),
                                mate_n=sum(1 for r in rows if r["mate_gap"] is not None),
                                st_rel=round(float(np.mean(st_rel)), 1) if st_rel else None,
                                low=r1(mean(rows, "low")), mid=r1(mean(rows, "mid")), high=r1(mean(rows, "high")),
                                high_g=r1(mean(rows, "high_g")), traction_g=r2(mean(rows, "traction_g")),
                                brake_g=r2(mean(rows, "brake_g")), pu_kw=r1(mean(rows, "pu_kw")), pu_dg=mean(rows, "pu_dg"),
                                wins=sum(1 for c in circuits if c["season"] == season and c["winner"] == drv and c["winner_team"] == tm),
                                poles=sum(1 for c in circuits if c["season"] == season and c.get("pole_driver") == drv
                                          and c.get("pole_team") == tm)))

    def rank(rows, k, lower_better, out):
        """1 = best within each season; cars with fewer than 4 events are not ranked."""
        for season in {r["season"] for r in rows}:
            cand = [r for r in rows if r["season"] == season and r.get(k) is not None and r["events"] >= 4]
            cand.sort(key=lambda r: r[k] if lower_better else -r[k])
            for i, r in enumerate(cand):
                r[out] = i + 1
        for r in rows:
            r.setdefault(out, None)

    for rows in (team_rows, driver_rows):
        rank(rows, "gap_pct", True, "overall_rank")   # qualifying pace = the whole car (engine + aero + grip) in one number
        rank(rows, "pu_kw", False, "pu_rank")         # straight-line acceleration at full throttle
        rank(rows, "high", False, "aero_rank")        # extra speed in high-speed corners (downforce)
        rank(rows, "low", False, "mech_rank")         # extra speed in slow corners (mechanical grip, traction)
    team_rows.sort(key=lambda r: (r["season"], r["gap_pct"] if r["gap_pct"] is not None else 99))
    driver_rows.sort(key=lambda r: (r["season"], r["gap_pct"] if r["gap_pct"] is not None else 99))
    code = open(__file__, encoding="utf-8").read()
    meta = [{"label": "analyze.py", "value": code, "type": "code", "lang": "python"},
            {"label": "Input", "value": "OpenF1 API (api.openf1.org) — laps, car_data, location, stints, pit, overtakes, session_result; MultiViewer circuit info (corner positions)"}]
    for nm, rows in [("circuits", circuits), ("corners", corners_rows), ("tyres", tyres_rows), ("team_events", team_ev),
                     ("teams", team_rows), ("overtake_points", overtake_pts), ("outlines", outlines),
                     ("driver_events", driver_ev), ("drivers_perf", driver_rows), ("wheels", wheels)]:
        json.dump({"rows": rows, "meta": meta}, open(os.path.join(OUT, nm + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, allow_nan=False, default=float)
        print(nm, len(rows))
    json.dump(sim_tr, open(os.path.join(OUT, "_sim_traces.json"), "w", encoding="utf-8"))


if __name__ == "__main__":
    main()
