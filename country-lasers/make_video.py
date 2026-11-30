"""Country Lasers — vertical 1080x1920 @60fps short.
Country-flag balls bounce in a neon arena; lasers eliminate them; last one wins.

Usage:  python3 make_video.py --flags <dir with 1x1 svg flags> --out video.mp4
"""
import argparse, math, os, pickle, random, subprocess, sys, wave
from multiprocessing import Pool
import numpy as np
import cairocffi as cairo

W, H, FPS = 1080, 1920, 60
SUB = 4                      # physics substeps per frame
DT = 1.0 / FPS / SUB
R = 38                       # ball radius
SPEED = 430.0
AX0, AY0, AX1, AY1 = 60, 360, 1020, 1530   # arena
AR = 46                      # arena corner radius
FONT = "DejaVu Sans"

COUNTRIES = [
    ("ru", "Россия"), ("us", "США"), ("cn", "Китай"), ("de", "Германия"),
    ("fr", "Франция"), ("br", "Бразилия"), ("jp", "Япония"), ("tr", "Турция"),
    ("kz", "Казахстан"), ("gb", "Британия"), ("in", "Индия"), ("it", "Италия"),
]
N = len(COUNTRIES)

# ----------------------------------------------------------------- lasers
# kind 'rot': centre (cx,cy), half-length L, angle a0 + w*t
# kind 'slide': from wall, horizontal or vertical, oscillating
LASERS = [
    dict(kind="rot", start=1.6, cx=540, cy=945, L=95, a0=0.3, w=1.1),
    dict(kind="slide", start=20.0, side="left", L=150, base=700, amp=280, w=0.8, ph=0.0),
    dict(kind="slide", start=34.0, side="right", L=150, base=1190, amp=280, w=0.7, ph=1.7),
    dict(kind="rot", start=44.0, cx=330, cy=1250, L=90, a0=2.0, w=-1.5),
    dict(kind="rot", start=52.0, cx=760, cy=620, L=90, a0=0.9, w=1.7),
]
LIVES = 3
INV_T = 1.0
CHARGE = 1.3                 # warning time before a laser becomes deadly


def laser_seg(l, t):
    tt = t - l["start"]
    if l["kind"] == "rot":
        ramp = 1 + 0.012 * max(0, t - 20)
        a = l["a0"] + l["w"] * tt * ramp
        dx, dy = math.cos(a) * l["L"], math.sin(a) * l["L"]
        return l["cx"] - dx, l["cy"] - dy, l["cx"] + dx, l["cy"] + dy
    y = l["base"] + l["amp"] * math.sin(l["w"] * tt + l["ph"])
    if l["side"] == "left":
        return AX0, y, AX0 + l["L"], y
    return AX1 - l["L"], y, AX1, y


def laser_state(l, t):
    """0 = hidden, (0,1) charging, 1 = deadly"""
    if t < l["start"] - CHARGE:
        return 0.0
    if t < l["start"]:
        return max(1e-3, (t - (l["start"] - CHARGE)) / CHARGE)
    return 1.0


def seg_dist(px, py, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    L2 = vx * vx + vy * vy
    u = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / L2))
    qx, qy = x1 + u * vx, y1 + u * vy
    return math.hypot(px - qx, py - qy)


