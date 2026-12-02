"""Pre-render Mini Health Panel's body for every amputation combination.

Cutting up the panel's outline art and patching lines onto it always leaves seams. Instead, this script takes
the body shape enclosed by the panel's outline, removes the amputated limbs, rounds the stump, and draws a
fresh outline and background halo around what is left. That gives one clean, continuous, anti-aliased contour
per combination.

Each of the 4 limb chains (right arm, left arm, right leg, left leg) is in one of 4 states:
  0 intact, 1 hand/foot gone, 2 forearm/calf gone, 3 upper arm/thigh gone
which gives 4^4 = 256 combinations (255 drawn here; 0000 uses the panel's own art).

Output (per sex):
  body_<abcd>_bg.png   background halo   (drawn black at 50 %, like the panel's mhp-background)
  body_<abcd>_ol.png   outline           (drawn white, tinted by health, like mhp-Outline)
  cap_<c>_<s>.png      the stump end of the outline for chain c in state s (tinted red / orange in Lua)
Digits a..d follow CHAINS below.

usage: python make_body_variants.py <MiniHealthPanel/42/media/ui> <out: .../media/ui/MHPTOC> [--check]
"""
import itertools
import math
import os
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

SRC, OUT = sys.argv[1], sys.argv[2]
CHECK = "--check" in sys.argv

SS = 4                       # supersampling
# far end -> body. Order = digits of the file name. BodyPartType indices: 1/3/5 right arm, 0/2/4 left arm...
CHAINS = [(1, 3, 5), (0, 2, 4), (16, 14, 12), (15, 13, 11)]
# the part a limb hangs from (its stump sits on it)
PARENT = {0: (2,), 1: (3,), 2: (4,), 3: (5,), 4: (6,), 5: (6,),
          15: (13,), 16: (14,), 13: (11,), 14: (12,), 11: (10, 7), 12: (10, 7)}

# tuned with --check so the intact body matches the panel's own art
RING_CENTER = 1.15           # px inside the body edge
RING_HALF = 1.15             # half width of the outline
BG_MARGIN = 2.0              # background halo outside the body edge
DIST_SIGMA = 1.6             # blur used to estimate distance to the edge
CUT_SMOOTH = 2.2             # straightens the cut line
THIGH_STUMP = 0.33           # how much of the thigh (below the groin) a thigh amputation leaves
TOP_CUT_SMOOTH = 3.5         # stronger for shoulder / hip cuts
CORNER_SMOOTH = 0.9          # rounds the stump corners
HOLE_MAX = 120               # enclosed gaps up to this many px are empty space
INNER_DEPTH = 2.0            # outline pixels deeper than this inside the body are inner lines


# ---------- helpers ----------

