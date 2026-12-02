"""Generate the prosthesis overlay textures for the Mini Health Panel x TOC+ patch.

Mini Health Panel draws every limb as a full-panel 119x271 texture at (0,0). This script reads those limb
textures only to find where each limb sits (its rows and centre line). It then draws new prosthesis pieces
on the same canvas, so they line up exactly with the panel.

usage: python make_prosthesis_textures.py <MiniHealthPanel/42/media/ui> <out: .../media/ui/MHPTOC>

Output per sex (male/ female/):
  seg_plated_<i>.png  plated mechanical segment (neutral grey, tinted in Lua by material)
  seg_rod_<i>.png     thin peg / pylon segment   (neutral grey, tinted)
  socket_<i>.png      leather socket cuff on the stump piece (baked colour)
  hand: end_hand_<i> end_knob_<i> (tinted)  end_hook_<i> end_blade_<i> end_saw_<i> (baked steel)
  foot: foot_mech_<i> foot_peg_<i> (tinted)
"""
import math
import os
import sys

import numpy as np

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_body_variants as bv     # noqa: E402  (same body model, same crotch line)

SRC, OUT = sys.argv[1], sys.argv[2]
SS = 4
W, H = 119, 271

HANDS, FOREARMS, UPPERARMS = (0, 1), (2, 3), (4, 5)
THIGHS, CALVES, FEET = (11, 12), (13, 14), (15, 16)
SEGMENTS = FOREARMS + UPPERARMS + THIGHS + CALVES


def limb_rows(path, min_y=0):
    a = Image.open(path).convert("RGBA").split()[3]
    px = a.load()
    rows = {}
    for y in range(min_y, H):
        xs = [x for x in range(W) if px[x, y] > 100]
        if xs:
            rows[y] = (min(xs), max(xs) + 1)
    ys = sorted(rows)
    top, bot = ys[0], ys[-1] + 1
    # smoothed centre / half-width per row (fills gaps between fingers etc.)
    cen, half = {}, {}
    for y in range(top, bot):
        near = [rows[k] for k in range(y - 2, y + 3) if k in rows]
        cen[y] = sum((l + r) / 2 for l, r in near) / len(near)
        half[y] = sum((r - l) / 2 for l, r in near) / len(near)
    # the thigh shape also covers the hip: keep pieces close to the limb's typical width
    med = sorted(half.values())[len(half) // 2]
    for y in half:
        half[y] = min(half[y], med * 1.15)
    return top, bot, cen, half


def interp(table, y, top, bot):
    y = min(max(y, top), bot - 1)
    y0 = int(math.floor(y))
    y1 = min(y0 + 1, bot - 1)
    t = y - y0
    return table[y0] * (1 - t) + table[y1] * t


def canvas():
    return Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))


def shade(t):
    """cylinder shading, light from upper left; t in [-1, 1] across the width"""
    t = max(-1.0, min(1.0, t))
    return 0.50 + 0.45 * math.sqrt(max(0.0, 1 - t * t)) - 0.12 * t


def fill_body(img, top, bot, cx_fn, hw_fn, round_r=1.6, base=235, tint=None):
    """Fill a rounded tube following cx_fn / hw_fn (native px)."""
    px = img.load()
    for yy in range(int(top * SS), int(bot * SS)):
        y = yy / SS
        c, h = cx_fn(y), hw_fn(y)
        d = min(y - top, bot - y)
        f = 1.0
        if d < round_r:
            f = math.sqrt(max(0.0, 1 - (1 - d / round_r) ** 2))
        x0, x1 = int((c - h * f) * SS), int(math.ceil((c + h * f) * SS))
        for xx in range(max(0, x0), min(W * SS, x1)):
            v = shade((xx / SS - c) / max(h, 0.5)) * base
            if tint:
                px[xx, yy] = (int(v * tint[0]), int(v * tint[1]), int(v * tint[2]), 255)
            else:
                v = int(v)
                px[xx, yy] = (v, v, v, 255)