# ----------------------------------------------------------------- simulation
def simulate(seed, max_t=95.0):
    rng = random.Random(seed)
    pos = []
    while len(pos) < N:
        x = rng.uniform(AX0 + R + 20, AX1 - R - 20)
        y = rng.uniform(AY0 + R + 20, AY1 - R - 20)
        if math.hypot(x - 540, y - 945) < 300:
            continue
        if all(math.hypot(x - a, y - b) > 2.6 * R for a, b in pos):
            pos.append((x, y))
    p = np.array(pos, float)
    ang = np.array([rng.uniform(0, 2 * math.pi) for _ in range(N)])
    v = np.stack([np.cos(ang), np.sin(ang)], 1) * SPEED
    alive = np.ones(N, bool)
    hp = np.full(N, LIVES)
    inv = np.zeros(N)
    frames_p, frames_alive, frames_hp = [], [], []
    hits = []
    deaths, bounces = [], []           # (frame, id, x, y), (frame, id, kind)
    end_frame = None
    f = 0
    ix0, iy0, ix1, iy1 = AX0 + AR, AY0 + AR, AX1 - AR, AY1 - AR
    while f < int(max_t * FPS):
        t0 = f / FPS
        for s in range(SUB):
            t = t0 + s * DT
            if end_frame is None:
                p[alive] += v[alive] * DT
            # walls (rounded rect)
            for i in np.nonzero(alive)[0]:
                qx = min(max(p[i, 0], ix0), ix1)
                qy = min(max(p[i, 1], iy0), iy1)
                dx, dy = p[i, 0] - qx, p[i, 1] - qy
                d = math.hypot(dx, dy)
                if d > AR - R:
                    nx, ny = dx / d, dy / d
                    p[i, 0] = qx + nx * (AR - R)
                    p[i, 1] = qy + ny * (AR - R)
                    vn = v[i, 0] * nx + v[i, 1] * ny
                    if vn > 0:
                        v[i, 0] -= 2 * vn * nx
                        v[i, 1] -= 2 * vn * ny
                        # small random deflection avoids boring loops
                        a = rng.uniform(-0.06, 0.06)
                        c, sn = math.cos(a), math.sin(a)
                        v[i] = [v[i, 0] * c - v[i, 1] * sn, v[i, 0] * sn + v[i, 1] * c]
                        bounces.append((f, int(i), 0))
            # ball-ball
            idx = np.nonzero(alive)[0]
            for a_ in range(len(idx)):
                for b_ in range(a_ + 1, len(idx)):
                    i, j = idx[a_], idx[b_]
                    dx, dy = p[j, 0] - p[i, 0], p[j, 1] - p[i, 1]
                    d = math.hypot(dx, dy)
                    if 0 < d < 2 * R:
                        nx, ny = dx / d, dy / d
                        ov = 2 * R - d
                        p[i] -= (nx * ov / 2, ny * ov / 2)
                        p[j] += (nx * ov / 2, ny * ov / 2)
                        rv = (v[i, 0] - v[j, 0]) * nx + (v[i, 1] - v[j, 1]) * ny
                        if rv > 0:
                            v[i] -= (rv * nx, rv * ny)
                            v[j] += (rv * nx, rv * ny)
                            bounces.append((f, int(i), 1))
            # keep constant speed
            sp = np.linalg.norm(v, axis=1, keepdims=True)
            v = v / np.maximum(sp, 1e-6) * SPEED
            # lasers
            inv = np.maximum(0, inv - DT)
            if end_frame is None:
                for l in LASERS:
                    if laser_state(l, t) < 1:
                        continue
                    seg = laser_seg(l, t)
                    for i in np.nonzero(alive)[0]:
                        if inv[i] > 0:
                            continue
                        if seg_dist(p[i, 0], p[i, 1], *seg) < R - 3:
                            hp[i] -= 1
                            if hp[i] <= 0:
                                alive[i] = False
                                deaths.append((f, int(i), float(p[i, 0]), float(p[i, 1])))
                            else:
                                inv[i] = INV_T
                                hits.append((f, int(i), float(p[i, 0]), float(p[i, 1])))
                                # knock the ball away from the beam
                                x1, y1, x2, y2 = seg
                                vx, vy = x2 - x1, y2 - y1
                                L2 = vx * vx + vy * vy
                                u = max(0.0, min(1.0, ((p[i, 0] - x1) * vx + (p[i, 1] - y1) * vy) / L2))
                                nx, ny = p[i, 0] - (x1 + u * vx), p[i, 1] - (y1 + u * vy)
                                d = math.hypot(nx, ny) or 1.0
                                nx, ny = nx / d, ny / d
                                vn = v[i, 0] * nx + v[i, 1] * ny
                                if vn < 0:
                                    v[i, 0] -= 2 * vn * nx
                                    v[i, 1] -= 2 * vn * ny
                if alive.sum() == 1:
                    end_frame = f
        frames_p.append(p.copy())
        frames_alive.append(alive.copy())
        frames_hp.append(hp.copy())
        f += 1
        if end_frame is not None and f > end_frame + int(5.0 * FPS):
            break
    return dict(seed=seed, p=np.array(frames_p), alive=np.array(frames_alive),
                deaths=deaths, bounces=bounces, end=end_frame,
                hp=np.array(frames_hp), hits=hits)


def score(sim):
    """lower is better; None if the game never finishes"""
    if sim["end"] is None:
        return None
    t = [d[0] / FPS for d in sim["deaths"]]
    gaps = np.diff([0] + t)
    dur = sim["end"] / FPS
    pen = abs(dur - 55) * 0.6
    pen += 6 * sum(g < 1.2 for g in gaps[1:])
    pen += 3 * max(0, 7 - t[0])
    pen += float(np.std(gaps))
    return pen


# ----------------------------------------------------------------- assets
def load_flags(flag_dir, size):
    import cairosvg, io
    from PIL import Image
    surfs, colors = [], []
    for code, _ in COUNTRIES:
        png = cairosvg.svg2png(url=os.path.join(flag_dir, code + ".svg"),
                               output_width=size, output_height=size)
        im = Image.open(io.BytesIO(png)).convert("RGBA")
        arr = np.asarray(im).astype(float)[..., :3] / 255
        mx, mn = arr.max(-1), arr.min(-1)
        sat = (mx - mn)
        m = sat > 0.35
        col = arr[m].mean(0) if m.sum() > 50 else np.array([0.8, 0.85, 1.0])
        colors.append(tuple(col))
        pal = arr.reshape(-1, 3)
        surfs.append((png, pal[::97].tolist()))
    return surfs, colors


def surface_from_png(png):
    import io
    return cairo.ImageSurface.create_from_png(io.BytesIO(png))


