"""ltsch: write modular (hierarchical) LTspice schematics from Python, check them, run them.

    import sys; sys.path.insert(0, r"<skill>/scripts")
    from ltsch import Sheet, block_symbol, netlist, simulate

    pins = block_symbol("blk_cp.asy", "CP", "charge pump", left=["up", "dn"], right=["vc"])
    s = Sheet("top.asc")
    cp = s.sym("blk_cp", (720, 240), "XCP")      # -> pins by name: cp["vc"] == (832, 240)
    s.wire(cp["vc"], (912, 240)); s.label((912, 240), "vc")
    s.save()                                     # writes, then lints connectivity
    net = netlist("top.asc"); log, raw = simulate(net)

Pin positions are read from the .asy files (the sheet's folder first, then the LTspice
library), so wiring is done by pin name and rotation/mirroring is handled here.
"""
import os
import re
import subprocess
from pathlib import Path

GRID = 16
BS = chr(92)          # backslash: "Digital" + BS + "dflop" (never let a shell heredoc eat it)


# ------------------------------------------------------------------ LTspice install
def ltspice_exe():
    cands = [os.environ.get("LTSPICE_EXE", ""),
             r"D:\software\LTspice\LTspice.exe",
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\ADI\LTspice\LTspice.exe"),
             r"C:\Program Files\ADI\LTspice\LTspice.exe",
             r"C:\Program Files\LTC\LTspiceXVII\XVIIx64.exe"]
    for c in cands:
        if c and Path(c).is_file():
            return c
    raise FileNotFoundError("LTspice.exe not found: set LTSPICE_EXE")


def lib_sym_dirs():
    return [Path(os.path.expandvars(r"%LOCALAPPDATA%\LTspice\lib\sym")),
            Path(os.path.expandvars(r"%USERPROFILE%\Documents\LTspiceXVII\lib\sym"))]


# ------------------------------------------------------------------ symbols and pins
_ROT = {"R0": lambda x, y: (x, y), "R90": lambda x, y: (-y, x),
        "R180": lambda x, y: (-x, -y), "R270": lambda x, y: (y, -x),
        "M0": lambda x, y: (-x, y), "M90": lambda x, y: (y, x),
        "M180": lambda x, y: (x, -y), "M270": lambda x, y: (-y, -x)}


def find_asy(sym, here="."):
    rel = sym.replace(BS, "/") + ".asy"
    for d in [Path(here)] + lib_sym_dirs():
        p = d / rel
        if p.is_file():
            return p
    raise FileNotFoundError(f"symbol {sym}.asy not in {here} or the LTspice library")


def asy_pins(sym, here="."):
    """[(name, x, y)] in symbol coordinates, in file order"""
    txt = find_asy(sym, here).read_text(encoding="latin-1", errors="replace")
    pins, cur = [], None
    for ln in txt.splitlines():
        m = re.match(r"PIN\s+(-?\d+)\s+(-?\d+)", ln)
        if m:
            cur = [None, int(m[1]), int(m[2])]; pins.append(cur); continue
        m = re.match(r"PINATTR\s+PinName\s+(\S+)", ln)
        if m and cur is not None and cur[0] is None:
            cur[0] = m[1]
    return [tuple(p) for p in pins]


class Pins(dict):
    """pin name -> absolute (x, y); also .name, .sym"""


