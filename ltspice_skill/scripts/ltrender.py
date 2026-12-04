"""ltrender: look at an LTspice schematic without opening LTspice.

    python ltrender.py sheet.asc [more.asc ...]      # writes sheet.png, prints text overlaps
    from ltrender import check_text, render

check_text(asc) -> list of problems: text that collides with other text, crosses a wire, or
sits on a symbol body. render(asc) -> PNG of the sheet (wires, symbols drawn from their .asy
graphics, labels, ports, texts), with the estimated text boxes of every problem in red.

Text boxes are estimates of LTspice's font (Arial-like, sizes 0-7), calibrated on screenshots:
good enough to find collisions, not a pixel-exact copy of the GUI.
"""
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ltsch import _ROT, find_asy  # noqa: E402

SIZE = {0: 0.625, 1: 1.0, 2: 1.5, 3: 2.0, 4: 2.5, 5: 3.5, 6: 5.0, 7: 7.0}
EM = 15.0          # text height (sheet units) at size multiplier 1 (calibrated on screenshots)
CW = 9.8           # average character advance at multiplier 1 (calibrated: 9.1-10.6 measured)
NARROW, WIDE = set("ijlt1.,:;'|!()[]{}fr -I"), set("mwMW%@")
ATTR = {0: "InstName", 3: "Value", 38: "SpiceModel", 39: "SpiceLine", 40: "SpiceLine2", 123: "Value2"}


def text_len(s, mult):
    w = sum(0.55 if ch in NARROW else 1.45 if ch in WIDE else 1.2 if ch.isupper() else 1.0 for ch in s)
    return w * CW * mult


# ------------------------------------------------------------------ parsing
def parse_asy(path):
    g = {"type": "CELL", "lines": [], "rects": [], "circles": [], "arcs": [], "texts": [],
         "windows": {}, "attrs": {}, "pins": []}
    cur = None
    for ln in Path(path).read_text(encoding="latin-1", errors="replace").splitlines():
        t = ln.split()
        if not t:
            continue
        k = t[0]
        if k == "SymbolType":
            g["type"] = t[1]
        elif k == "LINE":
            g["lines"].append(tuple(map(int, t[2:6])))
        elif k == "RECTANGLE":
            g["rects"].append(tuple(map(int, t[2:6])))
        elif k == "CIRCLE":
            g["circles"].append(tuple(map(int, t[2:6])))
        elif k == "ARC":
            g["arcs"].append(tuple(map(int, t[2:10])))
        elif k == "TEXT":
            m = re.match(r"TEXT\s+(-?\d+)\s+(-?\d+)\s+(\S+)\s+(\d+)\s?(.*)", ln)
            if m:
                g["texts"].append((int(m[1]), int(m[2]), m[3], int(m[4]), m[5]))
        elif k == "WINDOW":
            g["windows"][int(t[1])] = (int(t[2]), int(t[3]), t[4], int(t[5]))
        elif k == "SYMATTR":
            g["attrs"][t[1]] = ln.split(None, 2)[2] if len(t) > 2 else ""
        elif k == "PIN":
            cur = {"x": int(t[1]), "y": int(t[2]), "side": t[3], "off": int(t[4]), "name": ""}
            g["pins"].append(cur)
        elif k == "PINATTR" and t[1] == "PinName" and cur is not None:
            cur["name"] = t[2] if len(t) > 2 else ""
    return g


def parse_asc(path):
    sh = {"wires": [], "flags": [], "syms": [], "texts": [], "rects": []}
    sym = None
    for ln in Path(path).read_text(encoding="latin-1", errors="replace").splitlines():
        t = ln.split()
        if not t:
            continue
        k = t[0]
        if k == "WIRE":
            sh["wires"].append(((int(t[1]), int(t[2])), (int(t[3]), int(t[4]))))
        elif k == "FLAG":
            sh["flags"].append({"pt": (int(t[1]), int(t[2])), "name": t[3] if len(t) > 3 else "", "io": None})
        elif k == "IOPIN":
            sh["flags"][-1]["io"] = t[3]
        elif k == "SYMBOL":
            sym = {"name": t[1], "at": (int(t[2]), int(t[3])), "rot": t[4], "windows": {}, "attrs": {}}
            sh["syms"].append(sym)
        elif k == "WINDOW" and sym is not None:
            sym["windows"][int(t[1])] = (int(t[2]), int(t[3]), t[4], int(t[5]))
        elif k == "SYMATTR" and sym is not None:
            sym["attrs"][t[1]] = ln.split(None, 2)[2] if len(t) > 2 else ""
        elif k == "TEXT":
            m = re.match(r"TEXT\s+(-?\d+)\s+(-?\d+)\s+(\S+)\s+(\d+)\s+(.*)", ln)
            if m:
                s = m[5]
                kind = "directive" if s.startswith("!") else "comment"
                sh["texts"].append({"x": int(m[1]), "y": int(m[2]), "just": m[3], "size": int(m[4]),
                                    "s": s[1:] if s[:1] in "!;" else s, "kind": kind})
        elif k == "RECTANGLE":
            sh["rects"].append(tuple(map(int, t[2:6])))
    return sh


