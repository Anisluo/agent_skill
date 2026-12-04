"""4-bit SAR ADC as a modular LTspice schematic (built with ltspice_skill / ltsch).

    python make_sar.py     # writes the sheets, lints, netlists, simulates, checks every code

Top sheet sar_top.asc:
    Vin -> S/H -> CMP(+) ;  CMP -> SAR logic -> b3..b0 -> R-2R DAC -> vdac -> CMP(-)
Timing: clk period Tc; smp high for one Tc every 6 Tc (track), then the SAR tests b3, b2,
b1, b0 one clock each, and eoc marks the clock in which the code is valid.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from ltsch import BS, Sheet, block_symbol, netlist, simulate, sim_failed  # noqa: E402

os.chdir(Path(__file__).resolve().parent)
DFF, AND, OR, INV = ("Digital" + BS + n for n in ("dflop", "and", "or", "inv"))
LOGIC = "vhigh=1 vlow=0 td=1n"
BITS = ["b3", "b2", "b1", "b0"]

# ======================= S/H: switch + hold capacitor + unity buffer
block_symbol("blk_sh.asy", "S/H", "sample & hold", left=["in"], right=["vsh"], top=["smp"], ty=-8)
s = Sheet("blk_sh.asc", 800, 400)
sw = s.sym("sw", (192, 96), "S1", "SWSH", rot="R270")           # A left, B right, control below
ch = s.sym("cap", (352, 128), "Chold", "10p")                  # hangs below the hold node on a stub
eb = s.sym("e", (592, 80), "Ebuf", "1")
s.port((64, 96), "in"); s.wire((64, 96), sw["A"])
s.wire(sw["B"], (368, 96), (448, 96), (512, 96), (512, 112), eb["P"]); s.label((448, 96), "hold")
s.wire((368, 96), ch["A"])
s.gnd(ch["B"]); s.gnd(eb["N"]); s.gnd(eb["-"]); s.gnd(sw["NC-"])
s.port((272, 240), "smp"); s.wire((272, 240), sw["NC+"])
s.wire(eb["+"], (592, 48), (720, 48)); s.port((720, 48), "vsh", "Out")
s.text((64, -64), "S/H: S1 closed while smp = 1 (track), open when smp falls (hold on Chold); Ebuf = unity buffer")
s.directive((64, 352), ".model SWSH SW(Ron=100 Roff=1T Vt=0.5 Vh=0)")
s.save()

# ======================= comparator
block_symbol("blk_cmp.asy", "CMP", "comparator", left=["inp", "inn"], right=["cmp"])
s = Sheet("blk_cmp.asc", 600, 300)
ec = s.sym("e", (288, 64), "Ecmp", "table=(-1m,0,1m,1)")
s.port((96, 96), "inp"); s.wire((96, 96), ec["P"])
s.port((96, 144), "inn"); s.wire((96, 144), ec["N"])
s.wire(ec["+"], (288, 48), (416, 48)); s.port((416, 48), "cmp", "Out"); s.gnd(ec["-"])
s.text((64, -32), "comparator: cmp = 1 when inp > inn (vsh > vdac: keep the bit under test), 0..1 V over +-1 mV")
s.save()

# ======================= R-2R DAC
block_symbol("blk_dac.asy", "DAC", "4-bit R-2R", top=BITS, left=["vdac"], ty=-8)
s = Sheet("blk_dac.asc", 1100, 400)
xn = [256, 448, 640, 832]                                       # nodes of b3 (output) .. b0
for k, (x, b) in enumerate(zip(xn, BITS)):
    r2 = s.sym("res", (x - 16, -80), f"R2_{b}", "20k")         # A (x,-64) top, B (x,16)
    s.port((x, -128), b); s.wire((x, -128), r2["A"]); s.wire(r2["B"], (x, 96))
    if k < 3:
        rs = s.sym("res", (x + 144, 80), f"R_{k}", "10k", rot="R90")   # B (x+48,96), A (x+128,96)
        s.wire((x, 96), rs["B"]); s.wire(rs["A"], (xn[k + 1], 96))
rt = s.sym("res", (xn[3] - 16, 80), "Rterm", "20k")             # A (x0,96), B (x0,176)
s.gnd(rt["B"])
s.port((96, 96), "vdac", "Out"); s.wire((96, 96), (xn[0], 96))
s.text((64, -224), "R-2R DAC: vdac = b3/2 + b2/4 + b1/8 + b0/16 (bits are 0/1 V); full scale 15/16 V")
s.save()

# ======================= SAR logic
block_symbol("blk_sar.asy", "SAR", "successive approx. register", left=["cmp"], right=["eoc"],
             top=["clk", "smp"], bottom=BITS, ty=-24)
s = Sheet("blk_sar.asc", 2000, 1000)
P = 352
xs = [320 + P * c for c in range(5)]                            # columns: b3, b2, b1, b0, eoc
seq = [s.sym(DFF, (x, 64), f"S{c}", spice=LOGIC, nc=["_Q"]) for c, x in enumerate(xs)]
for f in seq:
    s.gnd(f["PRE"]); s.gnd(f["CLR"]); s.gnd(f["com"])
# sequencer: smp -> S0 -> S1 -> S2 -> S3 -> S4 (= eoc), all on clk
s.port((32, 112), "smp"); s.wire((32, 112), seq[0]["D"])
clk_taps = []
for c, (x, f) in enumerate(zip(xs, seq)):
    s.wire(f["CLK"], (x - 112, 160), (x - 112, 256)); clk_taps.append((x - 112, 256))
s.port((96, 256), "clk"); s.wire((96, 256), *clk_taps)
inv = s.sym(INV, (128, 400), "U1", spice="vhigh=1 vlow=0 td=0.5n")
s.wire((96, 256), (96, 464), inv["in"]); s.gnd(inv["com"])
s.label((288, 464), "clkb")                                    # away from the inverter
clkb_taps, cmp_taps, smp_taps = [], [], []
for c in range(4):
    x = xs[c]
    t = (x + 128, 304)                                          # T_c = bit c under test
    s.wire(seq[c]["Q"], (x + 128, 112), seq[c + 1]["D"])
    g = s.sym(AND, (x + 160, 336), f"G{c}", spice=LOGIC, nc=["_Q"])
    s.wire((x + 128, 112), t, g["a"])
    s.wire(g["c"], g["d"], g["e"], g["com"], (x + 144, 448)); s.gnd((x + 144, 448))
    s.wire(g["b"], (x + 112, 384), (x + 112, 464)); clkb_taps.append((x + 112, 464))
    k = s.sym(DFF, (x + 304, 528), f"K{c}", spice=LOGIC, nc=["_Q"])
    s.wire(g["Q"], (x + 208, 384), (x + 208, 624), k["CLK"])     # gated clock: mid-step of T_c
    s.wire(k["D"], (x + 192, 576), (x + 192, 736)); cmp_taps.append((x + 192, 736))
    s.wire(k["CLR"], (x + 304, 784)); smp_taps.append((x + 304, 784))
    s.gnd(k["PRE"]); s.gnd(k["com"])
    o = s.sym(OR, (x + 448, 528), f"O{c}", spice=LOGIC, nc=["_Q"])
    s.wire(t, (x + 416, 304), o["a"]); s.wire(k["Q"], o["b"])
    s.wire(o["c"], o["d"], o["e"], o["com"], (x + 432, 640)); s.gnd((x + 432, 640))
    s.wire(o["Q"], (x + 512, 576), (x + 512, 864)); s.port((x + 512, 864), BITS[c], "Out")   # clear of O._Q
s.wire(inv["_Q"], (288, 464), *clkb_taps)
s.port((128, 736), "cmp"); s.wire((128, 736), *cmp_taps)                # port box clear of the smp line
s.wire((32, 112), (32, 784), *smp_taps)
q4 = seq[4]["Q"]; s.wire(q4, (q4[0] + 64, q4[1])); s.port((q4[0] + 64, q4[1]), "eoc", "Out")
s.text((32, -96), "SAR logic: S0..S3 = one-hot sequencer (T3..T0, one clk each after smp), S4 = eoc")
s.text((32, -56), "G: T AND clkb -> K latches cmp in the middle of its step (cleared by smp);  O: bit = T OR K")
s.save()

# ======================= top
s = Sheet("sar_top.asc", 1900, 1100)
vclk = s.sym("voltage", (-32, -48), "Vclk", "PULSE(0 1 0 1n 1n {Tc/2-1n} {Tc})")
vsmp = s.sym("voltage", (-32, 176), "Vsmp", "PULSE(0 1 {0.1*Tc} 1n 1n {Tc-1n} {6*Tc})")
vin = s.sym("voltage", (-32, 336), "Vin", "PWL(0 0.02 {120*Tc} 0.98)")
sh = s.sym("blk_sh", (736, 320), "XSH")
cmp = s.sym("blk_cmp", (1072, 368), "XCMP")
sar = s.sym("blk_sar", (1520, 368), "XSAR")
dac = s.sym("blk_dac", (1520, 688), "XDAC")
for v in (vclk, vsmp, vin):
    s.gnd(v["-"])
s.wire(vin["+"], (-32, 320), (256, 320), sh["in"]); s.label((256, 320), "vin")
s.wire(vsmp["+"], (-32, 160), (256, 160), (736, 160), (sar["smp"][0], 160), sar["smp"]); s.label((256, 160), "smp")
s.wire((736, 160), sh["smp"])
s.wire(vclk["+"], (-32, -64), (256, -64), (sar["clk"][0], -64), sar["clk"]); s.label((256, -64), "clk")
s.wire(sh["vsh"], (912, 320), cmp["inp"]); s.label((912, 320), "vsh")
s.wire(cmp["cmp"], (1248, 368), sar["cmp"]); s.label((1248, 368), "cmp")
for b in BITS:
    x = sar[b][0]
    s.wire(sar[b], (x, 528), dac[b]); s.label((x, 528), b)
s.wire(dac["vdac"], (1104, 688), (912, 688), (912, 416), cmp["inn"]); s.label((1104, 688), "vdac")
s.wire(sar["eoc"], (1824, 368)); s.label((1824, 368), "eoc")
s.text((96, -224), "4-bit SAR ADC:  track (smp) -> test b3, b2, b1, b0 (one clk each) -> eoc", 3)
s.text((96, -176), "double-click a block (or right-click > Open its schematic) to see inside")
s.text((96, 832), "loop: S/H holds vin -> CMP compares vsh with vdac -> SAR keeps or drops the bit under test -> DAC -> vdac")
s.text((96, 872), "the code is valid while eoc = 1: vdac = code/16 V")
s.directive((96, 928), ".param Tc=1u")
s.directive((96, 968), ".tran 0 {120*Tc} 0 2n")
s.save()

# ======================= verify: every code against floor(16*vsh)
if __name__ == "__main__":
    import numpy as np
    net = netlist("sar_top.asc")
    log, d = simulate(net)
    assert d is not None and not sim_failed(log), log[-800:]
    t = d["time"]
    rows, bad = [], 0
    for n in range(20):
        te = (6 * n + 5.9) * 1e-6                              # end of the eoc clock of conversion n
        i = np.searchsorted(t, te)
        if i >= len(t):
            break
        vsh, vdac, eoc = d["v(vsh)"][i], d["v(vdac)"][i], d["v(eoc)"][i]
        bits = "".join("1" if d[f"v({b})"][i] > 0.5 else "0" for b in BITS)
        code, want = round(vdac * 16), min(15, int(np.floor(vsh * 16)))
        bad += code != want
        rows.append(f"{n:2d}  vsh {vsh:.4f}  bits {bits}  code {code:2d}  want {want:2d}  eoc {eoc:.0f}")
    print("\n".join(rows))
    print("all codes correct" if bad == 0 else f"{bad} wrong codes")