# ------------------------------------------------------------------ sheet
class Sheet:
    def __init__(self, path, w=1600, h=900):
        self.path = Path(path)
        self.L = ["Version 4", f"SHEET 1 {w} {h}"]
        self.wires, self.flags, self.syms = [], [], []

    # drawing ------------------------------------------------------
    def wire(self, *pts):
        """polyline through pts; every listed point is a segment end (so it can connect)"""
        for a, b in zip(pts, pts[1:]):
            a, b = tuple(a), tuple(b)
            if a != b:
                self.L.append(f"WIRE {a[0]} {a[1]} {b[0]} {b[1]}")
                self.wires.append((a, b))

    def label(self, pt, name, io=None):
        """net name at pt (a wire end/corner or a pin). io = In / Out / BiDir makes it a port
        of this sheet (a pin of its block symbol)."""
        self.L.append(f"FLAG {pt[0]} {pt[1]} {name}")
        if io:
            self.L.append(f"IOPIN {pt[0]} {pt[1]} {io}")
        self.flags.append((tuple(pt), name))

    def gnd(self, pt):
        self.label(pt, "0")

    def port(self, pt, name, io="In"):
        self.label(pt, name, io)

    def sym(self, sym, at, name, value=None, spice=None, rot="R0", windows=None, nc=(), extra=None):
        """place a symbol; returns Pins {pin name: absolute point}.
        windows: {attr index: (dx, dy, just, size)} (0 = InstName, 3 = Value, 39 = SpiceLine),
        in symbol coordinates (they rotate with it). nc: pins you leave open on purpose."""
        x, y = at
        self.L.append(f"SYMBOL {sym} {x} {y} {rot}")
        for k, (dx, dy, just, size) in (windows or {}).items():
            self.L.append(f"WINDOW {k} {dx} {dy} {just} {size}")
        self.L.append(f"SYMATTR InstName {name}")
        if value is not None:
            self.L.append(f"SYMATTR Value {value}")
        if spice is not None:
            self.L.append(f"SYMATTR SpiceLine {spice}")
        for k, v in (extra or {}).items():
            self.L.append(f"SYMATTR {k} {v}")
        f = _ROT[rot]
        p = Pins()
        for n, px, py in asy_pins(sym, self.path.parent):
            dx, dy = f(px, py)
            key = n if n not in p else f"{n}#{len(p)}"
            p[key] = (x + dx, y + dy)
        p.name, p.sym = name, sym
        self.syms.append((p, set(nc)))
        return p

    def text(self, pt, s, size=2, just="Left"):
        self.L.append(f"TEXT {pt[0]} {pt[1]} {just} {size} ;{s}")

    def directive(self, pt, s, size=2):
        self.L.append(f"TEXT {pt[0]} {pt[1]} Left {size} !{s}")

    def frame(self, p1, p2):
        """dashed rectangle (drawing only: groups parts on a flat sheet)"""
        self.L.append(f"RECTANGLE Normal {p1[0]} {p1[1]} {p2[0]} {p2[1]} 2")

    # checks -------------------------------------------------------
    def lint(self):
        """connectivity problems that LTspice would not report, as strings"""
        out = []
        ends = {}
        for a, b in self.wires:
            for e in (a, b):
                ends[e] = ends.get(e, 0) + 1
        pinpts = {}
        for p, _ in self.syms:
            for n, pt in p.items():
                pinpts.setdefault(pt, []).append(f"{p.name}.{n}")
        flagpts = {pt for pt, _ in self.flags}

        def inside(pt, a, b):
            (x, y), (x1, y1), (x2, y2) = pt, a, b
            if x1 == x2 == x:
                return min(y1, y2) < y < max(y1, y2)
            if y1 == y2 == y:
                return min(x1, x2) < x < max(x1, x2)
            return False

        for p, nc in self.syms:
            for n, pt in p.items():
                if n in nc:
                    continue
                if pt not in ends and pt not in flagpts and len(pinpts[pt]) < 2:
                    out.append(f"open pin {p.name}.{n} at {pt} (wire it, or list it in nc=)")
        for e, cnt in ends.items():
            if cnt == 1 and e not in pinpts and e not in flagpts:
                out.append(f"dangling wire end at {e}")
        pts = [(pt, f"pin {', '.join(v)}") for pt, v in pinpts.items()] + \
              [(pt, f"label {n}") for pt, n in self.flags] + [(e, "wire end") for e in ends]
        for pt, what in pts:
            for a, b in self.wires:
                if inside(pt, a, b):
                    out.append(f"{what} at {pt} lies inside wire {a}-{b}: LTspice connects it "
                               f"there; if meant, split the wire at that point so it shows; if not, move one")
        for a, b in self.wires:
            if a[0] != b[0] and a[1] != b[1]:
                out.append(f"diagonal wire {a}-{b}")
        for v in [*ends, *pinpts, *flagpts]:
            if v[0] % GRID or v[1] % GRID:
                out.append(f"off-grid point {v} (grid {GRID})")
        return sorted(set(out))

    def save(self, lint=True, text=True, png=False):
        """write the .asc; then report wiring problems (lint), text collisions (text, see
        ltrender.check_text) and, with png=True, render <sheet>.png to look at"""
        self.path.write_text("\n".join(self.L) + "\n", encoding="latin-1", newline="\n")
        probs = []
        if lint:
            probs += [f"[lint {self.path.name}] {m}" for m in self.lint()]
        if text or png:
            import ltrender
            tp, boxes = ltrender.check_text(self.path)
            if text:
                probs += [f"[text {self.path.name}] {m}" for m in tp]
            if png:
                ltrender.render(self.path, boxes=boxes)
        for m in probs:
            print(m)
        return probs


