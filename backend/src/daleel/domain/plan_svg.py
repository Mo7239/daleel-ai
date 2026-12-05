"""A layout's 2D plan as SVG (batch T1), drawn once when the layout is uploaded and kept with it.

The site's dark look: rooms in warm near-black fills, walls in cream, windows as two glass lines, doors with
their swing, furniture symbols in faint lines. Every room is a `<g class="room" data-room="<id>">`: the tour page
makes it a button and lights the room the customer is in. Everything written into the SVG comes from the
validated layout — numbers, and room names escaped — so the page may place it in the document as is.

A point in metres (x, y) is at ((x - origin_x) * scale, (y - origin_y) * scale) in the SVG's user units: the page
uses that to draw "إنت هنا" at a room's camera.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from html import escape

from daleel.domain.tours import (
    EPS,
    FurnitureIn,
    LayoutFile,
    OpeningIn,
    Piece,
    RoomIn,
    inside,
    label_point,
    pieces,
    polygon_area,
)

S = 64                      # SVG units per metre
PAD = 0.9                   # metres of margin round the flat
CARD, CREAM, SOFT, FAINT, BRONZE, GLASS = "#14120f", "#ede6da", "#bdb5a8", "#8c8579", "#d4a26c", "#8fb3c4"
XY = Callable[[float, float], tuple[float, float]]           # metres → SVG units
FILL = {"bedroom": "#1b1815", "bath": "#171a1b", "kitchen": "#1c1914", "reception": "#1d1a16",
        "corridor": "#1b1815", "balcony": "#121512"}


@dataclass(frozen=True)
class PlanSvg:
    svg: str
    origin: tuple[float, float]          # metres at the SVG's (0, 0)
    scale: float                         # SVG units per metre
    width: float
    height: float


def draw(layout: LayoutFile) -> PlanSvg:
    xs = [p[0] for r in layout.rooms for p in r.poly]
    ys = [p[1] for r in layout.rooms for p in r.poly]
    ox, oy = min(xs) - PAD, min(ys) - PAD
    width, height = (max(xs) - ox + PAD) * S, (max(ys) - oy + PAD) * S

    def xy(x: float, y: float) -> tuple[float, float]:
        return (x - ox) * S, (y - oy) * S

    by_id = {r.id: r for r in layout.rooms}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" direction="rtl" '
           f'font-family="IBM Plex Sans Arabic, sans-serif" role="img" aria-label="{escape(layout.name_ar)}">',
           f'<rect width="100%" height="100%" fill="{CARD}"/>']
    for r in layout.rooms:
        pts = " ".join(f"{xy(x, y)[0]:.1f},{xy(x, y)[1]:.1f}" for x, y in r.poly)
        lx, ly = xy(*(r.label_at or label_point(r.poly)))
        name = escape(r.name_ar)
        area = polygon_area(r.poly)
        out.append(f'<g class="room" data-room="{r.id}" aria-label="{name}">'
                   f'<polygon class="bg" points="{pts}" fill="{FILL[r.kind]}"/>')
        out.append("".join(_furniture(f, xy) for f in layout.furniture if f.room == r.id))
        out.append(f'<text class="name" x="{lx:.1f}" y="{ly - 4:.1f}" text-anchor="middle" fill="{CREAM}" '
                   f'font-size="{15 if area >= 8 else 13}" font-weight="600" paint-order="stroke" stroke="{CARD}" '
                   f'stroke-width="4">{name}</text>'
                   f'<text x="{lx:.1f}" y="{ly + 15:.1f}" text-anchor="middle" fill="{FAINT}" font-size="12" '
                   f'paint-order="stroke" stroke="{CARD}" stroke-width="4" direction="ltr">{area:.1f} m²</text></g>')
    for p in sorted(pieces(layout), key=lambda q: q.opening is not None):     # solid walls first, then the gaps
        out.append(_wall(p, layout, by_id, xy))
    out.append("</svg>")
    return PlanSvg(svg="\n".join(s for s in out if s), origin=(round(ox, 4), round(oy, 4)), scale=S,
                   width=round(width, 1), height=round(height, 1))


def _wall(p: Piece, layout: LayoutFile, by_id: dict[str, RoomIn], xy: XY) -> str:
    (x1, y1), (x2, y2) = xy(*p.a), xy(*p.b)
    horizontal = abs(y1 - y2) < EPS
    if p.railing:
        if p.opening is not None:
            return ""
        return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{SOFT}" stroke-width="3" '
                f'stroke-dasharray="2 5" stroke-linecap="round"/>')
    t = (layout.wall.exterior if p.exterior else layout.wall.interior) * S
    o = p.opening
    out = []
    if o is not None and o.kind != "window":                             # a door, arch or slider: the floor shows
        under = FILL[by_id[o.into or p.rooms[0]].kind]
        gap = ((min(x1, x2), y1 - t / 2 - 1, abs(x2 - x1), t + 2) if horizontal
               else (x1 - t / 2 - 1, min(y1, y2), t + 2, abs(y2 - y1)))
        out.append(f'<rect x="{gap[0]:.1f}" y="{gap[1]:.1f}" width="{gap[2]:.1f}" height="{gap[3]:.1f}" '
                   f'fill="{under}"/>')
    if o is None or o.kind == "window":
        pad = t / 2 if o is None else 0
        rect = ((min(x1, x2) - pad, y1 - t / 2, abs(x2 - x1) + 2 * pad, t) if horizontal
                else (x1 - t / 2, min(y1, y2) - pad, t, abs(y2 - y1) + 2 * pad))
        out.append(f'<rect x="{rect[0]:.1f}" y="{rect[1]:.1f}" width="{rect[2]:.1f}" height="{rect[3]:.1f}" '
                   f'fill="{CREAM if o is None else CARD}"/>')
    if o is not None and o.kind in ("window", "slider"):                 # glass lines in the gap
        for f in (-0.18, 0.18):
            if horizontal:
                out.append(f'<line x1="{x1:.1f}" y1="{y1 + f * t:.1f}" x2="{x2:.1f}" y2="{y2 + f * t:.1f}" '
                           f'stroke="{GLASS}" stroke-width="{2 if o.kind == "slider" else 1.6}"/>')
            else:
                out.append(f'<line x1="{x1 + f * t:.1f}" y1="{y1:.1f}" x2="{x2 + f * t:.1f}" y2="{y2:.1f}" '
                           f'stroke="{GLASS}" stroke-width="{2 if o.kind == "slider" else 1.6}"/>')
    if o is not None and o.kind in ("door", "entrance") and o.into is not None:
        out.append(_door(p, o, by_id, xy))
    return "".join(out)


def _door(p: Piece, o: OpeningIn, by_id: dict[str, RoomIn], xy: XY) -> str:
    """The leaf and its swing, into the room it opens to."""
    (ax, ay), (bx, by) = p.a, p.b
    horizontal = abs(ay - by) < EPS
    assert o.into is not None                                       # _wall draws a leaf only into a room
    into = by_id[o.into].poly
    w = o.width
    if horizontal:
        d = 1 if inside(((ax + bx) / 2, ay + 0.3), into) else -1
        leaf_end = (ax, ay + d * w)
    else:
        d = 1 if inside((ax + 0.3, (ay + by) / 2), into) else -1
        leaf_end = (ax + d * w, ay)
    hx, hy = xy(ax, ay)
    lx, ly = xy(*leaf_end)
    ex, ey = xy(bx, by)
    r = w * S
    sweep = 1 if (horizontal and d == 1) or (not horizontal and d == -1) else 0
    colour = BRONZE if o.kind == "entrance" else SOFT
    return (f'<line x1="{hx:.1f}" y1="{hy:.1f}" x2="{lx:.1f}" y2="{ly:.1f}" stroke="{colour}" stroke-width="2.4"/>'
            f'<path d="M{lx:.1f},{ly:.1f} A{r:.1f},{r:.1f} 0 0 {sweep} {ex:.1f},{ey:.1f}" fill="none" '
            f'stroke="{colour}" stroke-width="1" stroke-dasharray="4 4"/>')


def _furniture(f: FurnitureIn, xy: XY) -> str:
    cx, cy = f.at
    w, h = f.size
    if f.rot in (90, 270):
        w, h = h, w
    x, y = xy(cx - w / 2, cy - h / 2)
    fw, fh = w * S, h * S
    st = f'fill="none" stroke="{FAINT}" stroke-width="1.2" stroke-linejoin="round"'
    k = f.kind
    box = f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="4" {st}/>'
    if k in ("bed_double", "bed_single"):
        n = 2 if k == "bed_double" else 1
        pw = fw - 10
        flip = f.rot == 180                                     # the headboard at the bottom
        py = y + fh - 5 - fh * 0.16 if flip else y + 5
        ly = y + fh * (0.7 if flip else 0.3)
        parts = [box] + [f'<rect x="{x + 5 + i * pw / n + 2:.1f}" y="{py:.1f}" width="{pw / n - 4:.1f}" '
                         f'height="{fh * 0.16:.1f}" rx="5" {st}/>' for i in range(n)]
        parts.append(f'<line x1="{x:.1f}" y1="{ly:.1f}" x2="{x + fw:.1f}" y2="{ly:.1f}" {st}/>')
        return "".join(parts)
    if k == "sofa_l":
        t = 0.85 * S
        return (f'<path d="M{x:.1f},{y + fh:.1f} V{y:.1f} H{x + t:.1f} V{y + fh - t:.1f} H{x + fw:.1f} '
                f'V{y + fh:.1f} Z" {st}/><path d="M{x + t * 0.35:.1f},{y + fh - 4:.1f} V{y + 4:.1f} '
                f'M{x + t:.1f},{y + fh - t * 0.35:.1f} '
                f'H{x + fw - 4:.1f}" {st}/>')
    if k == "dining_6":
        parts = [f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="6" {st}/>']
        for i in range(3):
            px = x + fw * (i + 0.5) / 3 - 13
            parts += [f'<rect x="{px:.1f}" y="{py:.1f}" width="26" height="18" rx="5" {st}/>'
                      for py in (y - 24, y + fh + 6)]
        return "".join(parts)
    if k == "coffee_table":
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="{fh / 2:.1f}" {st}/>'
    if k == "armchair":
        return box + (f'<path d="M{x + 6:.1f},{y + fh - 4:.1f} V{y + 10:.1f} H{x + fw - 6:.1f} '
                      f'V{y + fh - 4:.1f}" {st}/>')
    if k == "toilet":                                           # the cistern against the wall
        ty, cy = (y + fh * 0.7, y + fh * 0.38) if f.rot == 180 else (y, y + fh * 0.62)
        return (f'<rect x="{x:.1f}" y="{ty:.1f}" width="{fw:.1f}" height="{fh * 0.3:.1f}" rx="3" {st}/>'
                f'<ellipse cx="{x + fw / 2:.1f}" cy="{cy:.1f}" rx="{fw / 2:.1f}" ry="{fh * 0.36:.1f}" {st}/>')
    if k == "basin":
        return box + (f'<ellipse cx="{x + fw / 2:.1f}" cy="{y + fh / 2:.1f}" rx="{fw * 0.32:.1f}" '
                      f'ry="{fh * 0.3:.1f}" {st}/>')
    if k == "shower":
        return (box + f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + fw:.1f}" y2="{y + fh:.1f}" {st}/>'
                f'<line x1="{x + fw:.1f}" y1="{y:.1f}" x2="{x:.1f}" y2="{y + fh:.1f}" {st}/>')
    if k == "kitchen_counter" and fw > fh:
        return (box + f'<circle cx="{x + fw * 0.3:.1f}" cy="{y + fh / 2:.1f}" r="7" {st}/>'
                f'<circle cx="{x + fw * 0.3 + 18:.1f}" cy="{y + fh / 2:.1f}" r="7" {st}/>'
                f'<rect x="{x + fw * 0.62:.1f}" y="{y + 6:.1f}" width="{fw * 0.18:.1f}" height="{fh - 12:.1f}" '
                f'rx="4" {st}/>')
    if k == "tv_unit":
        return box + (f'<line x1="{x + fw * 0.2:.1f}" y1="{y + 5:.1f}" x2="{x + fw * 0.8:.1f}" y2="{y + 5:.1f}" '
                      f'stroke="{SOFT}" stroke-width="2.5"/>')
    if k == "wardrobe":
        if fw > fh:
            return box + "".join(f'<line x1="{x + fw * i / 4:.1f}" y1="{y:.1f}" x2="{x + fw * i / 4:.1f}" '
                                 f'y2="{y + fh:.1f}" {st}/>' for i in range(1, 4))
        return box + "".join(f'<line x1="{x:.1f}" y1="{y + fh * i / 4:.1f}" x2="{x + fw:.1f}" '
                             f'y2="{y + fh * i / 4:.1f}" {st}/>' for i in range(1, 4))
    return box