# ----------------------------------------------------------------- drawing helpers
def rrect(ctx, x0, y0, x1, y1, r):
    ctx.new_sub_path()
    ctx.arc(x1 - r, y0 + r, r, -math.pi / 2, 0)
    ctx.arc(x1 - r, y1 - r, r, 0, math.pi / 2)
    ctx.arc(x0 + r, y1 - r, r, math.pi / 2, math.pi)
    ctx.arc(x0 + r, y0 + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


def text(ctx, s, x, y, size, rgba=(1, 1, 1, 1), bold=True, anchor="c", glow=None):
    ctx.select_font_face(FONT, cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    ext = ctx.text_extents(s)
    if anchor == "c":
        tx = x - ext[4] / 2
    elif anchor == "l":
        tx = x
    else:
        tx = x - ext[4]
    ty = y + size * 0.36
    if glow:
        for w, a in ((16, 0.10), (9, 0.18), (4, 0.35)):
            ctx.move_to(tx, ty)
            ctx.text_path(s)
            ctx.set_source_rgba(*glow, a)
            ctx.set_line_width(w)
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            ctx.stroke()
    ctx.move_to(tx, ty)
    ctx.set_source_rgba(*rgba)
    ctx.show_text(s)
    return ext[4]


def glow_circle(ctx, x, y, r, col, a=0.5, spread=2.2):
    g = cairo.RadialGradient(x, y, r * 0.6, x, y, r * spread)
    g.add_color_stop_rgba(0, *col, a)
    g.add_color_stop_rgba(1, *col, 0)
    ctx.set_source(g)
    ctx.arc(x, y, r * spread, 0, 2 * math.pi)
    ctx.fill()


def draw_flag_ball(ctx, surf, x, y, r, alpha=1.0, rim=(1, 1, 1)):
    ctx.save()
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.clip()
    s = 2 * r / surf.get_width()
    ctx.translate(x - r, y - r)
    ctx.scale(s, s)
    ctx.set_source_surface(surf, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_BEST)
    ctx.paint_with_alpha(alpha)
    ctx.restore()
    # glossy shading
    g = cairo.RadialGradient(x - r * 0.35, y - r * 0.45, r * 0.05, x, y, r)
    g.add_color_stop_rgba(0, 1, 1, 1, 0.45 * alpha)
    g.add_color_stop_rgba(0.45, 1, 1, 1, 0.0)
    g.add_color_stop_rgba(0.85, 0, 0, 0, 0.0)
    g.add_color_stop_rgba(1, 0, 0, 0, 0.35 * alpha)
    ctx.set_source(g)
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.fill()
    ctx.set_source_rgba(*rim, 0.95 * alpha)
    ctx.set_line_width(max(2, r * 0.09))
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.stroke()


def ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


LASER_COL = (1.0, 0.16, 0.30)
NEON = (0.36, 0.95, 1.0)


def draw_laser(ctx, seg, st, t):
    x1, y1, x2, y2 = seg
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    if st < 1:
        blink = 0.5 + 0.5 * math.sin(t * 28)
        ctx.set_dash([18, 14], -t * 120)
        ctx.set_line_width(4)
        ctx.set_source_rgba(*LASER_COL, 0.25 + 0.45 * blink * st)
        ctx.move_to(x1, y1); ctx.line_to(x2, y2); ctx.stroke()
        ctx.set_dash([])
        for (x, y) in ((x1, y1), (x2, y2)):
            ctx.set_source_rgba(1, 1, 1, 0.5 + 0.4 * blink)
            ctx.arc(x, y, 8, 0, 2 * math.pi); ctx.fill()
            ctx.set_source_rgba(*LASER_COL, 0.8)
            ctx.set_line_width(3)
            ctx.arc(x, y, 14 + 10 * (1 - st), 0, 2 * math.pi); ctx.stroke()
        return
    flick = 0.85 + 0.15 * math.sin(t * 53.0) * math.sin(t * 31.0)
    for w, a in ((44, 0.06), (28, 0.10), (16, 0.22), (9, 0.55)):
        ctx.set_line_width(w)
        ctx.set_source_rgba(*LASER_COL, a * flick)
        ctx.move_to(x1, y1); ctx.line_to(x2, y2); ctx.stroke()
    ctx.set_line_width(5)
    ctx.set_source_rgba(1, 0.88, 0.92, 1)
    ctx.move_to(x1, y1); ctx.line_to(x2, y2); ctx.stroke()
    for (x, y) in ((x1, y1), (x2, y2)):
        glow_circle(ctx, x, y, 10, LASER_COL, 0.7, 3.0)
        ctx.set_source_rgba(1, 1, 1, 1)
        ctx.arc(x, y, 9, 0, 2 * math.pi); ctx.fill()


# ----------------------------------------------------------------- renderer
class Renderer:
    def __init__(self, sim, flags, colors):
        self.sim = sim
        self.colors = colors
        self.big = [surface_from_png(png) for png, _ in flags]
        self.pal = [pal for _, pal in flags]
        self.death_frame = {d[1]: d[0] for d in sim["deaths"]}
        self.death_pos = {d[1]: (d[2], d[3]) for d in sim["deaths"]}
        self.place = {}
        for k, d in enumerate(sim["deaths"]):
            self.place[d[1]] = N - k
        self.winner = [i for i in range(N) if i not in self.death_frame][0]
        self.bg = self.make_bg()
        self.hits_by = {}
        for h in sim["hits"]:
            self.hits_by.setdefault(h[1], []).append(h)
        # particles per death
        self.parts = {}
        for (f, i, x, y) in sim["deaths"]:
            rng = np.random.default_rng(1000 + i)
            n = 90
            a = rng.uniform(0, 2 * np.pi, n)
            sp = rng.uniform(250, 1300, n)
            cols = [self.pal[i][k] for k in rng.integers(0, len(self.pal[i]), n)]
            sizes = rng.uniform(4, 11, n)
            life = rng.uniform(0.6, 1.4, n)
            self.parts[i] = (a, sp, cols, sizes, life)
        rng = np.random.default_rng(7)
        nconf = 220
        self.conf = dict(x=rng.uniform(0, W, nconf), vy=rng.uniform(250, 650, nconf),
                         ph=rng.uniform(0, 6.28, nconf), delay=rng.uniform(0, 1.6, nconf),
                         col=[colors[self.winner] if k % 3 == 0 else
                              [(1, .85, .2), (1, 1, 1), (.36, .95, 1), (1, .3, .5)][k % 4]
                              for k in range(nconf)],
                         w=rng.uniform(10, 20, nconf), sw=rng.uniform(2, 6, nconf))

    def last_hit(self, i, f):
        best = None
        for (hf, j, _, _) in self.hits_by.get(i, ()):
            if hf <= f:
                best = (f - hf) / FPS
        return best

    def make_bg(self):
        s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
        c = cairo.Context(s)
        g = cairo.LinearGradient(0, 0, 0, H)
        g.add_color_stop_rgb(0, 0.05, 0.03, 0.13)
        g.add_color_stop_rgb(0.5, 0.08, 0.04, 0.17)
        g.add_color_stop_rgb(1, 0.04, 0.02, 0.10)
        c.set_source(g); c.paint()
        # soft colour blobs
        for (x, y, col, rr) in ((150, 300, (0.4, 0.1, 0.6), 600), (950, 1650, (0.1, 0.3, 0.6), 650),
                                (900, 500, (0.6, 0.1, 0.3), 420)):
            gg = cairo.RadialGradient(x, y, 0, x, y, rr)
            gg.add_color_stop_rgba(0, *col, 0.22)
            gg.add_color_stop_rgba(1, *col, 0)
            c.set_source(gg); c.paint()
        # arena fill + grid
        rrect(c, AX0, AY0, AX1, AY1, AR)
        c.set_source_rgba(0.03, 0.02, 0.08, 0.75); c.fill_preserve()
        c.save(); c.clip()
        c.set_line_width(1)
        c.set_source_rgba(0.5, 0.6, 1.0, 0.06)
        for x in range(AX0, AX1, 48):
            c.move_to(x + .5, AY0); c.line_to(x + .5, AY1)
        for y in range(AY0, AY1, 48):
            c.move_to(AX0, y + .5); c.line_to(AX1, y + .5)
        c.stroke()
        c.restore()
        # neon border
        for w, a in ((26, 0.06), (14, 0.12), (7, 0.3)):
            rrect(c, AX0, AY0, AX1, AY1, AR)
            c.set_source_rgba(*NEON, a); c.set_line_width(w); c.stroke()
        rrect(c, AX0, AY0, AX1, AY1, AR)
        c.set_source_rgba(0.75, 1, 1, 0.95); c.set_line_width(3); c.stroke()
        # title
        text(c, "КАКАЯ СТРАНА", W / 2, 120, 76, glow=(1, 0.3, 0.5))
        text(c, "ПЕРЕЖИВЁТ ЛАЗЕРЫ?", W / 2, 212, 76, glow=(1, 0.3, 0.5))
        return s

    def frame(self, f):
        sim = self.sim
        t = f / FPS
        end = sim["end"]
        P = sim["p"][min(f, len(sim["p"]) - 1)]
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
        ctx = cairo.Context(surf)
        ctx.set_source_surface(self.bg); ctx.paint()

        # screen shake from recent deaths
        shake = 0.0
        for d in sim["deaths"]:
            dt = (f - d[0]) / FPS
            if 0 <= dt < 0.35:
                shake = max(shake, 14 * (1 - dt / 0.35) ** 2)
        for h in sim["hits"]:
            dt = (f - h[0]) / FPS
            if 0 <= dt < 0.18:
                shake = max(shake, 6 * (1 - dt / 0.18))
        if shake:
            ctx.translate(shake * math.sin(f * 2.1), shake * math.cos(f * 1.7))

        win_t = (f - end) / FPS if f >= end else -1
        game_alpha = 1.0 if win_t < 0 else max(0.0, 1 - win_t / 0.6)

        # ---- counter
        alive_n = int(sim["alive"][min(f, len(sim["alive"]) - 1)].sum())
        last_change = max([d[0] for d in sim["deaths"] if d[0] <= f], default=-999)
        pulse = max(0, 1 - (f - last_change) / 20)
        ctx.save()
        ctx.translate(W / 2, 300)
        ctx.scale(1 + 0.25 * pulse, 1 + 0.25 * pulse)
        text(ctx, f"ОСТАЛОСЬ: {alive_n}", 0, 0, 46,
             rgba=(1, 1 - 0.6 * pulse, 1 - 0.6 * pulse, 1), glow=NEON)
        ctx.restore()

        ctx.save()
        rrect(ctx, AX0, AY0, AX1, AY1, AR)
        ctx.clip()

        # ---- lasers
        if game_alpha > 0:
            ctx.push_group()
            for l in LASERS:
                st = laser_state(l, t if f < end else end / FPS)
                if st > 0:
                    draw_laser(ctx, laser_seg(l, t if f < end else end / FPS), st, t)
            ctx.pop_group_to_source()
            ctx.paint_with_alpha(game_alpha)

        # ---- trails
        for i in range(N):
            df = self.death_frame.get(i, 10 ** 9)
            if f >= df or win_t >= 0:
                continue
            col = self.colors[i]
            n = 16
            for k in range(n, 0, -1):
                ff = f - k * 2
                if ff < 0:
                    continue
                x, y = sim["p"][ff][i]
                a = (1 - k / n) * 0.35
                ctx.set_source_rgba(*col, a)
                ctx.arc(x, y, R * (0.35 + 0.55 * (1 - k / n)), 0, 2 * math.pi)
                ctx.fill()

        # ---- balls
        for i in range(N):
            df = self.death_frame.get(i, 10 ** 9)
            if f >= df or (i == self.winner and win_t >= 0):
                continue
            x, y = P[i]
            sc = ease_out_back(min(1.0, max(0.0, (t - 0.05 * i) / 0.45)))
            if sc <= 0:
                continue
            hp = int(sim["hp"][min(f, len(sim["hp"]) - 1)][i])
            lh = self.last_hit(i, f)
            blink = 1.0
            if lh is not None and lh < INV_T:
                blink = 0.35 + 0.65 * (0.5 + 0.5 * math.cos(lh * 40))
            glow_circle(ctx, x, y, R * sc, self.colors[i], 0.45)
            draw_flag_ball(ctx, self.big[i], x, y, R * sc, alpha=blink)
            if lh is not None and lh < 0.35:
                ctx.set_source_rgba(*LASER_COL, 0.9 * (1 - lh / 0.35))
                ctx.set_line_width(6)
                ctx.arc(x, y, R * sc + 4, 0, 2 * math.pi); ctx.stroke()
            # lives: arc segments around the ball
            if sc > 0.9 and win_t < 0:
                for k in range(LIVES):
                    a0 = -math.pi / 2 - 0.62 + k * 0.44
                    ctx.set_line_width(6)
                    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
                    if k < hp:
                        ctx.set_source_rgba(0.35, 1, 0.55, 0.95)
                    else:
                        ctx.set_source_rgba(1, 1, 1, 0.18)
                    ctx.arc(x, y, R + 9, a0, a0 + 0.3); ctx.stroke()

        # ---- hit sparks
        for (hf, i, x, y) in sim["hits"]:
            dt = (f - hf) / FPS
            if dt < 0 or dt > 0.9:
                continue
            rng = np.random.default_rng(hf * 31 + i)
            a = rng.uniform(0, 2 * np.pi, 26); sp = rng.uniform(200, 700, 26)
            dist = sp * (1 - math.exp(-5 * dt)) / 5
            al = max(0, 1 - dt / 0.6)
            ctx.set_line_cap(cairo.LINE_CAP_ROUND)
            for j in range(26):
                px, py = x + math.cos(a[j]) * dist[j], y + math.sin(a[j]) * dist[j]
                ctx.set_source_rgba(1, 0.75 + 0.25 * (j % 2), 0.4, al)
                ctx.set_line_width(4)
                ctx.move_to(px, py)
                ctx.line_to(px - math.cos(a[j]) * 16 * al, py - math.sin(a[j]) * 16 * al)
                ctx.stroke()
            if dt < 0.12:
                glow_circle(ctx, x, y, 40, (1, 0.6, 0.6), 0.8 * (1 - dt / 0.12), 2.5)
            fa = max(0, 1 - dt / 0.9)
            text(ctx, "-1", x + 30, y - 60 - 70 * dt, 44, rgba=(1, 0.3, 0.4, fa), glow=(0.4, 0, 0.1))

        # ---- explosions
        for (df, i, x, y) in sim["deaths"]:
            dt = (f - df) / FPS
            if dt < 0 or dt > 1.6:
                continue
            # flash
            if dt < 0.25:
                glow_circle(ctx, x, y, 45, (1, 0.95, 0.9), 0.85 * (1 - dt / 0.25), 1.8)
            # shockwave
            if dt < 0.6:
                ctx.set_line_width(10 * (1 - dt / 0.6) + 1)
                ctx.set_source_rgba(*self.colors[i], 1 - dt / 0.6)
                ctx.arc(x, y, R + 420 * (1 - (1 - dt / 0.6) ** 3), 0, 2 * math.pi)
                ctx.stroke()
            a, sp, cols, sizes, life = self.parts[i]
            k = 3.2
            dist = sp * (1 - math.exp(-k * dt)) / k
            for j in range(len(a)):
                if dt > life[j]:
                    continue
                al = 1 - dt / life[j]
                px = x + math.cos(a[j]) * dist[j]
                py = y + math.sin(a[j]) * dist[j] + 120 * dt * dt
                ctx.set_source_rgba(*cols[j], al)
                ctx.arc(px, py, sizes[j] * (0.4 + 0.6 * al), 0, 2 * math.pi)
                ctx.fill()
        ctx.restore()

        # ---- elimination toast
        for (df, i, x, y) in sim["deaths"]:
            dt = (f - df) / FPS
            if 0 <= dt < 1.5:
                a = min(1, dt / 0.12) * min(1, (1.5 - dt) / 0.3)
                yy = 1460 - 30 * ease_out_back(min(1, dt / 0.3))
                ctx.save()
                ctx.push_group()
                name = COUNTRIES[i][1]
                ctx.select_font_face(FONT, 0, cairo.FONT_WEIGHT_BOLD)
                ctx.set_font_size(40)
                msg = f"{name} — выбывает!"
                tw = ctx.text_extents(msg)[4]
                bw = tw + 110
                rrect(ctx, W / 2 - bw / 2, yy - 38, W / 2 + bw / 2, yy + 38, 38)
                ctx.set_source_rgba(0.12, 0.02, 0.06, 0.88); ctx.fill_preserve()
                ctx.set_source_rgba(*LASER_COL, 1); ctx.set_line_width(3); ctx.stroke()
                draw_flag_ball(ctx, self.big[i], W / 2 - bw / 2 + 40, yy, 24)
                text(ctx, msg, W / 2 - bw / 2 + 78, yy, 40, anchor="l")
                ctx.pop_group_to_source()
                ctx.paint_with_alpha(a)
                ctx.restore()

        if shake:
            ctx.identity_matrix()

        # ---- bottom roster
        cols_n, cw, ch = 4, 240, 104
        x0 = (W - cols_n * cw) / 2
        y0 = 1575
        for k in range(N):
            cx = x0 + (k % cols_n) * cw + cw / 2
            cy = y0 + (k // cols_n) * ch + ch / 2
            dead = f >= self.death_frame.get(k, 10 ** 9)
            is_w = k == self.winner and win_t >= 0
            rrect(ctx, cx - cw / 2 + 8, cy - ch / 2 + 8, cx + cw / 2 - 8, cy + ch / 2 - 8, 22)
            if is_w:
                ctx.set_source_rgba(1, 0.8, 0.2, 0.25); ctx.fill_preserve()
                ctx.set_source_rgba(1, 0.85, 0.2, 1)
            else:
                ctx.set_source_rgba(1, 1, 1, 0.05 if dead else 0.09); ctx.fill_preserve()
                ctx.set_source_rgba(*(LASER_COL if dead else (1, 1, 1)), 0.35 if dead else 0.25)
            ctx.set_line_width(2); ctx.stroke()
            draw_flag_ball(ctx, self.big[k], cx - cw / 2 + 50, cy, 26, alpha=0.3 if dead else 1)
            nm = COUNTRIES[k][1]
            fs = 25 if len(nm) <= 7 else 22
            text(ctx, nm, cx - cw / 2 + 86, cy - 13, fs,
                 rgba=(1, 1, 1, 0.35 if dead else 1), anchor="l")
            if not dead:
                hp = int(sim["hp"][min(f, len(sim["hp"]) - 1)][k])
                for h in range(LIVES):
                    text(ctx, "\u2665", cx - cw / 2 + 98 + h * 30, cy + 19, 24,
                         rgba=(1, 0.25, 0.4, 1) if h < hp else (1, 1, 1, 0.15), anchor="c")
            if dead:
                text(ctx, f"#{self.place[k]} место", cx - cw / 2 + 86, cy + 18, 19,
                     rgba=(*LASER_COL, 0.9), bold=False, anchor="l")
                ctx.set_source_rgba(*LASER_COL, 0.85); ctx.set_line_width(4)
                bx, by = cx - cw / 2 + 50, cy
                ctx.move_to(bx - 15, by - 15); ctx.line_to(bx + 15, by + 15)
                ctx.move_to(bx + 15, by - 15); ctx.line_to(bx - 15, by + 15); ctx.stroke()

        # ---- winner sequence
        if win_t >= 0:
            i = self.winner
            sx, sy = sim["p"][end][i]
            k = min(1.0, win_t / 0.9)
            e = 1 - (1 - k) ** 3
            x = sx + (540 - sx) * e
            y = sy + (930 - sy) * e
            r = R + (190 - R) * ease_out_back(k)
            dim = min(0.6, win_t)
            rrect(ctx, AX0, AY0, AX1, AY1, AR)
            ctx.set_source_rgba(0, 0, 0, dim); ctx.fill()
            # rays
            ctx.save(); ctx.translate(x, y); ctx.rotate(win_t * 0.5)
            for j in range(16):
                ctx.rotate(2 * math.pi / 16)
                ctx.move_to(0, 0); ctx.line_to(700, -60); ctx.line_to(700, 60); ctx.close_path()
                ctx.set_source_rgba(1, 0.85, 0.3, 0.07 * min(1, win_t)); ctx.fill()
            ctx.restore()
            glow_circle(ctx, x, y, r, self.colors[i], 0.7, 1.9)
            draw_flag_ball(ctx, self.big[i], x, y, r, rim=(1, 0.85, 0.25))
            if win_t > 0.6:
                a = min(1, (win_t - 0.6) / 0.3)
                sc = ease_out_back(min(1, (win_t - 0.6) / 0.4))
                ctx.save(); ctx.translate(W / 2, 1210); ctx.scale(sc, sc)
                ctx.push_group()
                text(ctx, "ПОБЕДИТЕЛЬ", 0, 0, 92, rgba=(1, 0.86, 0.25, 1), glow=(1, 0.6, 0.1))
                text(ctx, COUNTRIES[i][1].upper(), 0, 115, 80, glow=self.colors[i])
                ctx.pop_group_to_source(); ctx.paint_with_alpha(a)
                ctx.restore()
            c = self.conf
            for j in range(len(c["x"])):
                tt = win_t - 0.5 - c["delay"][j]
                if tt < 0:
                    continue
                cy = -30 + c["vy"][j] * tt
                cx = c["x"][j] + 40 * math.sin(tt * 3 + c["ph"][j])
                ctx.save(); ctx.translate(cx, cy); ctx.rotate(tt * 5 + c["ph"][j])
                ctx.scale(1, abs(math.sin(tt * 6 + c["ph"][j])) + 0.15)
                ctx.set_source_rgb(*c["col"][j])
                ctx.rectangle(-c["w"][j] / 2, -c["sw"][j] * 1.5, c["w"][j], c["sw"][j] * 3)
                ctx.fill(); ctx.restore()

        # intro "3-2-1"? simple fade-in
        if t < 0.4:
            ctx.set_source_rgba(0, 0, 0, 1 - t / 0.4); ctx.paint()
        surf.flush()
        return bytes(surf.get_data())


_R = None


def _init(sim, flags, colors):
    global _R
    _R = Renderer(sim, [(png, pal) for png, pal in flags], colors)


def _render_chunk(args):
    a, b, path = args
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
           "-crf", "16", "-pix_fmt", "yuv420p", "-threads", "1", path]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(a, b):
        pr.stdin.write(_R.frame(f))
    pr.stdin.close()
    pr.wait()
    return path


# ----------------------------------------------------------------- audio
SR = 44100


def make_audio(sim, nframes, path):
    n = int(nframes / FPS * SR) + SR
    out = np.zeros(n)
    rng = np.random.default_rng(3)
    # pad: slow minor chord progression
    prog = [(57, 60, 64), (53, 57, 60), (55, 59, 62), (52, 55, 59)]
    tt = np.arange(n) / SR
    bar = 4.0
    for k in range(int(n / SR / bar) + 1):
        a, b = int(k * bar * SR), min(n, int((k + 1) * bar * SR) + SR // 2)
        if a >= n:
            break
        seg = tt[a:b] - k * bar
        env = np.minimum(1, seg / 0.8) * np.clip((bar + 0.5 - seg) / 0.8, 0, 1)
        for m in prog[k % 4]:
            fr = 440 * 2 ** ((m - 69) / 12)
            out[a:b] += 0.018 * env * (np.sin(2 * np.pi * fr * seg) + 0.3 * np.sin(2 * np.pi * fr * 2.003 * seg))
        # soft kick-ish pulse
        for beat in range(4):
            s0 = a + int(beat * SR)
            L = int(0.25 * SR)
            if s0 + L < n:
                x = np.arange(L) / SR
                out[s0:s0 + L] += 0.05 * np.sin(2 * np.pi * (55 + 60 * np.exp(-x * 30)) * x) * np.exp(-x * 14)
    # bounces
    scale = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24]
    last = {}
    for (f, i, kind) in sim["bounces"]:
        if last.get(i, -99) > f - 3:
            continue
        last[i] = f
        s0 = int(f / FPS * SR)
        m = 72 + scale[(i * 3 + f // 30) % len(scale)]
        fr = 440 * 2 ** ((m - 69) / 12)
        L = int(0.18 * SR)
        x = np.arange(L) / SR
        tone = (np.sin(2 * np.pi * fr * x) + 0.35 * np.sin(4 * np.pi * fr * x)) * np.exp(-x * 26)
        if s0 + L < n:
            out[s0:s0 + L] += (0.06 if kind == 0 else 0.08) * tone
    # deaths: zap + boom + noise
    for (f, i, _, _) in sim["deaths"]:
        s0 = int(f / FPS * SR)
        L = int(0.9 * SR)
        if s0 + L >= n:
            continue
        x = np.arange(L) / SR
        zap = np.sign(np.sin(2 * np.pi * np.cumsum(1800 * np.exp(-x * 9) + 120) / SR)) * np.exp(-x * 10)
        boom = np.sin(2 * np.pi * np.cumsum(140 * np.exp(-x * 5) + 35) / SR) * np.exp(-x * 4.5)
        noise = rng.standard_normal(L)
        noise = np.convolve(noise, np.ones(12) / 12, "same") * np.exp(-x * 7)
        out[s0:s0 + L] += 0.10 * zap + 0.45 * boom + 0.35 * noise
    for (f, i, _, _) in sim["hits"]:
        s0 = int(f / FPS * SR)
        L = int(0.3 * SR)
        if s0 + L >= n:
            continue
        x = np.arange(L) / SR
        zap = np.sin(2 * np.pi * np.cumsum(2400 * np.exp(-x * 14) + 300) / SR) * np.exp(-x * 12)
        out[s0:s0 + L] += 0.16 * zap
    # charging warning beeps
    for l in LASERS:
        for b in range(3):
            s0 = int((l["start"] - CHARGE + b * 0.4) * SR)
            L = int(0.12 * SR)
            x = np.arange(L) / SR
            out[s0:s0 + L] += 0.07 * np.sign(np.sin(2 * np.pi * (880 if b < 2 else 1320) * x)) * np.exp(-x * 20)
    # victory fanfare
    s_end = int(sim["end"] / FPS * SR)
    for k, m in enumerate([60, 64, 67, 72, 76, 79, 84]):
        s0 = s_end + int((0.5 + k * 0.09) * SR)
        L = int(2.2 * SR)
        if s0 + L >= n:
            continue
        x = np.arange(L) / SR
        fr = 440 * 2 ** ((m - 69) / 12)
        out[s0:s0 + L] += 0.07 * (np.sin(2 * np.pi * fr * x) + 0.5 * np.sin(2 * np.pi * fr * 2 * x)
                                  + 0.25 * np.sin(2 * np.pi * fr * 3 * x)) * np.exp(-x * 1.6)
    out = out[:int(nframes / FPS * SR)]
    out = np.tanh(out * 1.4) * 0.85
    pcm = (out * 32767).astype(np.int16)
    st = np.stack([pcm, pcm], 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(st.tobytes())


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flags", required=True)
    ap.add_argument("--out", default="country_lasers.mp4")
    ap.add_argument("--work", default="work")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--preview", type=int, nargs="*", default=None,
                    help="only render these frame numbers to PNG")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    simp = os.path.join(a.work, "sim.pkl")
    if os.path.exists(simp) and a.seed is None:
        sim = pickle.load(open(simp, "rb"))
    else:
        best = None
        seeds = [a.seed] if a.seed is not None else range(1, 200)
        for s in seeds:
            sim = simulate(s)
            sc = score(sim)
            print("seed", s, "end", sim["end"] and sim["end"] / FPS, "score", sc, flush=True)
            if sc is not None and (best is None or sc < best[0]):
                best = (sc, sim)
                if sc < 4:
                    break
        if best is None:
            sys.exit("no good seed")
        sim = best[1]
        pickle.dump(sim, open(simp, "wb"))
    print("seed", sim["seed"], "deaths at", [round(d[0] / FPS, 1) for d in sim["deaths"]])
    flags, colors = load_flags(a.flags, 256)
    nframes = len(sim["p"])
    if a.preview is not None:
        _init(sim, flags, colors)
        for f in a.preview:
            s = cairo.ImageSurface.create_for_data(bytearray(_R.frame(f)), cairo.FORMAT_RGB24, W, H)
            s.write_to_png(os.path.join(a.work, f"preview_{f}.png"))
        return
    chunks = 8
    step = math.ceil(nframes / chunks)
    jobs = [(k * step, min(nframes, (k + 1) * step), os.path.join(a.work, f"part{k}.mp4"))
            for k in range(chunks) if k * step < nframes]
    with Pool(os.cpu_count(), initializer=_init, initargs=(sim, flags, colors)) as pool:
        parts = pool.map(_render_chunk, jobs)
    lst = os.path.join(a.work, "parts.txt")
    with open(lst, "w") as fh:
        for p in parts:
            fh.write(f"file '{os.path.abspath(p)}'\n")
    wav = os.path.join(a.work, "audio.wav")
    make_audio(sim, nframes, wav)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
                    "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                    "-movflags", "+faststart", a.out], check=True)
    print("done", a.out)


if __name__ == "__main__":
    main()