# ------------------------------------------------------------------ block symbols
def _spread(n, step=96):
    """n pin offsets centred on 0, `step` apart, on the grid"""
    return [int(round(((i - (n - 1) / 2) * step) / GRID)) * GRID for i in range(n)]


def block_symbol(path, title, sub="", left=(), right=(), top=(), bottom=(), w=None, h=None,
                 ty=None, step=96):
    """Write a hierarchical block symbol (SymbolType BLOCK) and return {pin: (x, y)} relative
    to its origin. Pin names must equal the port labels (io=...) of the sheet with the same
    file name (.asc). Inputs left, outputs right, single-ended loads on top/bottom."""
    nv, nh = max(len(left), len(right), 1), max(len(top), len(bottom), 1)
    h = h or max(80, ((nv - 1) * step // 2 // GRID) * GRID + 32 + (8 if nv > 2 else 0))
    w = w or max(112, ((nh - 1) * step // 2 // GRID) * GRID + 64)
    side_y = {y for y in _spread(len(left), step) + _spread(len(right), step)} if (left or right) else set()
    if ty is None:
        ty = 8 if top and not side_y else (-40 if any(abs(y) < 24 for y in side_y) else -16)
    L = ["Version 4", "SymbolType BLOCK", f"RECTANGLE Normal {-w} {-h} {w} {h}",
         f"TEXT 0 {ty} Center 2 {title}"]
    if sub:
        L.append(f"TEXT 0 {ty + 40} Center 1 {sub}")
    if not top:                                    # instance name where no pin wires run
        L.append(f"WINDOW 0 {-w} {-h - 16} Left 2")
    elif not bottom:
        L.append(f"WINDOW 0 {-w} {h + 16} Left 2")
    else:
        L.append(f"WINDOW 0 {-w - 8} {-h + 8} Right 2")
    pins, k = {}, 0
    for names, side, f in [(left, "LEFT", lambda o: (-w, o)), (right, "RIGHT", lambda o: (w, o)),
                           (top, "TOP", lambda o: (o, -h)), (bottom, "BOTTOM", lambda o: (o, h))]:
        for n, o in zip(names, _spread(len(names), step)):
            k += 1
            x, y = f(o)
            L += [f"PIN {x} {y} {side} 8", f"PINATTR PinName {n}", f"PINATTR SpiceOrder {k}"]
            pins[n] = (x, y)
    Path(path).write_text("\n".join(L) + "\n", encoding="latin-1", newline="\n")
    return pins


# ------------------------------------------------------------------ run LTspice
def netlist(asc, timeout=30):
    """asc -> .net next to it. LTspice shows netlist warnings (unused port, floating node)
    in a dialog, which blocks: on timeout the process is killed and the error says so."""
    asc = Path(asc).resolve()
    net = asc.with_suffix(".net")
    t0 = net.stat().st_mtime if net.exists() else 0
    try:
        subprocess.run([ltspice_exe(), "-netlist", str(asc)], cwd=asc.parent, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"LTspice -netlist {asc.name} did not return: it is showing a warning "
                           "dialog (open the .asc in LTspice to read it, then fix the sheet)")
    if not net.exists() or net.stat().st_mtime <= t0:
        raise RuntimeError(f"no new netlist from {asc.name}")
    return net


def simulate(net, timeout=600):
    """run a .net/.cir in batch; returns (log text, raw dict or None)"""
    net = Path(net).resolve()
    subprocess.run([ltspice_exe(), "-b", str(net)], cwd=net.parent, timeout=timeout)
    log = net.with_suffix(".log")
    txt = log.read_bytes().decode("utf-16-le" if log.read_bytes()[1:2] == b"\0" else "latin-1",
                                  errors="replace") if log.exists() else ""
    raw = net.with_suffix(".raw")
    from rawread import read_raw
    return txt, (read_raw(raw) if raw.exists() and "Simulation Failed" not in txt else None)


def sim_failed(log):
    return any(k in log for k in ("Simulation Failed", "Convergence Failure", "Error", "error:"))