# ------------------------------------------------------------------ geometry
def local_box(x, y, just, size, s):
    """text box (x0, y0, x1, y1) in the frame it is written in, before any rotation"""
    m = SIZE.get(size, 1.5)
    L, H = text_len(s, m), EM * m
    vert = just.startswith("V")
    j = just[1:] if vert else just
    if j == "Left":
        b = (0, -H / 2, L, H / 2)
    elif j == "Right":
        b = (-L, -H / 2, 0, H / 2)
    elif j == "Top":
        b = (-L / 2, 0, L / 2, H)
    elif j == "Bottom":
        b = (-L / 2, -H, L / 2, 0)
    else:                                                    # Center
        b = (-L / 2, -H / 2, L / 2, H / 2)
    if vert:                                                 # V-text reads bottom to top
        b = (b[1], -b[2], b[3], -b[0])
    return (x + b[0], y + b[1], x + b[2], y + b[3]), vert


def ha_of(just, rot="R0"):
    """horizontal alignment to draw a text with (render only)"""
    if just.startswith("V") or rot in ("R90", "R270", "M90", "M270"):
        return "center"
    flip = rot == "M0"
    if just == "Left":
        return "right" if flip else "left"
    if just == "Right":
        return "left" if flip else "right"
    return "center"


def xform_box(box, rot, at, anchor=None):
    """box written in symbol coordinates -> sheet box. With R180 LTspice keeps text upright
    and keeps its justification, only the anchor moves (seen on rotated current sources)."""
    f = _ROT[rot]
    if rot == "R180" and anchor is not None:
        ax, ay = f(*anchor)
        dx, dy = ax - anchor[0], ay - anchor[1]
        return (box[0] + dx + at[0], box[1] + dy + at[1], box[2] + dx + at[0], box[3] + dy + at[1])
    pts = [f(px, py) for px in (box[0], box[2]) for py in (box[1], box[3])]
    xs, ys = [p[0] + at[0] for p in pts], [p[1] + at[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def arc_points(a, n=24):
    """points along an .asy ARC (bbox x1 y1 x2 y2, start x3 y3, end x4 y4), drawn
    counter-clockwise on screen from start to end"""
    x1, y1, x2, y2, x3, y3, x4, y4 = a
    cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1) / 2 or 1, abs(y2 - y1) / 2 or 1
    ts = math.atan2((y3 - cy) / ry, (x3 - cx) / rx)
    te = math.atan2((y4 - cy) / ry, (x4 - cx) / rx)
    span = (ts - te) % (2 * math.pi) or 2 * math.pi
    return [(cx + rx * math.cos(ts - span * i / n), cy + ry * math.sin(ts - span * i / n)) for i in range(n + 1)]


def shrink(b, d):
    return (b[0] + d, b[1] + d, b[2] - d, b[3] - d)


def boxes_hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inside_frac(a, b):
    """share of box a that lies inside box b"""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0])); h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]))


def seg_hits_box(p, q, b):
    (x1, y1), (x2, y2) = p, q
    if x1 == x2:
        return b[0] < x1 < b[2] and min(y1, y2) < b[3] and max(y1, y2) > b[1]
    if y1 == y2:
        return b[1] < y1 < b[3] and min(x1, x2) < b[2] and max(x1, x2) > b[0]
    n = 20                                                   # diagonal: sample
    return any(b[0] < x1 + (x2 - x1) * i / n < b[2] and b[1] < y1 + (y2 - y1) * i / n < b[3]
               for i in range(n + 1))


