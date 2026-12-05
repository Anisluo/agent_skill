"""Example: charge-pump PLL as a modular LTspice schematic (ltsch).

    python make_pll.py            # writes the sheets here, lints, netlists, simulates, checks lock

Top sheet pll_top.asc:  Vref -> PFD -> CP -> LF (vc) -> VCO -> out -> DIV /10 -> fb -> PFD
Blocks: blk_pfd, blk_cp, blk_lf, blk_vco, blk_div (each a .asy symbol + its own wired .asc).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from ltsch import BS, Sheet, block_symbol, netlist, simulate, sim_failed  # noqa: E402

os.chdir(Path(__file__).resolve().parent)
DFF, AND = "Digital" + BS + "dflop", "Digital" + BS + "and"
FF = "vhigh=1 vlow=0"

# ======================= PFD: two D flip-flops (D = 1) reset together by AND
block_symbol("blk_pfd.asy", "PFD", "phase-freq detector", left=["ref", "fb"], right=["up", "dn"])
s = Sheet("blk_pfd.asc", 900, 700)
a1 = s.sym(DFF, (336, 48), "A1", spice=FF, nc=["_Q"])
a2 = s.sym(DFF, (336, 384), "A2", spice=FF, nc=["_Q"])
a3 = s.sym(AND, (576, 224), "A3", spice=FF + " td=2n", nc=["_Q"])
vdd = s.sym("voltage", (64, 240), "Vdd", "1")
s.port((128, 144), "ref"); s.wire((128, 144), a1["CLK"])
s.port((128, 480), "fb"); s.wire((128, 480), a2["CLK"])
s.wire(vdd["+"], (64, 208), (224, 208)); s.wire((224, 96), (224, 208), (224, 432))   # logic 1 -> D
s.wire((224, 96), a1["D"]); s.wire((224, 432), a2["D"]); s.gnd(vdd["-"])
for f in (a1, a2):
    s.gnd(f["PRE"]); s.gnd(f["com"])
s.wire(a1["Q"], (512, 96), (512, 256), a3["a"]); s.wire((512, 96), (720, 96)); s.port((720, 96), "up", "Out")
s.wire(a2["Q"], (496, 432), (496, 272), a3["b"]); s.wire((496, 432), (720, 432)); s.port((720, 432), "dn", "Out")
s.wire(a3["c"], a3["d"], a3["e"], a3["com"], (560, 336)); s.gnd((560, 336))        # unused inputs
s.wire(a3["Q"], (656, 272), (656, 352)); s.label((656, 352), "rst")
s.wire((656, 352), (336, 352), a1["CLR"]); s.wire((656, 352), (656, 560), (336, 560), a2["CLR"])
s.text((64, -80), "PFD: ref rising edge sets UP, fb rising edge sets DN; when both are 1 the AND resets both (2 ns)")
s.text((64, 624), "UP pulse width = how much ref leads fb;  DN pulse width = how much fb leads ref")
s.save()

# ======================= charge pump: Gup sources Icp while UP, Gdn sinks Icp while DN
block_symbol("blk_cp.asy", "CP", "charge pump", left=["up", "dn"], right=["vc"])
s = Sheet("blk_cp.asc", 800, 400)
gu = s.sym("g", (288, 64), "Gup", "{Icp}")
gd = s.sym("g", (528, 64), "Gdn", "{Icp}")
s.wire(gu["-"], (288, 32), (528, 32), (640, 32)); s.wire((528, 32), gd["-"]); s.port((640, 32), "vc", "Out")
s.port((128, 96), "up"); s.wire((128, 96), gu["NC+"]); s.gnd(gu["NC-"]); s.gnd(gu["+"])
s.port((128, 224), "dn"); s.wire((128, 224), (400, 224), (400, 144), gd["NC-"]); s.gnd(gd["NC+"]); s.gnd(gd["+"])
s.text((64, -64), "charge pump: Gup sources Icp into vc while UP = 1, Gdn sinks Icp while DN = 1 (Icp = 100 uA)")
s.text((64, 288), "(Gdn has its control inputs swapped: I = Icp*(0 - V(dn)), i.e. a current sink)", 1)
s.save()

# ======================= loop filter
block_symbol("blk_lf.asy", "LF", "R1 C1 C2", top=["vc"], w=80, h=64)
s = Sheet("blk_lf.asc", 700, 400)
r1 = s.sym("res", (192, 48), "R1", "{R1}")
c1 = s.sym("cap", (192, 176), "C1", "{C1}")
c2 = s.sym("cap", (336, 64), "C2", "{C2}")
rl = s.sym("res", (448, 48), "Rleak", "1G")
# rail above the parts, a stub down to each top pin: the names sit at pin height, clear of the rail
s.port((96, 32), "vc", "BiDir"); s.wire((96, 32), (208, 32), (352, 32), (464, 32))
for p in (r1["A"], c2["A"], rl["A"]):
    s.wire((p[0], 32), p)
s.wire(r1["B"], (208, 160), c1["A"]); s.label((208, 160), "n1")
s.gnd(c1["B"]); s.gnd(c2["B"]); s.gnd(rl["B"])
s.text((64, -32), "loop filter: I_cp -> voltage. R1 makes the loop stable, C1 holds vc, C2 smooths the ripple")
s.save()

# ======================= VCO
block_symbol("blk_vco.asy", "VCO", "f0 + Kv*vc", left=["vc"], right=["out", "fmhz"])
s = Sheet("blk_vco.asc", 1100, 500)
gv = s.sym("g", (240, 64), "Gvco", "{Kv}")
ip = s.sym("current", (400, 160), "Iph", "{f0}", rot="R180",
           windows={0: (-48, 72, "Left", 2), 3: (-48, 32, "Left", 2)})
cph = s.sym("cap", (496, 48), "Cph", "1")
rph = s.sym("res", (592, 32), "Rph", "1T")
bo = s.sym("bv", (768, 64), "Bout", "V=0.5+0.5*tanh(20*sin(2*pi*V(ph)))")
bf = s.sym("bv", (768, 256), "Bf", "V=({f0}+{Kv}*V(vc))/1Meg")
s.port((64, 96), "vc"); s.wire((64, 96), gv["NC+"]); s.gnd(gv["NC-"]); s.gnd(gv["+"])
s.gnd(ip["+"])
s.wire(gv["-"], (240, 16), (400, 16), (512, 16), (608, 16)); s.label((512, 16), "ph")   # rail above, stubs down
s.wire((400, 16), ip["-"]); s.wire((512, 16), cph["A"]); s.wire((608, 16), rph["A"])
s.gnd(cph["B"]); s.gnd(rph["B"])
s.wire(bo["+"], (768, 32), (896, 32)); s.port((896, 32), "out", "Out"); s.gnd(bo["-"])
s.wire(bf["+"], (768, 240), (896, 240)); s.port((896, 240), "fmhz", "Out"); s.gnd(bf["-"])
s.text((64, -96), "VCO: f = f0 + Kv*vc = 8 MHz + 2 MHz/V * vc.  Current f (A) into Cph = 1 F, so V(ph) = cycles counted")
s.text((64, -64), "Bout: square wave from the phase.  Bf: frequency in MHz, for plotting only")
s.save()

# ======================= divide by 10: Johnson counter
block_symbol("blk_div.asy", "DIV /10", "Johnson counter", left=["fb"], right=["clk"])
s = Sheet("blk_div.asc", 1600, 600)
ff = [s.sym(DFF, (256 + 240 * k, 128), f"D{k}", spice=FF + " td=1n", nc=[] if k == 4 else ["_Q"])
      for k in range(5)]
taps = []
for k, f in enumerate(ff):
    s.gnd(f["PRE"]); s.gnd(f["CLR"]); s.gnd(f["com"])
    x, y = f["CLK"]
    s.wire(f["CLK"], (x - 32, y), (x - 32, 336)); taps.append((x - 32, 336))
    if k < 4:
        s.wire(f["Q"], ff[k + 1]["D"])
end = (ff[4]["Q"][0] + 112, 336)
s.wire(*taps, end); s.port(end, "clk")
q4b = ff[4]["_Q"]
s.wire(q4b, (q4b[0], 400), (ff[0]["D"][0] - 64, 400), (ff[0]["D"][0] - 64, ff[0]["D"][1]), ff[0]["D"])
s.wire(ff[4]["Q"], (ff[4]["Q"][0] + 112, ff[4]["Q"][1])); s.port((ff[4]["Q"][0] + 112, ff[4]["Q"][1]), "fb", "Out")
s.text((64, 0), "divide by N = 10: Johnson counter, 5 D flip-flops in a ring with the last one inverted")
s.text((64, 32), "states 00000 -> 10000 -> 11000 -> ... -> 11111 -> 01111 -> ... -> 00000: 10 clocks per cycle")
s.save()

# ======================= top: the loop
s = Sheet("pll_top.asc", 1700, 900)
vr = s.sym("voltage", (96, 208), "Vref", "PULSE(0 1 0 1n 1n {0.5/fref-1n} {1/fref})",
           windows={3: (-64, 448, "Left", 2)})
pfd = s.sym("blk_pfd", (416, 240), "XPFD")
cp = s.sym("blk_cp", (720, 240), "XCP")
lf = s.sym("blk_lf", (992, 416), "XLF")
vco = s.sym("blk_vco", (1264, 240), "XVCO")
div = s.sym("blk_div", (992, 624), "XDIV")
s.gnd(vr["-"])
# + pin goes up first: the source name sits at pin height
s.wire(vr["+"], (96, 192), (208, 192), pfd["ref"]); s.label((208, 192), "ref")
s.wire(pfd["up"], (576, 192), cp["up"]); s.label((576, 192), "up")
s.wire(pfd["dn"], (576, 288), cp["dn"]); s.label((576, 288), "dn")
s.wire(cp["vc"], (912, 240), (992, 240), vco["vc"]); s.label((912, 240), "vc")
s.wire((992, 240), lf["vc"])
s.wire(vco["out"], (1472, 192), (1552, 192), (1552, 624), div["clk"]); s.label((1472, 192), "out")
s.wire(vco["fmhz"], (1472, 288)); s.label((1472, 288), "fmhz")
s.wire(div["fb"], (560, 624), (208, 624), (208, 288), pfd["fb"]); s.label((560, 624), "fb")
s.text((96, 0), "Charge-pump PLL:  f_ref = 1 MHz,  N = 10  ->  f_out = 10 MHz", 3)
s.text((96, 48), "double-click a block (or right-click > Open its schematic) to see inside")
s.text((96, 736), "loop: PFD compares ref with fb -> CP pushes charge -> LF turns it into vc -> VCO frequency -> /10 -> fb")
s.directive((96, 800), ".param fref=1Meg N=10 f0=8Meg Kv=2Meg Icp=100u R1=15.8k C1=820p C2=82p")
s.directive((96, 840), ".tran 0 100u 0 2n uic")
s.save()

# ======================= verify: netlist, simulate, check lock
if __name__ == "__main__":
    net = netlist("pll_top.asc")
    log, d = simulate(net)
    assert d is not None and not sim_failed(log), log[-600:]
    missing = [n for n in ("v(ref)", "v(fb)", "v(up)", "v(dn)", "v(vc)", "v(out)", "v(fmhz)") if n not in d]
    assert not missing, f"named nets missing from the results: {missing}"
    import numpy as np
    t, vc = d["time"], d["v(vc)"]
    late = vc[t > 90e-6]
    print(f"vc at 99 us = {vc[np.searchsorted(t, 99e-6)]:.4f} V  (lock -> 1.000 V, f_out 10 MHz); "
          f"ripple after 90 us {1e3 * (late.max() - late.min()):.2f} mV")
