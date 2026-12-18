#!/usr/bin/env python3
"""Graf pro e-paper (Živý obraz): měření ČHMÚ Praha-Libuš + předpověď ALADIN.

Výstup (jen černá / bílá / červená, bez vyhlazování, aby to tříbarevný displej
kreslil ostře):
  - out/graf.png 480x368 px: teplota a srážky 24 h zpět (měření) a 24 h dopředu
    (ALADIN), u každého dne denní maximum a noční minimum
  - out/predpoved.png 390x316 px: předpověď na 5 dní (ALADIN, dál ECMWF)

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
W, H = 480, 368
HOURS_BACK = 24
HOURS_FWD = 24
DAYS_CZ = ["po", "út", "st", "čt", "pá", "so", "ne"]

BLACK, WHITE, RED = (0, 0, 0), (255, 255, 255), (255, 0, 0)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "graf.png")


# ---------------------------------------------------------------- data
def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "zivyobraz-graf/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def chmu_measurements(now_utc):
    """Vrátí dict prvek -> list (datetime_utc, hodnota) za poslední 3 dny (UTC)."""
    out = {}
    for back in (2, 1, 0):
        day = now_utc - timedelta(days=back)
        url = ("https://opendata.chmi.cz/meteorology/climate/now/data/"
               f"10m-{STATION}-{day:%Y%m%d}.json")
        try:
            data = get_json(url)
        except Exception as e:  # soubor za den nemusí existovat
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
        out[el] = sorted(set(out[el]))
    return out


def aladin_forecast():
    """List (t_utc, teplota, srážky, vítr, je_den)."""
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={LAT}&longitude={LON}"
           "&hourly=temperature_2m,precipitation,wind_speed_10m,is_day"
           "&models=chmi_aladin_seamless&wind_speed_unit=ms"
           "&timezone=UTC&past_days=2&forecast_days=3")
    d = get_json(url)["hourly"]
    rows = []
    for i, ts in enumerate(d["time"]):
        t = datetime.fromisoformat(ts).replace(tzinfo=timezone.utc)
        rows.append((t, d["temperature_2m"][i], d["precipitation"][i],
                     d["wind_speed_10m"][i], d["is_day"][i]))
    return rows


def demo_data(now_utc):
    """Vymyšlená data jen pro test vykreslení bez sítě."""
    meas = {"T": [], "F": [], "Fmax": [], "SRA10M": []}
    t = now_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=26)
    while t <= now_utc - timedelta(minutes=60):
        lh = t.astimezone(TZ).hour + t.astimezone(TZ).minute / 60
        meas["T"].append((t, 4 + 5 * math.sin((lh - 9) / 24 * 2 * math.pi)))
        meas["F"].append((t, 3.2))
        meas["Fmax"].append((t, 6.8))
        x = (t - now_utc).total_seconds() / 3600
        meas["SRA10M"].append((t, 0.2 if -14 < x < -9 else 0.0))
        t += timedelta(minutes=10)
    fc = []
    t = now_utc.replace(minute=0, second=0, microsecond=0) - timedelta(hours=48)
    for i in range(120):
        lt = t.astimezone(TZ)
        x = (t - now_utc).total_seconds() / 3600
        rain = max(0.0, 1.4 * math.sin((x - 2) / 2.5)) if -6 < x < 10 else 0.0
        temp = 5 + 6 * math.sin((lt.hour - 9) / 24 * 2 * math.pi)
        fc.append((t, temp, round(rain, 1), 3.0, 1 if 8 <= lt.hour < 16 else 0))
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
    if round(v, digits) == 0:  # žádné "−0"
        v = 0.0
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
    f_small_b = load_font(11, True)

    # --- aktuální hodnoty (poslední měření)
    T = meas.get("T", [])
    last_t = T[-1] if T else None
    wind = meas.get("F", [])
    gust = meas.get("Fmax", [])
    x = 4
    if last_t:
        tloc = last_t[0].astimezone(TZ)
        s = f"{STATION_NAME} {tloc:%H:%M}"
        d.text((x, 2), s, font=f_title, fill=BLACK)
        x += d.textlength(s, font=f_title) + 10
        s = f"{fmt(last_t[1])} °C"
        d.text((x, -2), s, font=f_big, fill=BLACK)
        x += d.textlength(s, font=f_big) + 12
    if wind:
        s = f"vítr {fmt(wind[-1][1])} m/s"
        d.text((x, 2), s, font=f_title, fill=BLACK)
        x += d.textlength(s, font=f_title) + 6
    if gust:
        d.text((x, 2), f"nárazy {fmt(gust[-1][1])}", font=f_title, fill=RED)

    # --- graf teploty, 24 h zpět a 24 h dopředu
    gx0, gx1, gy0, gy1 = 26, W - 4, 34, H - 118
    t0 = now_utc - timedelta(hours=HOURS_BACK)
    t1 = now_utc + timedelta(hours=HOURS_FWD)
    m_pts = [(t, v) for t, v in T if t0 <= t <= now_utc]
    f_start = (m_pts[-1][0] if m_pts else now_utc) - timedelta(hours=1)
    f_pts = [(r[0], r[1]) for r in fc if f_start <= r[0] <= t1 and r[1] is not None]
    vals = [v for _, v in m_pts] + [v for _, v in f_pts] or [0, 1]
    lo, hi = math.floor(min(vals)) - 1, math.ceil(max(vals)) + 2
    if hi - lo < 5:
        hi = lo + 5

    def X(t):
        return gx0 + (gx1 - gx0) * (t - t0).total_seconds() / (t1 - t0).total_seconds()

    def Y(v):
        return gy1 - (gy1 - gy0) * (v - lo) / (hi - lo)

    # vodorovné čáry a popisky teplot
    step = 1 if hi - lo <= 6 else 2 if hi - lo <= 12 else 5
    v = math.ceil(lo / step) * step
    while v <= hi:
        y = Y(v)
        if v == 0:
            d.line([(gx0, y), (gx1, y)], fill=BLACK, width=1)
        else:
            for xx in range(gx0, gx1, 3):
                d.point((xx, round(y)), fill=BLACK)
        lab = fmt(v, 0)
        d.text((gx0 - 3 - d.textlength(lab, font=f_small), y - 7), lab, font=f_small, fill=BLACK)
        v += step

    # svislá čára "teď"
    xn = X(now_utc)
    for yy in range(gy0 - 2, gy1 + 2, 6):
        d.line([(xn, yy), (xn, yy + 3)], fill=BLACK, width=2)

    # půlnoci: plná čára + název dne
    mid = (t0.astimezone(TZ) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    mid -= timedelta(days=1)
    while mid.astimezone(timezone.utc) < t1:
        mu = mid.astimezone(timezone.utc)
        if mu > t0:
            xm = X(mu)
            d.line([(xm, gy0), (xm, gy1)], fill=BLACK, width=1)
        mid += timedelta(days=1)

    # křivky
    if len(m_pts) > 1:
        d.line([(X(t), Y(v)) for t, v in m_pts], fill=BLACK, width=3, joint="curve")
        lx, ly = X(m_pts[-1][0]), Y(m_pts[-1][1])
        d.ellipse([lx - 4, ly - 4, lx + 4, ly + 4], fill=BLACK)
    if len(f_pts) > 1:
        dashed_line(d, [(X(t), Y(v)) for t, v in f_pts], RED, 3)

    # denní maxima (den) a minima (noc): měření, kde je, jinak předpověď
    series = m_pts + [(t, v) for t, v in f_pts if not m_pts or t > m_pts[-1][0]]
    def mark(points, is_max):
        if not points:
            return
        t, v = (max if is_max else min)(points, key=lambda p: p[1])
        if not (t0 + timedelta(hours=1) < t < t1 - timedelta(hours=1)):
            return
        col = RED if t > now_utc else BLACK
        lab = fmt(v, 0) + "°"
        tw = d.textlength(lab, font=f_small_b)
        xx = min(max(X(t) - tw / 2, gx0 + 1), gx1 - tw)
        yy = Y(v) - 16 if is_max else Y(v) + 4
        yy = min(max(yy, gy0 - 2), gy1 - 13)
        d.rectangle([xx - 1, yy + 1, xx + tw, yy + 12], fill=WHITE)
        d.text((xx, yy), lab, font=f_small_b, fill=col)

    day = t0.astimezone(TZ).date()
    while datetime.combine(day, datetime.min.time(), TZ).astimezone(timezone.utc) < t1:
        dstart = datetime.combine(day, datetime.min.time(), TZ)
        day_pts = [(t, v) for t, v in series if dstart + timedelta(hours=9) <= t.astimezone(TZ) < dstart + timedelta(hours=19)]
        night_pts = [(t, v) for t, v in series if dstart - timedelta(hours=3) <= t.astimezone(TZ) < dstart + timedelta(hours=9)]
        mark(day_pts, True)
        mark(night_pts, False)
        day += timedelta(days=1)

    # časová osa: každé 3 h, o půlnoci název dne
    tl = (t0.astimezone(TZ) + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    while tl.astimezone(timezone.utc) < t1:
        xx = X(tl.astimezone(timezone.utc))
        d.line([(xx, gy1), (xx, gy1 + 2)], fill=BLACK)
        if tl.hour % 6 == 0 and abs(xx - xn) > 16:
            lab = str(tl.hour)
            d.text((min(max(xx - d.textlength(lab, font=f_small) / 2, 0), W - 16), gy1 + 3), lab, font=f_small, fill=BLACK)
        tl += timedelta(hours=1)

    # názvy dnů nahoře v grafu, hned za půlnocí
    dl = t0.astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    while dl.astimezone(timezone.utc) < t1:
        xs = max(gx0, X(dl.astimezone(timezone.utc))) + 3
        xe = min(gx1, X((dl + timedelta(days=1)).astimezone(timezone.utc)))
        lab = DAYS_CZ[dl.weekday()] + f" {dl.day}."
        tw = d.textlength(lab, font=f_small_b)
        if xe - xs > tw + 4:
            d.rectangle([xs - 1, gy0, xs + tw + 1, gy0 + 12], fill=WHITE)
            d.text((xs, gy0), lab, font=f_small_b, fill=BLACK)
        dl += timedelta(days=1)
    d.text((xn - d.textlength("teď", font=f_small_b) / 2, gy1 + 3), "teď", font=f_small_b, fill=BLACK)

    # legenda
    ly = gy0 - 9
    d.line([(gx1 - 166, ly), (gx1 - 146, ly)], fill=BLACK, width=3)
    d.text((gx1 - 142, ly - 7), "měřeno", font=f_small, fill=BLACK)
    dashed_line(d, [(gx1 - 84, ly), (gx1 - 62, ly)], RED, 3, dash=5, gap=3)
    d.text((gx1 - 58, ly - 7), "ALADIN", font=f_small, fill=RED)

    # --- srážky: 24 h zpět naměřené (černě), 24 h dopředu ALADIN (červeně)
    py0, py1 = gy1 + 40, H - 6
    sy = gy1 + 20  # řádek s popisem srážek
    hour0 = lambda t: t.replace(minute=0, second=0, microsecond=0)
    # naměřené: 10min úhrny SRA10M sečtené po hodinách (hodina končící v čase t)
    meas_h = {}
    for t, v in meas.get("SRA10M", []):
        if t0 < t <= now_utc:
            key = hour0(t - timedelta(minutes=1))
            meas_h[key] = meas_h.get(key, 0.0) + v
    last_meas = max(meas_h) + timedelta(hours=1) if meas_h else t0
    fc_h = {r[0] - timedelta(hours=1): r[2] for r in fc
            if r[2] is not None and r[0] - timedelta(hours=1) >= last_meas and r[0] <= t1}
    sum_past = sum(meas_h.values())
    sum_fut = sum(p for t, p in fc_h.items() if t >= hour0(now_utc))
    d.text((4, sy), "Srážky", font=f_title, fill=BLACK)
    s1 = f"24 h zpět {fmt(sum_past)} mm"
    s2 = f"24 h dopředu {fmt(sum_fut)} mm"
    x2 = W - 4 - d.textlength(s2, font=f_title)
    d.text((x2, sy), s2, font=f_title, fill=RED)
    d.text((x2 - 14 - d.textlength(s1, font=f_title), sy), s1, font=f_title, fill=BLACK)
    pmax = max(list(meas_h.values()) + list(fc_h.values()) + [2.0])
    for rows, col in ((meas_h, BLACK), (fc_h, RED)):
        for t, p in rows.items():
            if p <= 0.05:
                continue
            xa, xb = X(t), X(t + timedelta(hours=1))
            if xb <= gx0 or xa >= gx1:
                continue
            h = max(2, (py1 - py0) * min(p, pmax) / pmax)
            d.rectangle([max(gx0, xa) + 1, py1 - h, min(gx1, xb) - 1, py1], fill=col)
    d.line([(gx0, py1), (gx1, py1)], fill=BLACK, width=1)
    for yy in range(py0, py1, 6):
        d.line([(xn, yy), (xn, yy + 3)], fill=BLACK, width=2)
    mid = t0.astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    while mid.astimezone(timezone.utc) < t1:
        xm = X(mid.astimezone(timezone.utc))
        d.line([(xm, py0), (xm, py1)], fill=BLACK, width=1)
        mid += timedelta(days=1)
    return img


# ---------------------------------------------------------------- předpověď na 5 dní
PW, PH = 390, 316
OUT_P = os.path.join(os.path.dirname(OUT), "predpoved.png")


def daily_forecast():
    """List (datum, weather_code, max, min, srážky) na 5 dní. ALADIN, po 3 dnech ECMWF."""
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={LAT}&longitude={LON}"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum"
           "&models=chmi_aladin_seamless&timezone=Europe%2FPrague&forecast_days=5")
    d = get_json(url)["daily"]
    return [(datetime.fromisoformat(d["time"][i]).date(), d["weather_code"][i],
             d["temperature_2m_max"][i], d["temperature_2m_min"][i], d["precipitation_sum"][i])
            for i in range(len(d["time"]))]


def demo_daily(now_utc):
    today = now_utc.astimezone(TZ).date()
    codes = [3, 61, 2, 71, 0]
    return [(today + timedelta(days=i), codes[i], 3 + i, -1 + i, [0, 2.4, 0, 1.2, 0][i]) for i in range(5)]


def draw_icon(d, code, cx, cy, s):
    """Jednoduchá ikona počasí podle WMO kódu, velikost s (px), střed cx, cy."""
    code = code if code is not None else 3
    def sun(x, y, r):
        d.ellipse([x - r, y - r, x + r, y + r], outline=RED, width=3)
        for k in range(8):
            a = k * math.pi / 4
            d.line([(x + math.cos(a) * (r + 3), y + math.sin(a) * (r + 3)),
                    (x + math.cos(a) * (r + 7), y + math.sin(a) * (r + 7))], fill=RED, width=2)
    def cloud(x, y, w):
        h = w * 0.5
        d.ellipse([x - w * 0.5, y - h * 0.2, x - w * 0.05, y + h * 0.5], fill=WHITE, outline=BLACK, width=3)
        d.ellipse([x - w * 0.25, y - h * 0.75, x + w * 0.25, y + h * 0.35], fill=WHITE, outline=BLACK, width=3)
        d.ellipse([x + w * 0.02, y - h * 0.35, x + w * 0.5, y + h * 0.5], fill=WHITE, outline=BLACK, width=3)
        d.rectangle([x - w * 0.3, y + h * 0.05, x + w * 0.3, y + h * 0.47], fill=WHITE)
        d.line([(x - w * 0.3, y + h * 0.5), (x + w * 0.3, y + h * 0.5)], fill=BLACK, width=3)
    r = s * 0.22
    if code == 0:
        sun(cx, cy, r * 1.3)
        return
    if code in (1, 2):
        sun(cx - s * 0.18, cy - s * 0.15, r)
        cloud(cx + s * 0.08, cy + s * 0.12, s * 0.75)
        return
    cloud(cx, cy - s * 0.08, s * 0.9)
    base = cy + s * 0.28
    if code in (45, 48):
        for k in range(3):
            d.line([(cx - s * 0.4, base + k * 5 - 2), (cx + s * 0.4, base + k * 5 - 2)], fill=BLACK, width=2)
    elif code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        n = 2 if code in (51, 53, 55, 56, 57) else 3
        for k in range(n):
            x = cx + (k - (n - 1) / 2) * s * 0.25
            d.line([(x + 3, base - 2), (x - 2, base + 9)], fill=RED, width=3)
    elif code in (71, 73, 75, 77, 85, 86):
        for k in range(3):
            x, y = cx + (k - 1) * s * 0.28, base + 4
            for a in range(3):
                ang = a * math.pi / 3
                d.line([(x - math.cos(ang) * 5, y - math.sin(ang) * 5), (x + math.cos(ang) * 5, y + math.sin(ang) * 5)], fill=BLACK, width=2)
    elif code in (95, 96, 99):
        d.polygon([(cx + 2, base - 4), (cx - 7, base + 7), (cx, base + 7), (cx - 4, base + 16), (cx + 8, base + 3), (cx + 1, base + 3)], fill=RED)


def render_forecast(days, now_utc):
    img = Image.new("RGB", (PW, PH), WHITE)
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    f_day, f_date, f_temp, f_rain = load_font(18, True), load_font(12), load_font(26, True), load_font(14, True)
    today = now_utc.astimezone(TZ).date()
    rh = PH / max(1, len(days))
    for i, (dt, code, tmax, tmin, rain) in enumerate(days):
        y0 = i * rh
        cy = y0 + rh / 2
        name = "Dnes" if dt == today else "Zítra" if dt == today + timedelta(days=1) else DAYS_CZ[dt.weekday()].capitalize()
        d.text((4, cy - 20), name, font=f_day, fill=BLACK)
        d.text((4, cy + 3), f"{dt.day}. {dt.month}.", font=f_date, fill=BLACK)
        draw_icon(d, code, 112, cy, 54)
        t = f"{fmt(tmax, 0)}° / {fmt(tmin, 0)}°" if tmax is not None else "–"
        d.text((156, cy - 16), t, font=f_temp, fill=BLACK)
        if rain and rain >= 0.1:
            s = f"{fmt(rain)} mm"
            d.text((PW - 4 - d.textlength(s, font=f_rain), cy - 9), s, font=f_rain, fill=RED)
        if i < len(days) - 1:
            for xx in range(4, PW - 4, 3):
                d.point((xx, round(y0 + rh)), fill=BLACK)
    return img


def main():
    now_utc = datetime.now(timezone.utc)
    if "--demo" in sys.argv:
        meas, fc = demo_data(now_utc)
        days = demo_daily(now_utc)
    else:
        meas = chmu_measurements(now_utc)
        fc = aladin_forecast()
        days = daily_forecast()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    render(meas, fc, now_utc).save(OUT)
    render_forecast(days, now_utc).save(OUT_P)
    print("Uloženo", OUT, OUT_P)


if __name__ == "__main__":
    main()