def seams(img, top, bot, cx_fn, hw_fn, step=7, start=5, rivets=True):
    d = ImageDraw.Draw(img)
    y = top + start
    while y < bot - 3:
        c, h = cx_fn(y), hw_fn(y)
        d.line([((c - h * 0.95) * SS, y * SS), ((c + h * 0.95) * SS, y * SS)], fill=(70, 70, 70, 255), width=SS)
        if rivets and h > 3:
            for sx in (-0.55, 0.55):
                rx, ry, r = (c + sx * h) * SS, (y + 2) * SS, 0.65 * SS
                d.ellipse([rx - r, ry - r, rx + r, ry + r], fill=(250, 250, 250, 255), outline=(90, 90, 90, 255))
        y += step


def joint(img, cx, cy, r):
    d = ImageDraw.Draw(img)
    R = r * SS
    d.ellipse([cx * SS - R, cy * SS - R, cx * SS + R, cy * SS + R], fill=(150, 150, 150, 255), outline=(60, 60, 60, 255), width=SS)
    R2 = R * 0.4
    d.ellipse([cx * SS - R2, cy * SS - R2, cx * SS + R2, cy * SS + R2], fill=(225, 225, 225, 255))


def finish(img, path):
    """downscale, add a dark 1px outline, save"""
    small = img.resize((W, H), Image.LANCZOS)
    a = small.split()[3]
    grown = a.filter(ImageFilter.MaxFilter(3))
    outline = Image.new("RGBA", (W, H), (22, 22, 22, 0))
    outline.putalpha(grown.point(lambda v: min(255, int(v * 0.9))))
    out = Image.alpha_composite(outline, small)
    out.save(path, optimize=True)


def outward(cen, top):
    return 1 if cen[top] > W / 2 else -1


LEG_GAP = 3.5       # px kept clear between a leg prosthesis and the other leg
MIN_HALF = 1.6      # never squeeze a piece thinner than this
LIMITS = {}         # limb index -> (side, {row: x the piece must stay clear of}), filled per sex in main()


def constrained(i, cx, hw):
    """pull a leg piece's inner edge away from the other leg (the outer edge stays where it was)"""
    if i not in LIMITS:
        return cx, hw
    o, lim = LIMITS[i]

    def bounds(y):
        c, h = cx(y), hw(y)
        l, r = c - h, c + h
        x = lim.get(int(y))
        if x is not None:
            if o > 0 and l < x:
                l = x
                r = max(r, l + 2 * MIN_HALF)
            elif o < 0 and r > x:
                r = x
                l = min(l, r - 2 * MIN_HALF)
        return l, r
    return (lambda y: sum(bounds(y)) / 2), (lambda y: (bounds(y)[1] - bounds(y)[0]) / 2)


def make_segment(info, style, shrink=0.78, i=None):
    top, bot, cen, half = info
    img = canvas()
    cx = lambda y: interp(cen, y, top, bot)
    if style == "plated":
        hw = lambda y: interp(half, y, top, bot) * shrink
        cx, hw = constrained(i, cx, hw)
        fill_body(img, top, bot, cx, hw)
        seams(img, top, bot, cx, hw)
        joint(img, cx(bot - 1.5), bot - 1.5, max(2.4, hw(bot - 1) * 0.8))
    else:  # rod / peg
        hw = lambda y: 1.7
        cx, hw = constrained(i, cx, hw)
        fill_body(img, top + 1, bot, cx, hw, round_r=1.2)
        joint(img, cx(bot - 1.5), bot - 1.5, 2.4)
    return img


def make_socket(info, i=None):
    top, bot, cen, half = info
    img = canvas()
    cx = lambda y: interp(cen, y, top, bot)
    hw = lambda y: interp(half, y, top, bot) * 1.02
    cx, hw = constrained(i, cx, hw)
    fill_body(img, top, top + 6, cx, hw, round_r=1.0, base=240, tint=(0.55, 0.36, 0.22))
    d = ImageDraw.Draw(img)
    y = top + 3
    d.line([((cx(y) - hw(y)) * SS, y * SS), ((cx(y) + hw(y)) * SS, y * SS)], fill=(70, 42, 22, 255), width=SS)
    o = outward(cen, top)
    bx = cx(y) + o * hw(y) * 0.55
    d.rectangle([(bx - 1.2) * SS, (y - 1.4) * SS, (bx + 1.2) * SS, (y + 1.4) * SS], fill=(214, 196, 120, 255), outline=(90, 80, 40, 255))
    return img