# ------------------------------------------------------------------ scene
def scene(asc):
    """everything that is drawn: texts (with boxes), wires, symbol bodies and graphics"""
    asc = Path(asc)
    sh = parse_asc(asc)
    texts, bodies, graphics = [], [], []
    ends = {}
    for a, b in sh["wires"]:
        for e in (a, b):
            ends.setdefault(e, []).append((a, b))

    for i, sy in enumerate(sh["syms"]):
        try:
            g = parse_asy(find_asy(sy["name"], asc.parent))
        except FileNotFoundError:
            continue
        rot, at, f = sy["rot"], sy["at"], _ROT[sy["rot"]]
        owner = f"{sy['attrs'].get('InstName', sy['name'])}"
        pts, solid = [], []
        for x1, y1, x2, y2 in g["lines"] + g["rects"] + g["circles"]:
            pts += [(x1, y1), (x2, y2)]
        for x1, y1, x2, y2 in g["rects"] + g["circles"]:       # filled-looking shapes
            solid += [(x1, y1), (x2, y2)]
        for a in g["arcs"]:
            pts += arc_points(a)

        def sheet_box(ps):
            xs, ys = zip(*[f(*p) for p in ps])
            return (min(xs) + at[0], min(ys) + at[1], max(xs) + at[0], max(ys) + at[1])
        if pts:
            bodies.append({"owner": owner, "box": sheet_box(pts), "block": g["type"] == "BLOCK",
                           "solid": sheet_box(solid) if solid else None})
        graphics.append((g, rot, at))
        own = g["type"] == "BLOCK"
        # attribute windows
        wins = dict(g["windows"]); wins.update(sy["windows"])
        attrs = dict(g["attrs"]); attrs.update(sy["attrs"])
        for k, (wx, wy, just, size) in wins.items():
            val = attrs.get(ATTR.get(k, ""), "")
            if not val or just == "Invisible":
                continue
            lb, vert = local_box(wx, wy, just, size, val)
            texts.append({"s": val, "box": xform_box(lb, rot, at, (wx, wy)), "owner": owner, "kind": "attr", "ha": ha_of(just, rot),
                          "fixed": False, "size": size, "vert": vert ^ (rot in ("R90", "R270", "M90", "M270"))})
        # symbol's own texts and pin names
        for tx, ty, just, size, s in g["texts"]:
            lb, vert = local_box(tx, ty, just, size, s)
            texts.append({"s": s, "box": xform_box(lb, rot, at), "owner": owner, "kind": "symtext", "ha": ha_of(just, rot),
                          "fixed": not own, "size": size, "vert": vert ^ (rot in ("R90", "R270", "M90", "M270"))})
        for p in g["pins"]:
            if p["side"] == "NONE" or not p["name"]:
                continue
            s = p["name"].lstrip("_")
            j = {"LEFT": "Left", "RIGHT": "Right", "TOP": "Top", "BOTTOM": "Bottom"}.get(p["side"], "Left")
            dx = {"LEFT": p["off"], "RIGHT": -p["off"]}.get(p["side"], 0)
            dy = {"TOP": p["off"], "BOTTOM": -p["off"]}.get(p["side"], 0)
            lb, _ = local_box(p["x"] + dx, p["y"] + dy, j, 2, s)
            texts.append({"s": s, "box": xform_box(lb, rot, at), "owner": owner, "kind": "pin", "ha": ha_of(j, rot),
                          "fixed": not own, "size": 2, "vert": rot in ("R90", "R270", "M90", "M270")})

    for fl in sh["flags"]:
        x, y = fl["pt"]
        if fl["name"] == "0":
            graphics.append(("gnd", x, y)); continue
        ws = ends.get((x, y), [])
        horiz = [w for w in ws if w[0][1] == w[1][1]]
        vertw = [w for w in ws if w[0][0] == w[1][0]]
        m = SIZE[2]; L, H = text_len(fl["name"], m), EM * m
        if fl["io"]:                                          # port: arrow box pointing away from its wire
            if horiz or not vertw:
                other = horiz[0][1] if horiz and horiz[0][0] == (x, y) else horiz[0][0] if horiz else (x + 1, y)
                d = -1 if other[0] > x else 1
                box = (x, y - H / 2 - 4, x + d * (L + 28), y + H / 2 + 4)
                vert = False
            else:
                other = vertw[0][1] if vertw[0][0] == (x, y) else vertw[0][0]
                d = -1 if other[1] > y else 1
                box = (x - H / 2 - 4, y, x + H / 2 + 4, y + d * (L + 28))
                vert = True
            box = (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3]))
            texts.append({"s": fl["name"], "box": box, "owner": f"port {fl['name']}", "kind": "port",
                          "fixed": False, "size": 2, "vert": vert, "pt": (x, y)})
        else:                                                 # net label: on the side free of wires
            other = [w[1] if w[0] == (x, y) else w[0] for w in ws]
            left = any(o[0] < x for o in other); right = any(o[0] > x for o in other)
            up = any(o[1] < y for o in other); down = any(o[1] > y for o in other)
            vert, ha = False, "center"
            if (left and right) or not ws:
                box = (x - L / 2, y - 6 - H, x + L / 2, y - 6)              # above, centred
            elif left:
                box, ha = (x + 8, y - H / 2, x + 8 + L, y + H / 2), "left"  # to the right
            elif right:
                box, ha = (x - 8 - L, y - H / 2, x - 8, y + H / 2), "right"  # to the left
            elif up and down:
                box, vert = (x - 6 - H, y - L / 2, x - 6, y + L / 2), True  # beside, vertical
            elif up:
                box = (x - L / 2, y + 8, x + L / 2, y + 8 + H)              # below
            else:
                box = (x - L / 2, y - 8 - H, x + L / 2, y - 8)              # above
            texts.append({"s": fl["name"], "box": box, "owner": f"label {fl['name']}@{x},{y}",
                          "kind": "label", "fixed": False, "size": 2, "vert": vert, "pt": (x, y), "ha": ha})

    for t in sh["texts"]:
        lb, vert = local_box(t["x"], t["y"], t["just"], t["size"], t["s"])
        texts.append({"s": t["s"], "box": lb, "owner": f"text@{t['x']},{t['y']}", "kind": t["kind"],
                      "fixed": False, "size": t["size"], "vert": vert, "ha": ha_of(t["just"])})
    return {"sh": sh, "texts": texts, "bodies": bodies, "graphics": graphics, "ends": ends}


