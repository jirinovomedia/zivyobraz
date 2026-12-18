#!/usr/bin/env python3
"""Celá obrazovka 880x528 pro Živý obraz (černá / bílá / červená, písmo Inter).

Nahoře vlevo aktuální stav z ČHMÚ Praha-Libuš a odjezdy MHD (jízdní řád PID),
pruh s předpovědí na 5 dní a dole graf teploty a srážek přes tři celé dny
(včera, dnes, zítra). Místo vpravo nahoře zůstává prázdné: tam je v Živém
obrazu widget kalendáře, takže kalendář se nikdy nedostane na GitHub.

Spuštění: python obrazovka.py         (stáhne data)
          python obrazovka.py --demo  (vymyšlená data, bez sítě)
"""
import math
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageChops, ImageDraw, ImageFont

import graf as G
import mhd
import radar as RAD

W, H = 880, 528
K, B, R = (0, 0, 0), (255, 255, 255), (255, 0, 0)
TZ = G.TZ
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out", "obrazovka.png")
FONT_DIRS = [os.path.join(HERE, "fonts"), "/home/claude/mock/fonts/inter/extras/ttf"]
DAYS_CZ = ["po", "út", "st", "čt", "pá", "so", "ne"]
DAYS_CZ_CAP = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]
M = 14            # okraj
CAL_X = 336       # od této x je vpravo nahoře kalendář (widget Živého obrazu)
MAP_X = 588       # od této x je vpravo nahoře mapa s radarem
TOP_H = 184       # výška horního pásu
S = 3             # kreslí se 3x větší a pak zmenší: stejná tloušťka písmen


def F(size, weight="Regular"):
    if weight == "Regular" and size <= 15:
        weight = "Medium"  # tenké malé písmo by na displeji ztrácelo čárky a háčky
    for d in FONT_DIRS:
        p = os.path.join(d, f"Inter-{weight}.ttf")
        if os.path.exists(p):
            return ImageFont.truetype(p, size * S)
    return G.load_font(size * S, weight in ("Bold", "SemiBold"))