def make_hand_end(info, kind):
    top, bot, cen, half = info
    L = bot - top
    o = outward(cen, top)
    img = canvas()
    d = ImageDraw.Draw(img)
    cx = lambda y: interp(cen, y, top, bot)
    palm_hw = lambda y: interp(half, top + 2, top, bot) * 0.8
    STEEL = (0.80, 0.83, 0.86)

    if kind == "hand":
        pb = top + L * 0.5
        fill_body(img, top, pb, cx, palm_hw, round_r=2.0)
        seams(img, top, pb, cx, palm_hw, step=6, start=4, rivets=False)
        c, h = cx(pb), palm_hw(pb)
        for k in (-0.55, 0.0, 0.55):
            fx = c + k * h
            fill_body(img, pb - 1, bot - 0.5, lambda y, fx=fx: fx, lambda y: 1.05, round_r=1.0)
            joint(img, fx, pb + (bot - pb) * 0.45, 1.25)
        # thumb on the inner side
        tx0, ty0 = c - o * h * 0.9, top + L * 0.3
        d.line([(tx0 * SS, ty0 * SS), ((tx0 - o * 2.5) * SS, (ty0 + 6) * SS)], fill=(170, 170, 170, 255), width=int(2.1 * SS))
        return img

    cap_b = top + L * (0.38 if kind == "knob" else 0.25)
    fill_body(img, top, cap_b, cx, palm_hw, round_r=3.0 if kind == "knob" else 1.5)
    if kind == "knob":
        return img

    c = cx(cap_b)
    if kind == "hook":
        bend = top + L * 0.62
        fill_body(img, cap_b - 0.5, bend, lambda y: c, lambda y: 0.95, round_r=0.5, tint=STEEL)
        r = 3.6
        ccx = c + o * r
        box = [(ccx - r) * SS, (bend - r) * SS, (ccx + r) * SS, (bend + r) * SS]
        start, end = (-35, 180) if o > 0 else (0, 215)
        d.arc(box, start, end, fill=(200, 205, 212, 255), width=int(1.9 * SS))
        return img

    if kind == "blade":
        tip_y = bot + 5
        w = 1.6
        pts = [(c - w, cap_b), (c + w, cap_b), (c + o * 0.8 + w * 0.3, tip_y), (c + o * 0.8, tip_y + 0.5)]
        d.polygon([(x * SS, y * SS) for x, y in pts], fill=(215, 220, 228, 255))
        d.line([((c - o * w * 0.6) * SS, cap_b * SS), ((c + o * 0.3) * SS, (tip_y - 2) * SS)], fill=(140, 145, 155, 255), width=SS)
        return img

    if kind == "saw":
        # orange motor housing over the cap, then the bar with teeth
        hb = cap_b + 3
        d.rounded_rectangle([(c - 3.2) * SS, (cap_b - 2) * SS, (c + 3.2) * SS, hb * SS], radius=SS, fill=(222, 120, 30, 255))
        bar_b = bot + 7
        d.rounded_rectangle([(c - 2.1) * SS, hb * SS, (c + 2.1) * SS, bar_b * SS], radius=2 * SS, fill=(105, 108, 114, 255))
        y = hb + 1
        while y < bar_b - 1:
            for side in (-1, 1):
                ex = c + side * 2.1
                d.polygon([(ex * SS, y * SS), ((ex + side * 1.1) * SS, (y + 0.6) * SS), (ex * SS, (y + 1.2) * SS)], fill=(225, 225, 225, 255))
            y += 1.8
        return img
    raise ValueError(kind)


def make_foot(info, kind, i=None):
    top, bot, cen, half = info
    L = bot - top
    img = canvas()
    cx = lambda y: interp(cen, y, top, bot)
    if kind == "mech":
        hw = lambda y: interp(half, y, top, bot) * 0.82
        cx, hw = constrained(i, cx, hw)
        fill_body(img, top, bot - 0.5, cx, hw, round_r=2.0)
        seams(img, top, bot, cx, hw, step=8, start=6, rivets=False)
    else:  # peg: the rod runs down to a rubber tip on the ground
        cx, _ = constrained(i, cx, lambda y: 1.7)
        c = cx(top)
        tip = bot - 1.8
        fill_body(img, top - 0.5, tip, lambda y: c, lambda y: 1.7, round_r=1.0)
        d = ImageDraw.Draw(img)
        d.ellipse([(c - 2.6) * SS, (tip - 1.2) * SS, (c + 2.6) * SS, (tip + 1.8) * SS], fill=(45, 45, 45, 255))
    return img


