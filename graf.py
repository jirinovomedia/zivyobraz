#!/usr/bin/env python3
"""Graf pro e-paper (Živý obraz): měření ČHMÚ Praha-Libuš + předpověď ALADIN.

Výstup: out/graf.png, 560x232 px, jen černá / bílá / červená (bez vyhlazování),
aby se na tříbarevném displeji kreslil ostře.

Zdroje dat:
  - ČHMÚ otevřená data, 10min měření stanice 0-20000-0-11520 (Praha-Libuš)
    https://opendata.chmi.cz/meteorology/climate/now/data/
  - Open-Meteo, model CHMI ALADIN (seamless), hodinová předpověď
    https://open-meteo.com/en/docs/chmi-api
"""
import json
import math
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

STATION = "0-20000-0-11520"          # Praha-Libuš
STATION_NAME = "Praha-Libuš"
LAT, LON = 50.0078, 14.4469          # poloha stanice
TZ = ZoneInfo("Europe/Prague")
W, H = 560, 232
HOURS_BACK = 6
HOURS_FWD = 8

BLACK, WHITE, RED = (0, 0, 0), (255, 255, 255), (255, 0, 0)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "graf.png")


# ---------------------------------------------------------------- data
def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "zivyobraz-graf/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def chmu_measurements(now_utc):
    """Vrátí dict prvek -> list (datetime_utc, hodnota) za dnešek a včerejšek (UTC)."""
    out = {}
    for day in (now_utc - timedelta(days=1), now_utc):
        url = ("https://opendata.chmi.cz/meteorology/climate/now/data/"
               f"10m-{STATION}-{day:%Y%m%d}.json")
        try:
            data = get_json(url)
        except Exception as e:  # soubor za den ještě nemusí existovat
            print("ČHMÚ:", url, e, file=sys.stderr)
            continue
        for st, el, dt, val, flag, q in data["data"]["data"]["values"]:
            try:
                v = float(val)
            except (TypeError, ValueError):  # chybějící hodnota ("" nebo null)
                continue
            t = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            out.setdefault(el, []).append((t, v))
    for el in out:
        out[el].sort()
    return out


def aladin_forecast():
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={LAT}&longitude={LON}"
           "&hourly=temperature_2m,precipitation,wind_speed_10m"
           "&models=chmi_aladin_seamless&wind_speed_unit=ms"
           "&timezone=UTC&past_days=1&forecast_days=2")
    d = get_json(url)["hourly"]
    rows = []
    for i, ts in enumerate(d["time"]):
        t = datetime.fromisoformat(ts).replace(tzinfo=timezone.utc)
        rows.append((t, d["temperature_2m"][i], d["precipitation"][i], d["wind_speed_10m"][i]))
    return rows


def demo_data(now_utc):
    """Vymyšlená data jen pro test vykreslení bez sítě."""
    meas = {"T": [], "F": [], "Fmax": []}
    t = now_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=7)
    while t <= now_utc - timedelta(minutes=60):
        x = (t - now_utc).total_seconds() / 3600
        meas["T"].append((t, 1.5 + 2.2 * math.sin(x / 3.0)))
        meas["F"].append((t, 3.2))
        meas["Fmax"].append((t, 6.8))
        t += timedelta(minutes=10)
    fc = []
    t = now_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=30)
    for i in range(80):
        x = (t - now_utc).total_seconds() / 3600
        rain = max(0.0, 1.4 * math.sin((x - 2) / 2.5)) if -6 < x < 10 else 0.0
        fc.append((t, 1.0 + 3 * math.sin(x / 4.0), round(rain, 1), 3.0))
        t += timedelta(hours=1)
    return meas, fc


# ---------------------------------------------------------------- kreslení
def load_font(size, bold=False):
    names = (["DejaVuSans-Bold.ttf"] if bold else ["DejaVuSans.ttf"])
    dirs = ["/usr/share/fonts/truetype/dejavu", os.path.dirname(os.path.abspath(__file__))]
    for d in dirs:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def fmt(v, digits=1):
    return f"{v:.{digits}f}".replace(".", ",").replace("-", "−")


def dashed_line(draw, pts, fill, width, dash=7, gap=4):
    on, left = True, dash
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        seg = math.hypot(x1 - x0, y1 - y0)
        pos = 0.0
        while pos < seg:
            step = min(left, seg - pos)
            if on:
                a, b = pos / seg, (pos + step) / seg
                draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                           (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=fill, width=width)
            pos += step
            left -= step
            if left <= 0:
                on = not on
                left = dash if on else gap


