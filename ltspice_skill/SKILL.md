---
name: ltspice-skill
description: Build LTspice schematics (.asc) that a person can read - modular, hierarchical, wired - by generating them from Python, verify them by netlisting and simulating, and check/render them to PNG without opening LTspice. Use this whenever the user wants a circuit drawn, simulated or demonstrated in LTspice (PLL, ADC, filter, oscillator, power stage, sensor front end, TDC, any block diagram turned into a circuit), asks to "open it in LTspice", "draw the topology", "make the schematic modular/clean", or wants an existing .cir/.net netlist turned into a schematic - even if they only say "simulate X in LTspice".
---

# Modular LTspice schematics

A netlist simulates, but a person learns the circuit from the schematic. What makes an
LTspice schematic readable is the same thing that makes a block diagram readable: **the top
sheet shows the functional modules and the real signal paths between them, and each module
opens into its own sheet where the parts are actually wired.** A flat sheet of parts tied
together by net labels is legal SPICE but hides the topology - avoid it.

All drawing goes through `scripts/ltsch.py`: it reads pin positions from the `.asy` symbol
files (sheet folder first, then the LTspice library), so you connect pins **by name**
(`cp["vc"]`) instead of computing coordinates, it handles all 8 rotations/mirrors (verified
against LTspice netlists), and `Sheet.save()` lints connectivity. `examples/pll/make_pll.py`
is a complete worked example (charge-pump PLL, 5 blocks, Johnson-counter divider), and
`examples/sar/make_sar.py` a digital-heavy one (4-bit SAR ADC); read the closer one before
writing a new generator - copying its structure is the fastest route.

## Workflow

1. **Partition into modules by function**, following the signal: e.g. PLL = PFD, CP, LF, VCO,
   DIV; ADC = S/H, comparator, DAC, SAR logic. A module is something you would draw as one
   box on a whiteboard. 3-7 modules on the top sheet is the comfortable range.
2. **Write one Python generator** (`make_<name>.py` next to the schematics). For each module:
   `block_symbol("blk_x.asy", "TITLE", "subtitle", left=[inputs], right=[outputs], top=[...])`
   then a `Sheet("blk_x.asc")` whose ports are `s.port(pt, name, "In"/"Out"/"BiDir")` with
   exactly the pin names of the symbol. Then the top `Sheet`, placing blocks with
   `s.sym("blk_x", (x, y), "XNAME")` and wiring their pins.
3. **Run it.** `Sheet.save()` prints two kinds of problem; fix every line, each kind has
   been a real bug or a real eyesore at least once:
   - `[lint]` wiring: open pin, dangling end, pin/label/wire end inside a wire (LTspice
     connects it silently), off-grid point.
   - `[text]` (`ltrender.check_text`): text that overlaps other text, is crossed by a wire, or
     sits on a symbol body - names, values, pin names, net labels, ports, comments.
   Then `netlist(asc)` and `simulate(net)`; check the result numerically against what the
   circuit should do (lock voltage, gain, frequency, every ADC code...) - write that check into
   the generator's `__main__` so a layout edit is re-verified by the same command. Also assert that every
   net you labelled appears in the results (`v(ref)` ...): a lost label silently turns a net
   into `n001`, and the circuit still simulates. Keep the
   generator: layout changes are a coordinate edit and a re-run, never hand-editing the .asc.
4. **Look at it - without LTspice.** `python scripts/ltrender.py <sheet>.asc ...` (or
   `save(png=True)`) renders each sheet to `<sheet>.png` from the .asy graphics, with any text
   problem boxed in red; read the PNGs to judge the layout as a whole (flow, spacing,
   crowding), which no check measures. No GUI, no screenshots, no computer use needed. Finally
   open the top sheet for the user (`Start-Process <LTspice.exe> '"<path>.asc"'`) and tell them
   how to go inside a block (double-click, or right-click > Open its schematic) and which nets
   to probe. The text boxes are estimates (calibrated to within ~10% of LTspice's font); if the
   user reports an overlap the check missed, widen `CW`/`EM` in `ltrender.py` rather than
   patching one sheet.

## Layout conventions (why they help)

- **Signal flows left to right; feedback returns along the bottom.** The eye reads the loop
  in one pass. Inputs on a block's left, outputs on its right, single loads (a filter to
  ground) hang below the node on a top pin.
- **Grid 16, blocks 224x160 by default** (`block_symbol` sizes itself from the pin count,
  pins 96 apart). Leave >= 64 between a block edge and anything else so pin names and
  instance names never touch.
- **Name nets on the top sheet with `s.label()` at a wire corner/end**, in the gap between
  blocks: the label names the wire, the wire shows the connection. Use labels instead of
  wires only for ground and, inside a sheet, for a short internal net (`rst`, `ph`).