# ------------------------------------------------------------------ the check
def check_text(asc, margin=2):
    sc = scene(asc)
    T, out, bad = sc["texts"], [], set()

    def name(t):
        s = t["s"] if len(t["s"]) <= 28 else t["s"][:25] + "..."
        return f'{t["kind"]} "{s}" ({t["owner"]})'

    for i in range(len(T)):
        a = shrink(T[i]["box"], margin)
        for j in range(i + 1, len(T)):
            if T[i]["owner"] == T[j]["owner"] and (T[i]["fixed"] and T[j]["fixed"]):
                continue                                       # library symbol's own drawing
            if boxes_hit(a, shrink(T[j]["box"], margin)):
                out.append(f"{name(T[i])} overlaps {name(T[j])}"); bad |= {i, j}
        for p, q in sc["sh"]["wires"]:
            pt = T[i].get("pt")
            if pt in (p, q) and T[i]["kind"] == "port":
                continue
            if seg_hits_box(p, q, a):
                out.append(f"{name(T[i])} is crossed by wire {p}-{q}"); bad.add(i)
        for b in sc["bodies"]:
            if T[i]["owner"] == b["owner"]:
                if T[i]["kind"] == "attr" and b["solid"] and inside_frac(a, shrink(b["solid"], 2)) > 0.3:
                    out.append(f"{name(T[i])} sits on its own symbol body"); bad.add(i)
                continue
            if boxes_hit(a, shrink(b["box"], 2)):
                out.append(f"{name(T[i])} sits on symbol {b['owner']}"); bad.add(i)
    return sorted(set(out)), [T[i]["box"] for i in sorted(bad)]