def norm_ppf(p):
    """inverse standard normal CDF (Acklam), vectorised"""
    p = np.clip(p, 1e-6, 1 - 1e-6)
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    x = np.empty_like(p)
    lo, hi = p < plow, p > phigh
    mid = ~(lo | hi)
    q = np.sqrt(-2 * np.log(p[lo]))
    x[lo] = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p[mid] - 0.5
    r = q * q
    x[mid] = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
             (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    q = np.sqrt(-2 * np.log(1 - p[hi]))
    x[hi] = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    return x


def blur(mask_big, sigma_px):
    """gaussian blur of a 0/1 float array at SS resolution, sigma in native px"""
    im = Image.fromarray((mask_big * 255).astype(np.uint8))
    return np.asarray(im.filter(ImageFilter.GaussianBlur(sigma_px * SS)), dtype=np.float32) / 255


def smooth_bin(mask_big, sigma_px):
    return (blur(mask_big, sigma_px) >= 0.5).astype(np.float32)


def signed_dist(mask_big):
    """approx. signed distance to the edge in native px (positive inside), good to ~±3.5 px"""
    return DIST_SIGMA * norm_ppf(blur(mask_big, DIST_SIGMA))


def up(mask_native):
    im = Image.fromarray((mask_native * 255).astype(np.uint8))
    return (np.asarray(im.resize((im.width * SS, im.height * SS), Image.NEAREST)) > 127).astype(np.float32)


def down(alpha_big, W, H):
    im = Image.fromarray(np.clip(alpha_big * 255, 0, 255).astype(np.uint8))
    return np.asarray(im.resize((W, H), Image.BOX), dtype=np.float32) / 255


def down_f(values_big, W, H):
    """box-downsample a float array without clamping"""
    im = Image.fromarray(values_big.astype(np.float32), "F")
    return np.asarray(im.resize((W, H), Image.BOX), dtype=np.float32)


def true_dist(body):
    """exact-ish distance (px) from each body pixel to the nearest pixel outside the body (8-neighbour Dijkstra)"""
    import heapq
    H, W = body.shape
    dist = np.full((H, W), np.inf)
    heap = []
    for y, x in zip(*np.nonzero(body == 0)):
        dist[y, x] = 0.0
        heap.append((0.0, int(y), int(x)))
    heapq.heapify(heap)
    steps = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
             (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]
    while heap:
        dd, y, x = heapq.heappop(heap)
        if dd > dist[y, x]:
            continue
        for dy, dx, c in steps:
            ny, nx = y + dy, x + dx
            if 0 <= ny < H and 0 <= nx < W and dd + c < dist[ny, nx]:
                dist[ny, nx] = dd + c
                heapq.heappush(heap, (dd + c, ny, nx))
    return dist


def drop_small(alpha, min_px):
    """remove line fragments smaller than min_px pixels (8-connected)"""
    on = alpha > 0.05
    H, W = on.shape
    seen = np.zeros_like(on)
    out = alpha.copy()
    for y0, x0 in zip(*np.nonzero(on)):
        if seen[y0, x0]:
            continue
        comp, q = [(y0, x0)], deque([(y0, x0)])
        seen[y0, x0] = True
        while q:
            y, x = q.popleft()
            for ny in (y - 1, y, y + 1):
                for nx in (x - 1, x, x + 1):
                    if 0 <= ny < H and 0 <= nx < W and on[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        comp.append((ny, nx))
                        q.append((ny, nx))
        if len(comp) < min_px:
            for y, x in comp:
                out[y, x] = 0
    return out


def edge_band(d, lo, hi):
    """anti-aliased band where lo <= d <= hi (d in native px, sampled at SS)"""
    a = np.minimum(d - lo, hi - d) * SS + 0.5
    return np.clip(a, 0, 1)


def save(alpha, rgb, path):
    H, W = alpha.shape
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = rgb
    arr[..., 3] = np.clip(alpha * 255 + 0.5, 0, 255).astype(np.uint8)
    Image.fromarray(arr, "RGBA").save(path, optimize=True)


# ---------- body model ----------

def load(sex):
    d = os.path.join(SRC, sex)
    ol = np.asarray(Image.open(os.path.join(d, "mhp-Outline.png")).convert("RGBA"))[..., 3].astype(np.float32) / 255
    bg = np.asarray(Image.open(os.path.join(d, "mhp-background.png")).convert("RGBA"))[..., 3].astype(np.float32) / 255
    H, W = ol.shape

    # body = everything the outline encloses (flood the outside, the rest is body)
    wall = ol >= 0.25
    outside = np.zeros((H, W), bool)
    q = deque([(x, y) for x in range(W) for y in (0, H - 1)] + [(x, y) for y in range(H) for x in (0, W - 1)])
    for x, y in q:
        outside[y, x] = not wall[y, x]
    q = deque((x, y) for x, y in q if outside[y, x])
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < W and 0 <= ny < H and not outside[ny, nx] and not wall[ny, nx]:
                outside[ny, nx] = True
                q.append((nx, ny))
    # small gaps the outline closes off (e.g. between wrist and hip): drawn like the panel while both sides
    # are there, opened up (empty space) once a limb next to them is removed
    holes = []
    seen = outside | wall
    for y0 in range(H):
        for x0 in range(W):
            if seen[y0, x0]:
                continue
            comp, q2 = [(x0, y0)], deque([(x0, y0)])
            seen[y0, x0] = True
            while q2:
                x, y = q2.popleft()
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx < W and 0 <= ny < H and not seen[ny, nx]:
                        seen[ny, nx] = True
                        comp.append((nx, ny))
                        q2.append((nx, ny))
            if len(comp) <= HOLE_MAX:
                hole = np.zeros((H, W), bool)
                for x, y in comp:
                    hole[y, x] = True
                holes.append(hole)
    body = (~outside).astype(np.uint8) * 255
    # close slivers narrower than ~4 px (e.g. between wrist and hip): as body they are drawn by the panel's
    # own lines; as empty space a full outline would be squeezed into them
    # (only where the forearms hang beside the hips: elsewhere narrow notches are real shape, e.g. where
    # the neck meets the shoulders, and the feet nearly touch but must stay apart)
    closed = np.asarray(Image.fromarray(body).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5)))
    rows = lambda name: np.nonzero(np.asarray(Image.open(os.path.join(d, name)).convert("RGBA"))[..., 3].max(axis=1) > 100)[0]
    start = int(min(rows("mhp-limb_2.png").min(), rows("mhp-limb_3.png").min()))
    stop = int(rows("mhp-limb_10.png").max()) + 3
    body = body.copy()
    body[start:stop] = closed[start:stop]
    # round off the sharp V where the neck meets the shoulders (it pokes out as a point otherwise)
    neck = rows("mhp-limb_9.png")
    n0, n1 = int(neck.min()) - 7, int(neck.max()) + 5
    # (done smoothly at render resolution in round_neck())
    body = (body > 127).astype(np.float32)

    # which body part each body pixel belongs to: seeds from the panel's limb textures, grown inside the body
    label = np.full((H, W), -1, np.int16)
    q = deque()
    for i in range(17):
        a = np.asarray(Image.open(os.path.join(d, f"mhp-limb_{i}.png")).convert("RGBA"))[..., 3]
        ys, xs = np.nonzero((a > 100) & (label == -1) & (body > 0))
        label[ys, xs] = i
        q.extend(zip(xs.tolist(), ys.tolist()))
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < W and 0 <= ny < H and label[ny, nx] == -1 and body[ny, nx] > 0:
                label[ny, nx] = label[y, x]
                q.append((nx, ny))
    return W, H, ol, bg, body, label, holes, (n0, n1)


