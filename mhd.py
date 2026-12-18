#!/usr/bin/env python3
"""Odjezdy ze zastávky Na Lysinách podle jízdního řádu PID (otevřená data GTFS, bez klíče).

Celý jízdní řád PID je velký, proto se jednou denně stáhne a vyfiltruje jen to,
co jede z našich dvou nástupišť, do malého souboru cache/mhd.json.
Při každém běhu se z něj spočítá pár nejbližších odjezdů.
"""
import csv
import io
import json
import os
import sys
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

GTFS_URL = "https://data.pid.cz/PID_GTFS.zip"
TZ = ZoneInfo("Europe/Prague")
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache", "mhd.json")

STOP_A = "U412Z1P"  # Na Lysinách, nástupiště A: 106 i 121 směr Nádraží Braník
STOP_B = "U412Z2P"  # Na Lysinách, nástupiště B: 106 Pražského povstání, 121 Poliklinika
LINES = {"106", "121"}

# řádky na displeji: (popisek, cíl, nástupiště, linky)
ROWS = [
    ("R", "Braník", STOP_A, {"106", "121"}),
    ("K", "P. povstání", STOP_B, {"106"}),
    ("B", "Poliklinika", STOP_B, {"121"}),
]


def _csv(zf, name):
    return csv.DictReader(io.TextIOWrapper(zf.open(name), encoding="utf-8-sig"))


def build_cache(zip_path_or_url=GTFS_URL):
    """Stáhne GTFS a uloží jen odjezdy z našich nástupišť + kalendáře jejich spojů."""
    if zip_path_or_url.startswith("http"):
        req = urllib.request.Request(zip_path_or_url, headers={"User-Agent": "zivyobraz-mhd/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = io.BytesIO(r.read())
    else:
        data = zip_path_or_url
    zf = zipfile.ZipFile(data)

    routes = {r["route_id"]: r["route_short_name"] for r in _csv(zf, "routes.txt")
              if r["route_short_name"] in LINES}
    trips = {}
    for t in _csv(zf, "trips.txt"):
        if t["route_id"] in routes:
            trips[t["trip_id"]] = (routes[t["route_id"]], t["service_id"], t.get("trip_headsign", ""))

    deps = []
    with zf.open("stop_times.txt") as f:
        text = io.TextIOWrapper(f, encoding="utf-8-sig")
        header = next(csv.reader([text.readline()]))
        ix = {k: i for i, k in enumerate(header)}
        for line in text:  # rychlé předfiltrování bez parsování každého řádku
            if "U412Z" not in line:
                continue
            row = next(csv.reader([line]))
            stop, trip = row[ix["stop_id"]], row[ix["trip_id"]]
            if stop not in (STOP_A, STOP_B) or trip not in trips:
                continue
            if "pickup_type" in ix and row[ix["pickup_type"]] == "1":
                continue  # jen výstup (konečná)
            line_no, service, headsign = trips[trip]
            deps.append([stop, line_no, service, row[ix["departure_time"]], headsign])

    services = {s for _, _, s, _, _ in deps}
    cal = {}
    if "calendar.txt" in zf.namelist():
        for c in _csv(zf, "calendar.txt"):
            if c["service_id"] in services:
                cal[c["service_id"]] = [c["start_date"], c["end_date"],
                                        "".join(c[d] for d in ("monday", "tuesday", "wednesday", "thursday",
                                                               "friday", "saturday", "sunday"))]
    exc = {}
    if "calendar_dates.txt" in zf.namelist():
        for c in _csv(zf, "calendar_dates.txt"):
            if c["service_id"] in services:
                exc.setdefault(c["service_id"], {})[c["date"]] = c["exception_type"]

    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump({"built": date.today().isoformat(), "deps": deps, "calendar": cal, "exceptions": exc}, f)
    print(f"MHD: {len(deps)} odjezdů, {len(services)} kalendářů", file=sys.stderr)


def _runs(service, day, cal, exc):
    ds = day.strftime("%Y%m%d")
    e = exc.get(service, {}).get(ds)
    if e == "1":
        return True
    if e == "2":
        return False
    c = cal.get(service)
    return bool(c and c[0] <= ds <= c[1] and c[2][day.weekday()] == "1")


def next_departures(now_local, n=5):
    """[(popisek, cíl, ["08:16", ...]), ...] – nejbližší odjezdy od now_local."""
    with open(CACHE, encoding="utf-8") as f:
        c = json.load(f)
    out = []
    for lab, dst, stop, lines in ROWS:
        times = []
        for back in (1, 0):  # včerejší spoje po půlnoci (časy 24:xx) i dnešní
            day = now_local.date() - timedelta(days=back)
            midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
            for s, line_no, service, dep, _ in c["deps"]:
                if s != stop or line_no not in lines or not _runs(service, day, c["calendar"], c["exceptions"]):
                    continue
                h, m, sec = (int(x) for x in dep.split(":"))
                t = midnight + timedelta(hours=h, minutes=m, seconds=sec)
                if now_local <= t <= now_local + timedelta(hours=6):
                    times.append(t)
        # zítřejší ranní spoje, kdyby dnes už nic nejelo
        if len(times) < n:
            day = now_local.date() + timedelta(days=1)
            midnight = datetime(day.year, day.month, day.day, tzinfo=TZ)
            for s, line_no, service, dep, _ in c["deps"]:
                if s == stop and line_no in lines and _runs(service, day, c["calendar"], c["exceptions"]):
                    h, m, sec = (int(x) for x in dep.split(":"))
                    times.append(midnight + timedelta(hours=h, minutes=m, seconds=sec))
        times = sorted(set(times))[:n]
        out.append((lab, dst, [f"{t:%H:%M}" for t in times]))
    return out


def ensure_cache():
    """Jízdní řád obnoví, pokud není z dneška."""
    try:
        with open(CACHE, encoding="utf-8") as f:
            if json.load(f).get("built") == date.today().isoformat():
                return
    except (OSError, ValueError):
        pass
    build_cache()


if __name__ == "__main__":
    ensure_cache()
    for row in next_departures(datetime.now(TZ)):
        print(row)