- **Inside a block, wire real connections too.** Prefer sources whose control pins are wired
  (`g` VCCS, `e` VCVS, `f`/`h`) over behavioural `B` sources that read `V(node)` by name: a
  port that nothing is wired to makes LTspice raise "Unused port" and hides the dependency.
  Keep `B` sources for genuinely nonlinear functions (waveshaping, a monitor output).
- **Comments as `s.text()`**: one line per sheet saying what the block does and the key
  equation; a top-level line describing the loop. `s.directive()` for `.param`/`.tran`, on
  the top sheet only - `.param` there is global, the subcircuits see it.
- **Rails above, stubs down.** LTspice's default name/value windows of vertical parts
  (`voltage`, `current`, `cap`, `res`, `g`, `e`) sit level with the top pin, so a wire that
  leaves or passes that pin sideways runs straight through the name. Run a horizontal rail
  above the parts and drop a short stub to each top pin; for sources, leave the + pin upward
  first, then turn. (The text check reports every case as "crossed by wire".)
- Big long values (PULSE strings, B expressions) get a `windows={3: (dx, dy, "Left", 2)}`
  placement where they do not cross wires; with R180 the anchor is rotated but the text stays
  upright and left-justified (use negative dx to put it to the right of the symbol).
- Net labels sit on the free side of their point: above a wire that runs through, beyond the
  end of a wire that stops there. Give a label its own wire corner a grid step away from a
  symbol pin, or it lands on the symbol. Port boxes extend away from their wire - keep the
  space behind a port clear of other wires.

## Gotchas learned the hard way

- `LTspice -netlist` **blocks on a warning dialog** (unused port, floating node). `netlist()`
  times out and says so; open the .asc in the GUI to read the warning, fix the cause.
- A pin, label or wire end lying *inside* another wire **is connected** by LTspice even
  without a dot - silent shorts. The linter flags every case.
- Digital A-devices (`Digital\dflop`, `and`, ...): pin order D, -, CLK, PRE, CLR, /Q, Q, com;
  unused inputs and PRE/CLR to ground; set `vhigh=1 vlow=0`. **Give flip-flops in a counter
  or ring a delay (`td=1n`)** - with zero delay a Johnson counter fails with "Time step too
  small ... trouble with instance".
- **Gate symbols put /Q 32 below Q on the same x** (`and`, `or`, ... Q at (32,48), /Q at
  (32,80)), and `dflop` has /Q at (96,96) next to Q at (80,48). A wire leaving Q straight
  down runs through /Q and shorts them - the SAR example first produced only 0000/1111 codes
  this way, and the linter's "pin ... lies inside wire" line was the clue. Leave a gate's Q
  horizontally first (one grid step is enough), then turn.
- Other pin layouts worth knowing: `sw` has NC+ at the *bottom* (-48,80) and NC- at the top
  (-48,32), the opposite of `g`/`e` (P/NC+ at the top); `Digital\inv` has only `in` and
  `_Q`; `sw` rotated R270 is a horizontal series switch with its control pins below. When in
  doubt, `asy_pins("sym")` prints them.
- Backslashes in symbol paths (`Digital\dflop`): build them with `ltsch.BS`, and write the
  generator with the Write tool, not a bash heredoc (heredocs ate `\a` and `\d` here).
- Files are latin-1 with `\n`. Run LTspice from PowerShell or Python `subprocess` with the
  full exe path; from Git Bash `-netlist` silently produced nothing.
- Hierarchical instances become `X§NAME` in the netlist; probe top nets as `v(vc)`, internal
  ones as `v(xvco:ph)`. `.ic` on subcircuit nodes is awkward - prefer `uic` with a defined
  start, or put the `.ic` where the node is.
- Time step: set the max step (`.tran 0 T 0 dt`) to ~1/50 of the fastest edge period.

## Files

- `scripts/ltsch.py` - `Sheet` (`sym`, `wire`, `label`, `port`, `gnd`, `text`, `directive`,
  `frame`, `lint`, `save(lint, text, png)`), `block_symbol`, `netlist`, `simulate`,
  `sim_failed`, `asy_pins`. The LTspice exe is found from `LTSPICE_EXE` or the usual install
  folders.
- `scripts/ltrender.py` - `check_text(asc)` -> (problems, boxes) and `render(asc)` -> PNG;
  works on any .asc (also hand-drawn ones), needs matplotlib. CLI:
  `python ltrender.py a.asc b.asc` writes a.png, b.png and prints the text problems.
- `scripts/rawread.py` - `read_raw(path)` -> `{lowercase name: numpy array}` for binary .raw.
- `examples/pll/make_pll.py` - the reference generator; `python make_pll.py` rebuilds the 6
  sheets, lints, simulates and prints the lock voltage (should be ~1.000 V).
- `examples/sar/make_sar.py` - 4-bit SAR ADC (S/H, comparator, SAR logic with one-hot
  sequencer + gated-clock decision flops, R-2R DAC); checks all 20 conversions of a ramp
  against floor(16*vsh). Shows dense digital wiring: buses with taps, ports at sheet edges.