def main():
    global W, H
    for sex in ("male", "female"):
        # male textures are 119x271, female 120x270: match whatever the panel ships
        W, H = Image.open(os.path.join(SRC, sex, "mhp-limb_0.png")).size
        out_dir = os.path.join(OUT, sex)
        os.makedirs(out_dir, exist_ok=True)
        # the amputated body is cut straight across at the crotch (make_body_variants.py), so a prosthetic
        # thigh starts there too instead of reaching up into the pelvis
        ol0, _, body, label, holes = bv.load(sex)[2:7]
        crotch = bv.find_crotch(ol0, body, label)
        info = {i: limb_rows(os.path.join(SRC, sex, f"mhp-limb_{i}.png"), crotch if i in THIGHS else 0)
                for i in HANDS + SEGMENTS + FEET}

        # leg pieces keep clear of the other leg: per row, the edge of the body that is actually drawn once
        # this whole leg is gone (the same amputated body make_body_variants.py renders)
        LIMITS.clear()
        legs = {1: (11, 13, 15), -1: (12, 14, 16)}       # by side of the panel (+1 = right half)
        body_big = bv.up(body)
        for side, mine in ((1, legs[1]), (-1, legs[-1])):
            rest = bv.remove(body_big, label, list(mine), crotch, holes)[0]
            # only the other leg counts (near the crotch the drawn body also includes this leg's own stump)
            rest = (bv.down(rest, W, H) > 0.5) & np.isin(label, legs[-side])
            lim = {}
            for y in range(crotch, H):
                xs = np.nonzero(rest[y])[0]
                if xs.size:
                    lim[y] = (xs.max() + 1 + LEG_GAP) if side > 0 else (xs.min() - LEG_GAP)
            # smooth so the piece's inner edge is a clean line
            sm = {y: sum(lim[k] for k in range(y - 3, y + 4) if k in lim) / sum(1 for k in range(y - 3, y + 4) if k in lim)
                  for y in lim}
            for i in mine:
                if outward(info[i][2], info[i][0]) == side:
                    LIMITS[i] = (side, sm)

        # prosthetic feet stand on the ground: the bottom of the body under that foot
        for i in FEET:
            top, bot, cen, half = info[i]
            x0 = int(min(cen[y] - half[y] for y in cen)); x1 = int(max(cen[y] + half[y] for y in cen)) + 1
            ground = int(np.nonzero(body[:, max(0, x0):x1].max(axis=1) > 0)[0].max())
            new_bot = max(bot, ground - 1)
            for y in range(bot, new_bot):
                cen[y], half[y] = cen[bot - 1], half[bot - 1]
            info[i] = (top, new_bot, cen, half)
        n = 0
        for i in SEGMENTS:
            finish(make_segment(info[i], "plated", 0.6 if i in THIGHS else 0.78, i), os.path.join(out_dir, f"seg_plated_{i}.png"))
            finish(make_segment(info[i], "rod", i=i), os.path.join(out_dir, f"seg_rod_{i}.png"))
            n += 2
        for i in HANDS + SEGMENTS + FEET:
            finish(make_socket(info[i], i), os.path.join(out_dir, f"socket_{i}.png"))
            n += 1
        for i in HANDS:
            for kind in ("hand", "knob", "hook", "blade", "saw"):
                finish(make_hand_end(info[i], kind), os.path.join(out_dir, f"end_{kind}_{i}.png"))
                n += 1
        for i in FEET:
            for kind in ("mech", "peg"):
                finish(make_foot(info[i], kind, i), os.path.join(out_dir, f"foot_{kind}_{i}.png"))
                n += 1
        print(sex, n, "textures ->", out_dir)


if __name__ == "__main__":
    main()
