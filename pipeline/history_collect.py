"""Collect 2014-2026 F1 records (results, qualifying, pit stops, standings) from the Jolpica API (Ergast successor).
Usage: python -I history_collect.py <cache_dir> [first_year] [last_year]
Cached per URL; requests spaced 8 s apart to stay under the 500/hour anonymous limit.
"""
import sys, os, json, time, hashlib, urllib.request, urllib.error
sys.stdout.reconfigure(encoding="utf-8")
CACHE = sys.argv[1]
Y0 = int(sys.argv[2]) if len(sys.argv) > 2 else 2014
Y1 = int(sys.argv[3]) if len(sys.argv) > 3 else 2026
os.makedirs(CACHE, exist_ok=True)
BASE = "https://api.jolpi.ca/ergast/f1/"
_last = [0.0]


FRESH = tuple(y for y in os.environ.get("F1_FRESH", "").split(",") if y)  # seasons whose cache is refetched once per run
_seen = set()


def get(path):
    url = BASE + path
    p = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest() + ".json")
    stale = path.startswith(FRESH) and p not in _seen if FRESH else False
    _seen.add(p)
    if os.path.exists(p) and not stale:
        return json.load(open(p, encoding="utf-8"))
    for attempt in range(6):
        wait = 8.0 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-analysis-script"})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode())["MRData"]
            json.dump(data, open(p, "w", encoding="utf-8"))
            return data
        except urllib.error.HTTPError as e:
            print("HTTP", e.code, url, flush=True)
            time.sleep(30 * (attempt + 1))
        except Exception as e:
            print("ERR", e, url, flush=True)
            time.sleep(20 * (attempt + 1))
    print("GAVE UP", url, flush=True)
    return None


def paged(path):
    """All pages of a list endpoint (limit 100)."""
    first = get(f"{path}.json?limit=100&offset=0")
    if not first:
        return []
    out = [first]
    total = int(first["total"])
    for off in range(100, total, 100):
        d = get(f"{path}.json?limit=100&offset={off}")
        if d:
            out.append(d)
    return out


def main():
    for y in range(Y0, Y1 + 1):
        t = time.time()
        get(f"{y}.json?limit=100")
        paged(f"{y}/qualifying")
        run = sorted({int(r["round"]) for pg in paged(f"{y}/results") for r in pg["RaceTable"]["Races"]})
        get(f"{y}/driverstandings.json?limit=100")
        get(f"{y}/constructorstandings.json?limit=100")
        n = 0
        for rnd in run:  # only races that have results
            if y >= 2011:  # the API has no pit stop data before 2011
                paged(f"{y}/{rnd}/pitstops")
            n += 1
        print(f"done {y}: {n} races in {time.time() - t:.0f}s", flush=True)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()