def render(meas, fc, now_utc):
    img = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"  # bez vyhlazování
    f_title, f_big, f_small = load_font(13, True), load_font(20, True), load_font(11)

    # --- aktuální hodnoty (poslední měření)
    T = meas.get("T", [])
    last_t = T[-1] if T else None
    wind = meas.get("F", [])
    gust = meas.get("Fmax", [])
    x = 4
    if last_t:
        tloc = last_t[0].astimezone(TZ)
        d.text((x, 2), f"{STATION_NAME} {tloc:%H:%M}", font=f_title, fill=BLACK)
        x += d.textlength(f"{STATION_NAME} {tloc:%H:%M}", font=f_title) + 10
        s = f"{fmt(last_t[1])} °C"
        d.text((x, -2), s, font=f_big, fill=BLACK)
        x += d.textlength(s, font=f_big) + 12
    if wind:
        s = f"vítr {fmt(wind[-1][1])} m/s"
        d.text((x, 2), s, font=f_title, fill=BLACK)
        x += d.textlength(s, font=f_title) + 6
    if gust:
        s = f"nárazy {fmt(gust[-1][1])}"
        d.text((x, 2), s, font=f_title, fill=RED)

    # --- graf teploty
    gx0, gx1, gy0, gy1 = 30, W - 6, 30, 150
    t0 = now_utc - timedelta(hours=HOURS_BACK)
    t1 = now_utc + timedelta(hours=HOURS_FWD)
    m_pts = [(t, v) for t, v in T if t0 <= t <= now_utc]
    f_pts = [(t, tv) for t, tv, _, _ in fc if (m_pts[-1][0] if m_pts else now_utc) - timedelta(hours=1) <= t <= t1 and tv is not None]
    vals = [v for _, v in m_pts] + [v for _, v in f_pts] or [0, 1]
    lo, hi = math.floor(min(vals)) - 1, math.ceil(max(vals)) + 1
    if hi - lo < 4:
        hi = lo + 4

    def X(t):
        return gx0 + (gx1 - gx0) * (t - t0).total_seconds() / (t1 - t0).total_seconds()

    def Y(v):
        return gy1 - (gy1 - gy0) * (v - lo) / (hi - lo)

    step = 1 if hi - lo <= 6 else 2 if hi - lo <= 12 else 5
    v = math.ceil(lo / step) * step
    while v <= hi:
        y = Y(v)
        if v == 0:
            d.line([(gx0, y), (gx1, y)], fill=BLACK, width=1)
        else:
            for xx in range(gx0, gx1, 4):
                d.point((xx, round(y)), fill=BLACK)
        lab = fmt(v, 0) + ("°" if v == 0 else "")
        d.text((gx0 - 4 - d.textlength(lab, font=f_small), y - 7), lab, font=f_small, fill=BLACK)
        v += step

    # svislá čára "teď"
    xn = X(now_utc)
    for yy in range(gy0 - 4, gy1 + 2, 6):
        d.line([(xn, yy), (xn, yy + 3)], fill=BLACK, width=2)

    if len(m_pts) > 1:
        d.line([(X(t), Y(v)) for t, v in m_pts], fill=BLACK, width=3, joint="curve")
        lx, ly = X(m_pts[-1][0]), Y(m_pts[-1][1])
        d.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=BLACK)
    if len(f_pts) > 1:
        dashed_line(d, [(X(t), Y(v)) for t, v in f_pts], RED, 3)

    # časová osa
    tl = (t0.astimezone(TZ) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    while tl.astimezone(timezone.utc) < t1:
        xx = X(tl.astimezone(timezone.utc))
        if tl.hour % 2 == 0 and abs(xx - xn) > 22:
            lab = f"{tl:%H}"
            d.text((xx - d.textlength(lab, font=f_small) / 2, gy1 + 3), lab, font=f_small, fill=BLACK)
        d.line([(xx, gy1), (xx, gy1 + 2)], fill=BLACK)
        tl += timedelta(hours=1)
    d.text((xn - d.textlength("teď", font=f_small) / 2, gy1 + 3), "teď", font=load_font(11, True), fill=BLACK)

    # legenda
    ly = gy0 - 8
    d.line([(gx1 - 170, ly), (gx1 - 150, ly)], fill=BLACK, width=3)
    d.text((gx1 - 146, ly - 7), "měřeno", font=f_small, fill=BLACK)
    dashed_line(d, [(gx1 - 84, ly), (gx1 - 62, ly)], RED, 3, dash=5, gap=3)
    d.text((gx1 - 58, ly - 7), "ALADIN", font=f_small, fill=RED)

    # --- srážky dnes (ALADIN, hodinově)
    py0, py1 = 182, 216
    today = now_utc.astimezone(TZ).date()
    day_rows = [(t.astimezone(TZ), p) for t, _, p, _ in fc if t.astimezone(TZ).date() == today and p is not None]
    total = sum(p for _, p in day_rows)
    d.text((4, 166), "Srážky dnes · ALADIN", font=f_title, fill=BLACK)
    s = f"Σ {fmt(total)} mm"
    d.text((W - 6 - d.textlength(s, font=f_title), 166), s, font=f_title, fill=RED if total >= 0.1 else BLACK)
    bx0, bx1 = gx0, gx1
    bw = (bx1 - bx0) / 24
    pmax = max([p for _, p in day_rows] + [2.0])
    for tl, p in day_rows:
        if p <= 0:
            continue
        hpos = tl.hour
        h = max(2, (py1 - py0) * p / pmax)
        d.rectangle([bx0 + hpos * bw + 1, py1 - h, bx0 + (hpos + 1) * bw - 2, py1], fill=RED)
    d.line([(bx0, py1), (bx1, py1)], fill=BLACK, width=1)
    nl = now_utc.astimezone(TZ)
    xnow = bx0 + (nl.hour + nl.minute / 60) * bw
    for yy in range(py0, py1, 6):
        d.line([(xnow, yy), (xnow, yy + 3)], fill=BLACK, width=2)
    for hh in (0, 6, 12, 18, 24):
        lab = str(hh)
        xx = bx0 + hh * bw
        d.text((min(max(xx - d.textlength(lab, font=f_small) / 2, 0), W - 14), py1 + 2), lab, font=f_small, fill=BLACK)
    return img


def main():
    now_utc = datetime.now(timezone.utc)
    if "--demo" in sys.argv:
        meas, fc = demo_data(now_utc)
    else:
        meas = chmu_measurements(now_utc)
        fc = aladin_forecast()
    img = render(meas, fc, now_utc)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print("Uloženo", OUT)


if __name__ == "__main__":
    main()