_OFFSETS = {}


def dist_to(mask, r):
    """distance (SS px) from every pixel to the nearest True pixel of mask, exact up to r (else r + 1).
    Brute force over a disc of offsets: exact in sharp corners, where a blur estimate draws ghost lines."""
    if r not in _OFFSETS:
        R = int(math.ceil(r))
        _OFFSETS[r] = sorted(((dy, dx, math.hypot(dy, dx)) for dy in range(-R, R + 1) for dx in range(-R, R + 1)
                              if math.hypot(dy, dx) <= r), key=lambda o: o[2])
    H, W = mask.shape
    d = np.full((H, W), r + 1, np.float32)
    for dy, dx, length in _OFFSETS[r]:
        src = mask[max(0, dy):H + min(0, dy), max(0, dx):W + min(0, dx)]
        dst = d[max(0, -dy):H + min(0, -dy), max(0, -dx):W + min(0, -dx)]
        np.minimum(dst, np.where(src, np.float32(length), np.float32(r + 1)), out=dst)
    return d


def inside_dist(body_big, reach):
    """distance (native px) from each body pixel to the outside; 0 outside the body"""
    inside = body_big > 0.5
    return np.where(inside, dist_to(~inside, reach * SS) / SS, 0), inside


def round_neck(body_big, neck_rows, sigma=1.6):
    """smooth closing (fill the sharp V where neck meets shoulders), only in the neck rows"""
    grown = (blur(body_big, sigma) > 0.12).astype(np.float32)
    closed = (blur(grown, sigma) > 0.88).astype(np.float32)
    closed = np.maximum(closed, body_big)
    out = body_big.copy()
    a, b = neck_rows[0] * SS, neck_rows[1] * SS
    out[a:b] = closed[a:b]
    return smooth_bin(out, 0.5)


def render(body_big, W, H, inner=None, cut_big=None):
    """outline = fresh outer contour + the panel's own inner lines (arm/torso, between the legs) that still
    have body on both sides"""
    outer = RING_CENTER + RING_HALF
    d_in, inside = inside_dist(body_big, outer + 1)
    ol = down(inside * np.clip((outer - d_in) * SS + 0.5, 0, 1), W, H)
    if inner is not None:
        keep = inner
        if cut_big is not None:
            # drop the panel's lines in and right around the removed limb (the new contour takes over there)
            near_cut = (down(cut_big, W, H) > 0.01).astype(np.uint8) * 255
            near_cut = np.asarray(Image.fromarray(near_cut).filter(ImageFilter.MaxFilter(9))) > 0
            keep = drop_small(inner * ~near_cut, 10)
            # lines that used to separate a removed limb end on the new contour; drop the bits now outside
            keep = keep * (down(body_big, W, H) > 0.5)
        ol = np.maximum(ol, keep)
    d_out = dist_to(inside, (BG_MARGIN + 1) * SS) / SS
    bg = down(np.maximum(inside, np.clip((BG_MARGIN - d_out) * SS + 0.5, 0, 1)), W, H)
    return ol, bg, d_in