# ------------------------------------------------------------------ the picture
def render(asc, png=None, boxes=None, scale=0.9):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Ellipse, Polygon, Rectangle

    asc = Path(asc)
    png = Path(png) if png else asc.with_suffix(".png")
    sc = scene(asc)
    if boxes is None:
        _, boxes = check_text(asc)
    xs, ys = [], []
    for a, b in sc["sh"]["wires"]:
        xs += [a[0], b[0]]; ys += [a[1], b[1]]
    for t in sc["texts"]:
        xs += [t["box"][0], t["box"][2]]; ys += [t["box"][1], t["box"][3]]
    for b in sc["bodies"]:
        xs += [b["box"][0], b["box"][2]]; ys += [b["box"][1], b["box"][3]]
    x0, x1, y0, y1 = min(xs) - 40, max(xs) + 40, min(ys) - 40, max(ys) + 40
    k = scale / 100                                              # inches per sheet unit
    fig = plt.figure(figsize=((x1 - x0) * k, (y1 - y0) * k), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(x0, x1); ax.set_ylim(y1, y0); ax.axis("off")
    fig.patch.set_facecolor("#d8d8d8")
    pt_per_unit = k * 72
    WIRE, SYM, TXT = "#1f3fbf", "#202060", "#000000"

    for a, b in sc["sh"]["wires"]:
        ax.plot([a[0], b[0]], [a[1], b[1]], color=WIRE, lw=1.2)
    for e, ws in sc["ends"].items():
        if len(ws) >= 3:
            ax.add_patch(Rectangle((e[0] - 5, e[1] - 5), 10, 10, color=WIRE))
    for x1_, y1_, x2_, y2_ in sc["sh"]["rects"]:
        ax.add_patch(Rectangle((min(x1_, x2_), min(y1_, y2_)), abs(x2_ - x1_), abs(y2_ - y1_),
                               fill=False, ls="--", color="#606060"))
    for gr in sc["graphics"]:
        if gr[0] == "gnd":
            _, x, y = gr
            ax.add_patch(Polygon([(x - 16, y), (x + 16, y), (x, y + 16)], closed=True, fill=False, color=SYM, lw=1))
            continue
        g, rot, at = gr
        f = _ROT[rot]
        T = lambda x, y: (f(x, y)[0] + at[0], f(x, y)[1] + at[1])  # noqa: E731
        for x1_, y1_, x2_, y2_ in g["lines"]:
            (a1, b1), (a2, b2) = T(x1_, y1_), T(x2_, y2_)
            ax.plot([a1, a2], [b1, b2], color=SYM, lw=1)
        for x1_, y1_, x2_, y2_ in g["rects"]:
            (a1, b1), (a2, b2) = T(x1_, y1_), T(x2_, y2_)
            ax.add_patch(Rectangle((min(a1, a2), min(b1, b2)), abs(a2 - a1), abs(b2 - b1), fill=False, color=SYM, lw=1))
        for x1_, y1_, x2_, y2_ in g["circles"]:
            (a1, b1), (a2, b2) = T(x1_, y1_), T(x2_, y2_)
            ax.add_patch(Ellipse(((a1 + a2) / 2, (b1 + b2) / 2), abs(a2 - a1), abs(b2 - b1), fill=False, color=SYM, lw=1))
        for a in g["arcs"]:
            px, py = zip(*[T(*p) for p in arc_points(a)])
            ax.plot(px, py, color=SYM, lw=1)
    for t in sc["texts"]:
        b = t["box"]; cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        fs = EM * SIZE.get(t["size"], 1.5) * pt_per_unit * 0.95
        color = "#0000c0" if t["kind"] == "comment" else TXT
        if t["kind"] == "port":
            ax.add_patch(Rectangle((b[0], b[1]), b[2] - b[0], b[3] - b[1], fill=False, color=SYM, lw=1))
        ha = t.get("ha", "center")
        tx = b[0] if ha == "left" else b[2] if ha == "right" else cx
        ax.text(tx, cy, t["s"], ha=ha, va="center", fontsize=fs, color=color,
                rotation=90 if t["vert"] else 0, family="DejaVu Sans", weight="bold")
    for b in boxes or []:
        ax.add_patch(Rectangle((b[0], b[1]), b[2] - b[0], b[3] - b[1], fill=False, color="red", lw=1.5))
    fig.savefig(png, facecolor=fig.get_facecolor())
    plt.close(fig)
    return png


if __name__ == "__main__":
    for a in sys.argv[1:]:
        probs, boxes = check_text(a)
        for p in probs:
            print(f"[text {Path(a).name}] {p}")
        print(f"{Path(a).name}: {len(probs)} text problems -> {render(a, boxes=boxes)}")
