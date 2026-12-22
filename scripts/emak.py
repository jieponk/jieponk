#!/usr/bin/env python3
"""Builds dist/contribution-emak{,-dark}.svg: emak on a matic scooter ploughing through
the contribution graph (and the old snake). Left signal on, turns right. Replaces Platane/snk.

Plain SMIL, no JavaScript, so it animates inside a GitHub README. Standard library only.
Usage in CI: GITHUB_TOKEN=... USERNAME=jieponk python3 scripts/emak.py
Local test:  python3 scripts/emak.py --data calendar.json
"""
import json
import math
import os
import random
import sys
import urllib.request
from pathlib import Path

W, H = 880, 196
PITCH, CELL = 16, 12
Y0 = 64
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
THEMES = {
    "dark": dict(levels=["#161b22", "#01311f", "#034525", "#0f6d31", "#00c647"], fill="#f0f6fc", ink="#0d1117"),
    "light": dict(levels=["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"], fill="#1f2328", ink="#ffffff"),
}
QUERY = """query($login:String!){user(login:$login){contributionsCollection{contributionCalendar{
  weeks{contributionDays{weekday contributionLevel}}}}}}"""
LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]


def load():
    if "--data" in sys.argv:
        return json.loads(Path(sys.argv[sys.argv.index("--data") + 1]).read_text(encoding="utf-8"))
    body = json.dumps({"query": QUERY, "variables": {"login": os.environ["USERNAME"]}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers={
        "Authorization": f"bearer {os.environ['GITHUB_TOKEN']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as res:
        reply = json.load(res)
    if not (reply.get("data") or {}).get("user"):
        raise SystemExit(f"GitHub API error: {reply.get('errors') or reply}")
    return reply["data"]["user"]


def to_grid(user):
    """7 rows (Sunday first) of levels 0-4 per week; -1 where the day does not exist."""
    weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
    grid = [[-1] * len(weeks) for _ in range(7)]
    for x, week in enumerate(weeks):
        for day in week["contributionDays"]:
            grid[day["weekday"]][x] = LEVELS.index(day["contributionLevel"])
    return grid


def n(v):
    return f"{v:.1f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


class Path2D:
    """Position over time: (t, x, y) points joined by straight lines."""

    def __init__(self, t, x, y):
        self.pts = [(t, x, y)]

    @property
    def end(self):
        return self.pts[-1]

    def to(self, x, y, speed=None, dur=None):
        t, px, py = self.end
        self.pts.append((t + (dur or math.hypot(x - px, y - py) / speed), x, y))
        return self

    def wait(self, dur):
        t, x, y = self.end
        self.pts.append((t + dur, x, y))
        return self

    def at(self, t):
        if t <= self.pts[0][0]:
            return self.pts[0][1:]
        for (a, x1, y1), (b, x2, y2) in zip(self.pts, self.pts[1:]):
            if t <= b:
                k = (t - a) / (b - a) if b > a else 1
                return x1 + (x2 - x1) * k, y1 + (y2 - y1) * k
        return self.end[1:]


class Scene:
    def __init__(self, grid, theme, title):
        self.theme, self.title, self.out, self.cells = THEMES[theme], title, [], []
        self.dur = None  # set once the route is known
        self.weeks = len(grid[0])
        self.x0 = (W - self.weeks * PITCH + PITCH - CELL) / 2
        self.grid = grid
        self.active = [(c, r) for c in range(self.weeks) for r in range(7) if grid[r][c] > 0]
        self.rng = random.Random(7)

    def center(self, cell):
        return self.x0 + cell[0] * PITCH + CELL / 2, Y0 + cell[1] * PITCH + CELL / 2

    def add(self, s):
        self.out.append(s)

    # --- animation primitives ---
    def _keys(self, pts):
        pts = [(min(max(t / self.dur, 0), 1), v) for t, v in pts]
        if pts[0][0] > 0:
            pts.insert(0, (0, pts[0][1]))
        if pts[-1][0] < 1:
            pts.append((1, pts[-1][1]))
        times = ";".join(f"{t:.4f}".rstrip("0").rstrip(".") or "0" for t, _ in pts)
        return times, pts

    def move(self, kind, pts):
        """animateTransform from [(t, value)]; a value is a number or a tuple."""
        times, pts = self._keys(pts)
        vals = ";".join(",".join(n(float(x)) for x in (v if isinstance(v, tuple) else (v,))) for _, v in pts)
        return (f'<animateTransform attributeName="transform" type="{kind}" dur="{n(self.dur)}s" '
                f'repeatCount="indefinite" keyTimes="{times}" values="{vals}"/>')

    def show(self, spans):
        """Visible only during [(start, end)] spans."""
        pts = [(0, 0)]
        for a, b in spans:
            pts = [p for p in pts if p[0] < a] + [(a, 1)]
            if b < self.dur:
                pts.append((b, 0))
        times = ";".join(f"{t / self.dur:.4f}" if t else "0" for t, _ in pts)
        vals = ";".join("inline" if v else "none" for _, v in pts)
        return (f'<animate attributeName="display" calcMode="discrete" dur="{n(self.dur)}s" '
                f'repeatCount="indefinite" keyTimes="{times}" values="{vals}"/>')

    def follow(self, path):
        return self.move("translate", [(t, (x, y)) for t, x, y in path.pts])

    def flip(self, pts):
        """Facing direction: [(t, 1 or -1)], switched instantly."""
        steps = []
        for i, (t, v) in enumerate(pts):
            if i:
                steps.append((t - .01, (pts[i - 1][1], 1)))
            steps.append((t, (v, 1)))
        return self.move("scale", steps)

    # --- contribution squares ---
    def board(self):
        d = "".join(
            f'<rect x="{n(self.x0 + c * PITCH)}" y="{Y0 + r * PITCH}" width="{CELL}" height="{CELL}" rx="2.5"/>'
            for r in range(7) for c in range(self.weeks) if self.grid[r][c] >= 0)
        self.base = f'<g fill="{self.theme["levels"][0]}">{d}</g>'

    def cell(self, cell, pos, spin=None, scale=None, spans=None):
        """One green square. pos/spin/scale: lists of (t, value)."""
        c, r = cell
        inner = (f'<rect x="-6" y="-6" width="12" height="12" rx="2.5" fill="{self.theme["levels"][self.grid[r][c]]}">'
                 f'{self.move("rotate", spin) if spin else ""}</rect>')
        if scale:
            inner = f'<g>{self.move("scale", scale)}{inner}</g>'
        vis = self.show(spans) if spans else ""
        # First to fly is drawn on top, so its neighbours never cover it.
        self.cells.append((pos[0][0], f'<g>{vis}{self.move("translate", pos)}{inner}</g>'))

    def toss(self, x, y, t, vx, vy, g=620):
        """Ballistic path until it leaves the bottom of the image."""
        pts, k = [(t, (x, y))], 0
        while pts[-1][1][1] < H + 20:
            k += .09
            pts.append((t + k, (x + vx * k, y + vy * k + g * k * k / 2)))
        return pts

    def bubble(self, text, a, b, x, y, fill=None, ink=None, blink=False):
        fill, ink = fill or self.theme["fill"], ink or self.theme["ink"]
        w = len(text) * 7.3 + 16
        want = x
        x = min(max(x, w / 2 + 6), W - w / 2 - 6)
        self.add(f'<g>{self.show([(a, b)])}<g transform="translate({n(x)},{n(y)})">'
                 + self._bubble(text, w, fill, ink, blink, want - x) + "</g></g>")

    def _bubble(self, text, w, fill, ink, blink=False, tail=0):
        b = ('<animate attributeName="opacity" calcMode="discrete" dur=".5s" values="1;.35" '
             'keyTimes="0;.6" repeatCount="indefinite"/>') if blink else ""
        return (f'<g>{b}<rect x="{n(-w / 2)}" y="-11" width="{n(w)}" height="20" rx="6" fill="{fill}"/>'
                f'<path d="M{n(tail - 4.0)} 8h8l-4 6z" fill="{fill}"/>'
                f'<text y="3.5" text-anchor="middle" font-family="{FONT}" font-size="12" '
                f'font-weight="700" fill="{ink}">{text}</text></g>')

    def bubble_follow(self, text, a, b, path, dy, **kw):
        w = len(text) * 7.3 + 16
        steps = 24
        mx = path.at((a + b) / 2)[0]
        tail = mx - min(max(mx, w / 2 + 6), W - w / 2 - 6)
        pts = []
        for i in range(steps + 1):
            t = a + (b - a) * i / steps
            x, y = path.at(t)
            pts.append((t, (min(max(x, w / 2 + 6), W - w / 2 - 6), max(y + dy, 14))))
        self.add(f'<g>{self.show([(a, b)])}<g>{self.move("translate", pts)}'
                 + self._bubble(text, w, kw.get("fill", self.theme["fill"]), kw.get("ink", self.theme["ink"]), kw.get("blink", False), tail)
                 + "</g></g>")

    def svg(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
                f'role="img"><title>{self.title}</title>'
                + self.base + "".join(c for _, c in sorted(self.cells, key=lambda c: -c[0]))
                + "".join(self.out) + "</svg>")


# Three lanes that sweep all seven rows: (wheel y, rows hit)
LANES = [(Y0 + 30, (0, 1)), (Y0 + 78, (2, 3, 4)), (Y0 + 112, (5, 6))]


def emak(grid, theme):
    s = Scene(grid, theme, "Emak naik matic, sein kiri belok kanan")
    s.board()
    act = s.active
    speed = 300
    left = min((s.center(c)[0] for c in act), default=W / 2)
    xl, xr = max(left - 46, 50), W - 52
    y1, y2, y3 = (l[0] for l in LANES)
    path = Path2D(1.0, -60, y1).to(xr, y1, speed=speed)
    turn1 = path.end[0]
    path.wait(.45).to(xr, y2, dur=.55)
    go2 = path.end[0]
    path.to(xl, y2, speed=speed)
    turn2 = path.end[0]
    path.wait(.45).to(xl, y3, dur=.55)
    go3 = path.end[0]
    path.to(xr, y3, speed=speed)
    end3 = path.end[0]
    path.wait(2.3)
    bye = path.end[0]
    path.to(W + 80, y3, speed=speed)
    gone = path.end[0]
    s.dur = gone + 2.0
    flips = [(0, 1), (go2 - .25, -1), (go3 - .25, 1)]
    for c in act:
        cx, cy = s.center(c)
        lane = next(i for i, l in enumerate(LANES) if c[1] in l[1])
        t, d = [(1 + (cx - 34 + 60) / speed, 1), (go2 + (xr - cx - 34) / speed, -1), (go3 + (cx - 34 - xl) / speed, 1)][lane]
        t = max(t, [1, turn1, turn2][lane])
        fall = s.toss(cx, cy, t, d * s.rng.uniform(90, 260), -s.rng.uniform(130, 270))
        off = fall[-1][0]
        back = gone + .3 + .9 * (c[0] - act[0][0]) / max(1, act[-1][0] - act[0][0])
        s.cell(c, fall + [(off + .01, (cx, cy))], [(t, 0), (off, d * s.rng.uniform(300, 900)), (off + .01, 0)],
               [(off, 1), (off + .01, 0), (back, 0), (back + .2, 1.3), (back + .32, 1)])
    # the old snake crawls by and gets hit
    sx, sy, v = s.x0 + 9 * PITCH + 6, Y0 + 22, 40
    hit = 1 + (sx + 60 - 34 - 12 + v * 1) / (speed - v)
    for i, size in enumerate((14, 12, 11, 9)):
        x0 = sx - i * PITCH
        x = x0 + v * hit
        fall = s.toss(x, sy, hit + .04 * (3 - i), 150 + 45 * (3 - i), -210 - 30 * i)
        eye = '<circle cx="3" cy="-2" r="1.700" fill="#fff"/>' if i == 0 else ""
        s.add(f'<g>{s.show([(0, fall[-1][0])])}{s.move("translate", [(0, (x0, sy))] + fall)}<g>{s.move("rotate", [(hit, 0), (fall[-1][0], 700)])}'
              f'<rect x="{-size / 2}" y="{-size / 2}" width="{size}" height="{size}" rx="3" fill="#a21caf"/>{eye}</g></g>')
    wheel = ('<circle r="8" fill="#1f2328" stroke="#6e7681" stroke-width="1.500"/><g stroke="#adbac7" stroke-width="1.500"><path d="M-4.500 0h9M0 -4.500v9"/>'
             '<animateTransform attributeName="transform" type="rotate" values="0;360" dur=".35s" repeatCount="indefinite"/></g>')
    lamp = ('<circle cx="{x}" cy="{y}" r="3" fill="#ffd33d"/><circle cx="{x}" cy="{y}" r="7" fill="#ffd33d" opacity=".35">'
            '<animate attributeName="opacity" calcMode="discrete" values=".5;0" dur=".5s" repeatCount="indefinite"/></circle>')
    body = ('<g fill="#8b949e"><circle cx="-34" cy="-8" r="3"><animate attributeName="cx" values="-30;-48" dur=".5s" repeatCount="indefinite"/>'
            '<animate attributeName="opacity" values=".7;0" dur=".5s" repeatCount="indefinite"/></circle></g>'
            f'<g transform="translate(-18,-8)">{wheel}</g><g transform="translate(22,-8)">{wheel}</g>'
            # scooter
            '<path d="M-31 -21q2 -5 10 -5h18l3 12h10l5 -19h5l6 21q-7 -4 -11 2l-2 4h-20q-3 -8 -11 -8t-11 5z" fill="#e5484d"/>'
            '<rect x="-27" y="-29" width="25" height="5" rx="2.500" fill="#2d333b"/>'
            '<path d="M18 -34l-6 -5" stroke="#adbac7" stroke-width="3" stroke-linecap="round"/><circle cx="21" cy="-31" r="3.500" fill="#fff3c4"/>'
            + lamp.format(x=17, y=-24)
            # groceries
            + '<path d="M3 -16l1.500 -8M6 -16v-10M9 -16l-1 -8" stroke="#3fb950" stroke-width="3" stroke-linecap="round"/>'
            '<path d="M-1 -17h13l-1.500 11h-10z" fill="#f0f6fc"/><path d="M-1 -13h12" stroke="#58a6ff" stroke-width="1.500"/>'
            # rider
            '<path d="M-22 -27q0 -20 9 -22h6q6 6 6 15l6 5l-1 14h-6l-2 -9h-10z" fill="#d946a6"/>'
            '<g fill="#ffe08a"><circle cx="-15" cy="-32" r="1.500"/><circle cx="-9" cy="-37" r="1.500"/><circle cx="-8" cy="-29" r="1.500"/><circle cx="-14" cy="-41" r="1.500"/><circle cx="0" cy="-26" r="1.500"/></g>'
            '<path d="M-1 -15h8v3h-8z" fill="#7a4a21"/>'
            '<path d="M-10 -43q8 8 21 4" stroke="#d946a6" stroke-width="5" fill="none" stroke-linecap="round"/><circle cx="12" cy="-39" r="2.500" fill="#f2b98d"/>'
            '<path d="M-20 -44q-1 -21 12 -21t11 13q0 9 -8 12q-9 3 -15 -4z" fill="#7c5cff"/>'
            '<ellipse cx="-2" cy="-53" rx="6.500" ry="7.500" fill="#f2b98d"/>'
            '<path d="M-19 -56q0 -14 12 -14t12 12q-10 -3 -24 2z" fill="#ffd33d"/>'
            '<path d="M-5 -55h11v3q-1 3 -4 3t-3.500 -3q-3 3 -3.500 -1z" fill="#0d1117"/>'
            '<path d="M-1 -47.500h4" stroke="#b3261e" stroke-width="1.800" stroke-linecap="round"/>')
    bob = '<animateTransform attributeName="transform" type="translate" values="0,0;0,-1.500;0,0" dur=".22s" repeatCount="indefinite"/>'
    s.add(f'<g>{s.follow(path)}<g>{s.flip(flips)}<g>{bob}{body}</g></g></g>')
    yellow = dict(fill="#ffd33d", ink="#0d1117", blink=True)
    red = dict(fill="#f85149", ink="#fff")
    s.bubble_follow("TIN TIN!", hit - .75, hit + .35, path, -84)
    s.bubble_follow("◀ sein kiri", hit + .9, turn1 + .3, path, -84, **yellow)
    s.bubble_follow("belok kanan ▶", turn1 + .3, go2 + .5, path, -84, **red)
    s.bubble_follow("sein kanan ▶", go2 + .7, turn2 + .3, path, -84, **yellow)
    s.bubble_follow("◀ belok kiri", turn2 + .3, go3 + .4, path, -84, **red)
    s.bubble("lho, kok saya yang salah?", end3 + .4, bye, xr, y3 - 84)
    return s.svg()


if __name__ == "__main__":
    grid = to_grid(load())
    out = Path("dist")
    out.mkdir(exist_ok=True)
    for theme, suffix in (("dark", "-dark"), ("light", "")):
        (out / f"contribution-emak{suffix}.svg").write_text(emak(grid, theme), encoding="utf-8")
    print("contribution-emak:", sum(v > 0 for row in grid for v in row), "active days")