TOP_LIMBS = (4, 5, 11, 12)    # upper arms, thighs: cut at the shoulder / hip


ISLAND_MIN = 40   # native px: smaller detached bits of body left by a cut are dropped


def drop_islands(body_big):
    """remove detached fragments (e.g. the sliver between the feet once both legs are gone)"""
    H, W = body_big.shape[0] // SS, body_big.shape[1] // SS
    small = down(body_big, W, H) > 0.0     # any coverage: thin slivers count too
    seen = np.zeros_like(small)
    kill = np.zeros_like(small)
    for y0, x0 in zip(*np.nonzero(small)):
        if seen[y0, x0]:
            continue
        comp, q = [(y0, x0)], deque([(y0, x0)])
        seen[y0, x0] = True
        while q:
            y, x = q.popleft()
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < H and 0 <= nx < W and small[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    comp.append((ny, nx))
                    q.append((ny, nx))
        if len(comp) < ISLAND_MIN:
            for y, x in comp:
                kill[y, x] = True
    if not kill.any():
        return body_big
    grown = np.asarray(Image.fromarray(kill.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
    return body_big * (1 - up(grown.astype(np.float32)))


def remove(body_big, label, limbs, crotch_y, holes=()):
    """body minus the given limbs, with a clean, rounded stump"""
    cut = np.zeros_like(body_big)
    gone_all = np.zeros(label.shape, bool)
    for chain in CHAINS:
        part = [i for i in chain if i in limbs]
        if not part:
            continue
        gone = np.isin(label, part)
        if any(i in (11, 12) for i in part):
            # the panel's thigh region reaches up into the pelvis: cut straight across at the crotch instead
            gone[:crotch_y, :] &= ~np.isin(label[:crotch_y, :], (11, 12))
        sigma = TOP_CUT_SMOOTH if any(i in TOP_LIMBS for i in part) else CUT_SMOOTH
        cut = np.maximum(cut, smooth_bin(up(gone.astype(np.float32)), sigma))
        gone_all |= gone
    rest = body_big * (1 - cut)
    # gaps next to a removed limb are open now
    opened = np.zeros(label.shape, bool)
    # only gaps the cut actually reaches open up (one still closed off by an intact limb stays as it was)
    cut_px = (np.asarray(Image.fromarray((cut * 255).astype(np.uint8)).resize(label.shape[::-1], Image.BOX)) > 127)
    near_gone = np.asarray(Image.fromarray(cut_px.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
    for hole in holes:
        if (hole & near_gone).any():
            opened |= hole
    if not opened.any():
        return drop_islands(smooth_bin(rest, CORNER_SMOOTH)), cut, gone_all, opened
    trial = smooth_bin(rest * (1 - up(opened.astype(np.float32))), CORNER_SMOOTH)
    # keep a gap open only if it really joined the outside; otherwise it would be drawn as a floating loop
    empty = np.asarray(Image.fromarray((trial * 255).astype(np.uint8)).resize(label.shape[::-1], Image.BOX)) < 128
    H, W = empty.shape
    reach = np.zeros_like(empty)
    q = deque((x, y) for y in (0, H - 1) for x in range(W) if empty[y, x])
    q.extend((x, y) for x in (0, W - 1) for y in range(H) if empty[y, x])
    for x, y in q:
        reach[y, x] = True
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < W and 0 <= ny < H and empty[ny, nx] and not reach[ny, nx]:
                reach[ny, nx] = True
                q.append((nx, ny))
    final = np.zeros_like(opened)
    for hole in holes:
        if (hole & opened).any() and (hole & reach).any():
            final |= hole
    if final.any():
        rest = rest * (1 - up(final.astype(np.float32)))
    return drop_islands(smooth_bin(rest, CORNER_SMOOTH)), cut, gone_all, final


def find_crotch(ol0, body, label):
    """row where a thigh amputation cuts: about a third of the way down the thigh, below the groin
    (an above-knee stump; the legs of these figures touch almost to the knee, so the leg gap is no guide)"""
    groin_bottom = int(np.nonzero(label == 10)[0].max())
    thigh_bottom = int(np.nonzero(np.isin(label, (11, 12)))[0].max())
    return int(round(groin_bottom + THIGH_STUMP * (thigh_bottom - groin_bottom)))


def main():
    for sex in ("male", "female"):
        W, H, ol0, bg0, body, label, holes, neck_rows = load(sex)
        body_big = round_neck(up(body), neck_rows)
        out_dir = os.path.join(OUT, sex)
        os.makedirs(out_dir, exist_ok=True)

        # the panel's inner lines: outline pixels deep inside the body (not part of the outer contour)
        # (exact distance: the blur estimate overshoots in sharp inward corners such as where the neck meets
        # the shoulders, which made the tip of the outer outline count as an inner line and drew it twice)
        d0 = true_dist(body)
        inner = ol0 * (d0 > INNER_DEPTH)
        inner[neck_rows[0]:neck_rows[1] + 2] = 0     # the panel's V lines there are replaced by the rounded neck
        crotch_y = find_crotch(ol0, body, label)

        ol, bg, _ = render(body_big, W, H, inner)
        e_ol = np.abs(ol - ol0).mean() / max(ol0.mean(), 1e-6)
        e_bg = np.abs(bg - bg0).mean() / max(bg0.mean(), 1e-6)
        print(f"{sex}: intact body vs panel art - outline error {e_ol:.3f}, background error {e_bg:.3f}")
        if CHECK:
            save(ol, (255, 255, 255), os.path.join(out_dir, "_check_ol.png"))
            save(bg, (0, 0, 0), os.path.join(out_dir, "_check_bg.png"))
            continue

        # every combination
        n = 0
        for states in itertools.product(range(4), repeat=4):
            if sum(states) == 0:
                continue
            gone = [i for chain, s in zip(CHAINS, states) for i in chain[:s]]
            rest, cut, _, opened = remove(body_big, label, gone, crotch_y, holes)
            inner_v = inner
            if opened.any():
                # the panel's lines around an opened gap are replaced by the new contour
                grown = np.asarray(Image.fromarray(opened.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(7))) > 0
                inner_v = inner * ~grown
            ol, bg, _ = render(rest, W, H, inner_v, blur(cut, 0.6))
            key = "".join(map(str, states))
            save(bg, (0, 0, 0), os.path.join(out_dir, f"body_{key}_bg.png"))
            save(ol, (255, 255, 255), os.path.join(out_dir, f"body_{key}_ol.png"))
            n += 1

        # stump caps: the part of the outline that runs across the cut, next to what is left of the limb
        for c, chain in enumerate(CHAINS):
            for s in (1, 2, 3):
                gone = chain[:s]
                rest, cut, gone_px, _ = remove(body_big, label, gone, crotch_y, holes)
                d_in, inside = inside_dist(rest, RING_CENTER + RING_HALF + 1.5)
                ring = inside * np.clip((RING_CENTER + RING_HALF + 0.3 - d_in) * SS + 0.5, 0, 1)
                # the wound: where removed flesh joined remaining flesh with no outline between them
                # (edges where the limb only rested against the body are not part of the stump)
                top = gone[-1]
                # only the part the limb hung from (or the top of the thigh that stays): not the other leg
                kept = (body > 0) & ~gone_px & np.isin(label, list(PARENT[top]) + [top])
                wound = np.zeros_like(kept)
                for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                    sh_g = np.roll(np.roll(gone_px, dy, 0), dx, 1)
                    sh_o = np.roll(np.roll(ol0, dy, 0), dx, 1)
                    wound |= kept & sh_g & (ol0 < 0.25) & (sh_o < 0.25)
                # a stump is about one limb wide: stop it running down the torso side (shoulder cuts)
                if wound.any():
                    rows = [(r - l) for r, l in ((np.nonzero(row)[0].max(), np.nonzero(row)[0].min())
                                                  for row in (label == top) if row.any())]
                    span = 1.2 * float(np.median(rows))
                    wy = np.nonzero(wound)[0]
                    wound[int(wy.min() + span) + 1:, :] = False
                near_wound = (blur(up(wound.astype(np.float32)), 2.0) > 0.04).astype(np.float32)
                save(down(ring * near_wound, W, H), (255, 255, 255),
                     os.path.join(out_dir, f"cap_{c}_{s}.png"))
        print(sex, n, "bodies + 12 caps ->", out_dir)


if __name__ == "__main__":
    main()