class SD:
    """Kreslí do 3x většího obrázku, souřadnice zůstávají v pixelech displeje."""

    def __init__(self, d):
        self.d = d

    @staticmethod
    def _pts(xy):
        if xy and isinstance(xy[0], (tuple, list)):
            return [(x * S + S // 2, y * S + S // 2) for x, y in xy]
        return [(xy[i] * S + S // 2, xy[i + 1] * S + S // 2) for i in range(0, len(xy), 2)]

    @staticmethod
    def _box(xy):
        x0, y0, x1, y1 = xy
        return [x0 * S, y0 * S, x1 * S + S - 1, y1 * S + S - 1]

    def text(self, xy, s, font=None, fill=None):
        self.d.text((xy[0] * S, xy[1] * S), s, font=font, fill=fill)

    def textlength(self, s, font=None):
        return self.d.textlength(s, font=font) / S

    def line(self, xy, fill=None, width=1, joint=None):
        self.d.line(self._pts(xy), fill=fill, width=max(1, round(width * S)), joint=joint)

    def rectangle(self, xy, fill=None, outline=None, width=1):
        self.d.rectangle(self._box(xy), fill=fill, outline=outline, width=width * S)

    def ellipse(self, xy, fill=None, outline=None, width=1):
        self.d.ellipse(self._box(xy), fill=fill, outline=outline, width=width * S)

    def polygon(self, xy, fill=None, outline=None):
        self.d.polygon(self._pts(xy), fill=fill, outline=outline)

    def point(self, xy, fill=None):
        x, y = xy
        self.d.rectangle([x * S, y * S, x * S + S - 1, y * S + S - 1], fill=fill)


def to_three_colors(big):
    """Zmenší na velikost displeje a každý pixel přiřadí černé, bílé nebo červené."""
    small = big.resize((W, H), Image.BOX)
    r, g, _ = small.split()
    dark = g.point(lambda v: 255 if v < 185 else 0)
    reddish = ImageChops.subtract(r, g).point(lambda v: 255 if v > 90 else 0)
    red = ImageChops.multiply(dark, reddish)
    black = ImageChops.subtract(dark, red)
    out = Image.new("RGB", (W, H), B)
    out.paste(K, mask=black)
    out.paste(R, mask=red)
    return out


fmt = G.fmt
dashed_line = G.dashed_line


def dotted_h(d, x0, x1, y, step=4):
    for x in range(int(x0), int(x1), step):
        d.point((x, round(y)), fill=K)


def dotted_v(d, x, y0, y1, step=4):
    for y in range(int(y0), int(y1), step):
        d.point((round(x), y), fill=K)


# ---------------------------------------------------------------- bloky
def draw_now(d, meas):
    T, F_, Fm = meas.get("T", []), meas.get("F", []), meas.get("Fmax", [])
    if not T:
        d.text((M, 10), "ČHMÚ bez dat", font=F(16, "Bold"), fill=R)
        return
    t, v = T[-1]
    d.text((M - 2, -2), fmt(v) + "°", font=F(56, "Bold"), fill=K)
    sx = M + 6 + d.textlength(fmt(v) + "°", font=F(56, "Bold")) + 10
    d.text((sx, 10), f"Libuš {t.astimezone(TZ):%H:%M}", font=F(13, "SemiBold"), fill=K)
    if F_:
        d.text((sx, 28), f"vítr {fmt(F_[-1][1])} m/s", font=F(13), fill=K)
    if Fm:
        d.text((sx, 46), f"nárazy {fmt(Fm[-1][1])}", font=F(13, "SemiBold"), fill=R)


def draw_mhd(d, rows):
    f_l, f_dst, f_t = F(13, "Bold"), F(13), F(13, "SemiBold")
    dotted_h(d, M, CAL_X - 16, 84)
    y = 96
    for lab, dst, times in rows:
        d.text((M, y), dst, font=f_dst, fill=K)
        x = M + 98
        for t in times[:5]:
            d.text((x, y), t, font=f_t, fill=K)
            x += 44
        y += 26


def draw_forecast(d, days, today, x0, y0, w, h):
    if not days:
        return
    cw = w / len(days)
    f_day, f_date, f_max, f_min, f_rain = F(14, "Bold"), F(11), F(22, "Bold"), F(22), F(13, "SemiBold")
    for i, (dt, code, tmax, tmin, rain) in enumerate(days):
        x = x0 + i * cw
        G.draw_icon(d, code, x + 26, y0 + h / 2 - 2, 40)
        tx = x + 58
        name = "Dnes" if dt == today else "Zítra" if dt == today + timedelta(days=1) else DAYS_CZ_CAP[dt.weekday()]
        d.text((tx, y0 + 2), name, font=f_day, fill=R if dt == today else K)
        d.text((tx + d.textlength(name, font=f_day) + 5, y0 + 4), f"{dt.day}. {dt.month}.", font=f_date, fill=K)
        if tmax is not None:
            s1 = fmt(tmax, 0) + "°"
            d.text((tx, y0 + 21), s1, font=f_max, fill=K)
            d.text((tx + d.textlength(s1, font=f_max), y0 + 21), " / " + fmt(tmin, 0) + "°", font=f_min, fill=K)
        if rain and rain >= 0.1:
            d.text((tx, y0 + 48), f"{fmt(rain)} mm", font=f_rain, fill=R)
        if i:
            dotted_v(d, x - 4, y0 + 4, y0 + h - 4)


def nice_step(span):
    for s in (1, 2, 5, 10):
        if span / s <= 4:
            return s
    return 20


def draw_graph(d, meas, fc, now_utc, x0, y0, w, h):
    """Tři celé dny (včera 0:00 – zítra 24:00), teplota vlevo, srážky vpravo."""
    f_s, f_sb, f_day = F(12), F(12, "Bold"), F(13, "Bold")
    now_l = now_utc.astimezone(TZ)
    day0 = now_l.date() - timedelta(days=1)
    mids = [datetime(day0.year, day0.month, day0.day, tzinfo=TZ) + timedelta(days=k) for k in range(4)]
    mids = [datetime.combine(m.date(), datetime.min.time(), TZ).astimezone(timezone.utc) for m in mids]
    t0, t1 = mids[0], mids[-1]
    px0, px1, py0, py1 = x0 + 26, x0 + w - 30, y0 + 22, y0 + h - 18
    X = lambda t: px0 + (px1 - px0) * (t - t0).total_seconds() / (t1 - t0).total_seconds()

    T = [(t, v) for t, v in meas.get("T", []) if t0 <= t <= now_utc]
    f_start = (T[-1][0] if T else now_utc) - timedelta(hours=1)
    FC = [(r[0], r[1]) for r in fc if f_start <= r[0] <= t1 and r[1] is not None]
    vals = [v for _, v in T] + [v for _, v in FC] or [0, 5]
    lo, hi = math.floor(min(vals)) - 1, math.ceil(max(vals)) + 1
    step = nice_step(hi - lo)
    lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
    if hi - lo < 4:
        hi = lo + 4
    Y = lambda v: py1 - (py1 - py0) * (v - lo) / (hi - lo)

    # srážky po hodinách: naměřené (SRA10M) a ALADIN po poslední naměřené hodině
    hour0 = lambda t: t.replace(minute=0, second=0, microsecond=0)
    pm = {}
    for t, v in meas.get("SRA10M", []):
        if t0 < t <= now_utc:
            k = hour0(t - timedelta(minutes=1))
            pm[k] = pm.get(k, 0.0) + v
    last = max(pm) + timedelta(hours=1) if pm else hour0(now_utc)
    pf = {r[0] - timedelta(hours=1): r[2] for r in fc
          if r[2] is not None and r[0] - timedelta(hours=1) >= last and r[0] <= t1}
    pmax = max([2.0] + list(pm.values()) + list(pf.values()))
    pmax = math.ceil(pmax)
    P = lambda p: (py1 - py0) * 0.45 * min(p, pmax) / pmax
    for rows, col in ((pm, K), (pf, R)):
        for t, p in rows.items():
            if p > 0.05:
                d.rectangle([X(t) + 1, py1 - max(2, P(p)), X(t + timedelta(hours=1)) - 1, py1], fill=col)

    # legenda
    lx = x0 + w - 300
    d.line([(lx, y0 + 7), (lx + 18, y0 + 7)], fill=K, width=3)
    d.text((lx + 22, y0 - 1), "měřeno", font=f_s, fill=K)
    dashed_line(d, [(lx + 80, y0 + 7), (lx + 98, y0 + 7)], R, 3, dash=5, gap=3)
    d.text((lx + 102, y0 - 1), "ALADIN", font=f_s, fill=R)
    d.rectangle([lx + 160, y0 + 2, lx + 166, y0 + 12], fill=K)
    d.rectangle([lx + 168, y0 + 2, lx + 174, y0 + 12], fill=R)
    d.text((lx + 180, y0 - 1), "srážky mm/h", font=f_s, fill=K)

    # osa teplot vlevo
    v = lo
    while v <= hi:
        y = Y(v)
        if v == 0:
            d.line([(px0, y), (px1, y)], fill=K, width=1)
        else:
            dotted_h(d, px0, px1, y, 5)
        s = fmt(v, 0)
        d.text((px0 - 6 - d.textlength(s, font=f_s), y - 8), s, font=f_s, fill=K)
        v += step
    d.text((px0 - 22, y0 - 1), "°C", font=f_sb, fill=K)
    # osa srážek vpravo
    pstep = 1 if pmax <= 3 else 2 if pmax <= 6 else 5
    p = pstep
    while p <= pmax:
        y = py1 - P(p)
        dotted_h(d, px1 - 6, px1 + 2, y, 2)
        d.text((px1 + 8, y - 8), str(p), font=f_s, fill=R)
        p += pstep
    d.text((px1 + 4, py1 - P(pmax) - 24), "mm", font=f_sb, fill=R)
    d.line([(px0, py1), (px1, py1)], fill=K, width=1)

    # dny: plné čáry o půlnoci, název uprostřed, hodiny 6 / 12 / 18
    for m in mids:
        d.line([(X(m), py0 - 4), (X(m), py1 + 4)], fill=K, width=1)
    for a, b in zip(mids, mids[1:]):
        ld = a.astimezone(TZ)
        lab = f"{DAYS_CZ[ld.weekday()]} {ld.day}."
        xc = (X(a) + X(b)) / 2
        tw = d.textlength(lab, font=f_day)
        d.rectangle([xc - tw / 2 - 3, py0 - 2, xc + tw / 2 + 3, py0 + 14], fill=B)
        d.text((xc - tw / 2, py0 - 2), lab, font=f_day, fill=R if ld.date() == now_l.date() else K)
        for hh in (6, 12, 18):
            xx = X(a + timedelta(hours=hh))
            d.line([(xx, py1), (xx, py1 + 3)], fill=K)
            s = str(hh)
            d.text((xx - d.textlength(s, font=f_s) / 2, py1 + 3), s, font=f_s, fill=K)

    # křivky
    if len(T) > 1:
        d.line([(X(t), Y(v)) for t, v in T], fill=K, width=3, joint="curve")
    if len(FC) > 1:
        dashed_line(d, [(X(t), Y(v)) for t, v in FC], R, 3)

    # teď a včera ve stejný čas: tečka a hodnota pro srovnání
    if T:
        t_now, v_now = T[-1]
        y_old = [(t, v) for t, v in T if abs((t - (t_now - timedelta(days=1))).total_seconds()) <= 600]
        marks = [(t_now, v_now)]
        if y_old:
            marks.insert(0, min(y_old, key=lambda q: abs((q[0] - (t_now - timedelta(days=1))).total_seconds())))
        for i, (t, v) in enumerate(marks):
            x, y = X(t), Y(v)
            d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=R)
            s = fmt(v) + "°"
            tw = d.textlength(s, font=f_sb)
            yy = y - 22 if y - 22 > py0 + 14 else y + 8
            d.rectangle([x - tw / 2 - 2, yy + 2, x + tw / 2 + 2, yy + 16], fill=B)
            d.text((x - tw / 2, yy), s, font=f_sb, fill=R)

    # maximum ve dne (9–19 h) a minimum v noci (21–9 h)
    allp = [(t, v, K) for t, v in T] + [(t, v, R) for t, v in FC if not T or t > T[-1][0]]
    for a in mids[:-1]:
        for up, ha, hb in ((True, 9, 19), (False, -3, 9)):
            pts = [q for q in allp if a + timedelta(hours=ha) <= q[0] < a + timedelta(hours=hb)]
            if not pts:
                continue
            t, v, col = (max if up else min)(pts, key=lambda q: q[1])
            if not (t0 + timedelta(hours=2) < t < t1 - timedelta(hours=2)):
                continue
            s = fmt(v, 0) + "°"
            tw = d.textlength(s, font=f_sb)
            xx = min(max(X(t) - tw / 2, px0 + 2), px1 - tw - 2)
            yy = Y(v) - 18 if up else Y(v) + 5
            yy = min(max(yy, py0 + 14), py1 - 16)
            d.rectangle([xx - 1, yy + 2, xx + tw + 1, yy + 15], fill=B)
            d.text((xx, yy), s, font=f_sb, fill=col)


def render(meas, fc, days, mhd_rows, now_utc, rad=None):
    img = Image.new("RGB", (W * S, H * S), B)
    d = SD(ImageDraw.Draw(img))
    today = now_utc.astimezone(TZ).date()
    draw_now(d, meas)
    if mhd_rows:
        draw_mhd(d, mhd_rows)
    d.line([(CAL_X, 10), (CAL_X, TOP_H - 8)], fill=K, width=1)
    d.line([(MAP_X - 8, 10), (MAP_X - 8, TOP_H - 8)], fill=K, width=1)
    RAD.draw_map(d, MAP_X, 8, W - M - MAP_X, TOP_H - 14, rad, F(11, "SemiBold"), TZ)
    d.line([(M, TOP_H), (W - M, TOP_H)], fill=K, width=1)
    draw_forecast(d, days, today, M, TOP_H + 8, W - 2 * M, 66)
    d.line([(M, TOP_H + 80), (W - M, TOP_H + 80)], fill=K, width=1)
    draw_graph(d, meas, fc, now_utc, M, TOP_H + 88, W - 2 * M, H - TOP_H - 90)
    return to_three_colors(img)


def demo_radar(now_utc):
    """Vymyšlený radarový snímek pro test bez sítě."""
    img = Image.new("RGBA", (950, 640), (0, 0, 0, 0))
    dd = ImageDraw.Draw(img)
    for (cx, cy, r0), cols in (((330, 330, 90), [(0, 0, 252), (0, 160, 0), (156, 220, 0), (252, 132, 0), (252, 0, 0)]),
                               ((620, 420, 60), [(48, 0, 168), (0, 108, 192), (52, 216, 0)])):
        for k, c in enumerate(cols):
            r = r0 * (1 - k / len(cols))
            dd.ellipse([cx - r * 1.6, cy - r, cx + r * 1.6, cy + r], fill=c + (255,))
    return img, now_utc.replace(second=0, microsecond=0)


def safe(fn, default):
    try:
        return fn()
    except Exception:
        traceback.print_exc()
        return default


def main():
    now_utc = datetime.now(timezone.utc)
    if "--demo" in sys.argv:
        meas, fc = G.demo_data(now_utc)
        days = [(d_, c, tx, tn, r) for d_, c, tx, tn, r in G.demo_daily(now_utc)]
        rows = [("", "Braník", ["08:16", "08:19", "08:22", "08:25", "08:34"]),
                ("", "Budějárna", ["08:16", "08:36", "08:56", "09:26", "09:56"]),
                ("", "Kačerov", ["08:13", "08:21", "08:28", "08:38", "08:50"])]
        rad = demo_radar(now_utc)
    else:
        meas = safe(lambda: G.chmu_measurements(now_utc), {})
        fc = safe(G.aladin_forecast, [])
        days = safe(G.daily_forecast, [])
        rows = safe(lambda: (mhd.ensure_cache(), mhd.next_departures(now_utc.astimezone(TZ)))[1], [])
        rad = safe(RAD.fetch_latest, None)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    render(meas, fc, days, rows, now_utc, rad).save(OUT)
    print("Uloženo", OUT)


if __name__ == "__main__":
    main()
