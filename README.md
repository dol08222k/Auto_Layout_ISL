# Auto_Layout_ISL: sky130 analog cell layout

Auto_Layout_ISL takes a transistor-level SPICE netlist and produces a GDS layout of the cell for the
SkyWater **sky130** open PDK, checked with DRC and LVS on every run. Placement and routing are solved with **CP-SAT** (Google OR-Tools). The GDS is written with
**KLayout**. DRC and LVS run with the open-source tools **magic** and **netgen**. No commercial EDA tool is needed.

Author: HyeonWook Kim, Integrated Systems Lab (ISL), Kookmin University · Version 1.0 (`./run_cell.sh --version`)

<p align="center">
  <img src="docs/BUF_X4.png" height="260" alt="BUF_X4 layout">&nbsp;&nbsp;
  <img src="docs/OTA5T.png" height="260" alt="OTA5T layout">&nbsp;&nbsp;
  <img src="docs/MUX4_TG.png" height="260" alt="MUX4_TG layout">
</p>

## Features

- **Cell structure:**
  - The NMOS devices sit in a P+ guard ring at the bottom; the PMOS devices sit in an nwell with an N+ guard ring on top
    (`pmos_top false` swaps them).
  - The P and N devices of one stage line up.
  - Signals are routed in a channel between the two rings.
  - Power runs on rails across the full cell width (met1, 2 um tall by default); cells given one `cell_height` abut rail to
    rail.
- **Set in one file ([settings](#settings)) or on the command line:** cell height, channel height and maximum width, PMOS
  on top or bottom, the pin metal of inputs, outputs and supplies (met1 to met4), pin widths, depth and sides, rail heights,
  the highest metal of the internal routing (met2 or met3), the signal wire width, cuts per via and the guard-ring width.
- **CP-SAT optimisation:**
  - Placement: device x position, S/D orientation, shared diffusion, and channel tracks with vertical constraints, all in one
    model. The objective is the cell area.
  - Channel routing: an exact dogleg model.
- **Matched pairs, found automatically** (or given with `*.MATCH`, with optional end dummies from `*.DUMMY`). Differential
  pairs, current mirrors and cross-coupled pairs are split into common-centroid units, one finger each, placed A B B A
  (A B B A A B B A, ... for wider devices).
- **1.8 V or 5 V cells.** `nfet_01v8` / `pfet_01v8`, or `nfet_g5v0d10v5` / `pfet_g5v0d10v5` (5 V cells get hvi), with any
  finger count.
- **DRC/LVS check on every run:**
  1. KLayout pre-check (the open_pdks sky130 KLayout runset).
  2. magic DRC with `drc(full)`.
  3. magic extraction + netgen LVS.
  4. Geometric audit: rings closed, rails full width, at least 2 poly contacts per gate.

## Flow

```
netlist (.sp)
   │  planner        stages, signal order, fingers, shared diffusion, pin sides
   ▼
CP-SAT placement + channel tracks ──► CP-SAT channel routing
   │  gen_cell       guard rings, power rails, pins, same-net clean-up
   ▼
drawing list  <cell>.draw     (plain text: CELL / RECT / INST / RING / PIN / LABEL)
   │  KLayout pre-check
   ▼
GDS  (cadauto/gds.py, klayout.db; devices drawn with the sky130_fd_pr geometry)
   │
   ├─► magic DRC              drc(full), sky130A or sky130B tech file
   ├─► magic ext2spice ─► netgen LVS   (<variant>_setup.tcl)
   └─► geometric audit        (KLayout)
```

## Quick start

On a fresh Ubuntu 24.04 (tested under WSL; 22.04 should work the same), from nothing to the first cell:

```bash
sudo apt update
sudo apt install git curl python3-venv build-essential m4 tcsh csh tcl-dev tk-dev libx11-dev libcairo2-dev libglu1-mesa-dev libncurses-dev zlib1g-dev
git clone https://github.com/dol08222k/Auto_Layout_ISL.git && cd Auto_Layout_ISL
setup/install.sh all                      # Python venv, sky130 PDK in ~/.ciel, magic + netgen build, KLayout
./run_cell.sh examples/netlist/BUF_X4.sp
```

The two apt lines install the system packages: `python3-venv` for the Python venv, the rest to build magic and
netgen. `setup/install.sh all` takes a while (PDK download, two builds) and uses `sudo` once, to install the KLayout
package. On other Linux systems install the same packages with the package manager (`setup/install.sh tools` names
what is missing on Debian / Ubuntu); details in [Installation](#installation).

With Docker instead of the native tools (magic, netgen and KLayout from the ChipFoundry-flow image, not tested by the
author yet):

```bash
setup/install.sh pdk docker
./run_cell.sh examples/netlist/BUF_X4.sp --docker
```

`config.sh` finds `klayout`, `magic`, `netgen` and `python3` on `PATH` (the tools in `setup/tools/` and the Python of
`setup/.venv/` first, when present), and takes the PDK from `$PDK_ROOT`, default `~/.ciel` where `setup/install.sh pdk`
puts it. Set `PDK_ROOT` only for a PDK installed elsewhere; it is the folder that holds `sky130A/` and / or `sky130B/`,
not one of them (`export PDK_ROOT=/opt/pdk`, not `/opt/pdk/sky130A`). `PDK_VARIANT`
selects `sky130A` or `sky130B`; without it, sky130B is used when installed, else sky130A. Any value can be set there or
overridden from the environment:

```bash
PYTHON=~/venv/bin/python MAGIC=/opt/magic/bin/magic ./run_cell.sh examples/netlist/OTA5T.sp
PDK_VARIANT=sky130A ./run_cell.sh examples/netlist/BUF_X4.sp
```

At the end, `run_cell.sh` prints a summary:

```
KLayout pre-check: 0 violations []
GDS (KLayout) .../BUF_X4__plain.gds: bbox (0.0, 0.0, 7.66, 15.84), ...
MAGIC DRC (sky130B drc(full)): 0 []
LVS (magic extraction + netgen): MATCH
AUDIT size 7.66 x 15.84 um | gates 4 | ...
```

## Requirements

| Tool | Tested version | Used for |
|---|---|---|
| Python | 3.11, 3.12 (3.10+) | the generator |
| [OR-Tools](https://developers.google.com/optimization) | 9.15 | CP-SAT models |
| [KLayout](https://www.klayout.de) (app + Python module) | 0.29 to 0.30 | GDS writing, pre-check, audit |
| [magic](http://opencircuitdesign.com/magic/) | 8.3 | DRC, extraction |
| [netgen](http://opencircuitdesign.com/netgen/) | 1.5 | LVS |
| [sky130 open PDK](https://github.com/RTimothyEdwards/open_pdks) | sky130A, sky130B | `libs.tech/{magic,netgen,klayout}` |

```bash
setup/install.sh python                # venv setup/.venv with requirements.txt (ortools, klayout, matplotlib)
```

## Installation

magic, netgen, the KLayout application and the sky130 PDK are not part of this repository. `setup/install.sh` gets them
in the versions of the [ChipFoundry](https://github.com/chipfoundry/cf-cli) flow, pinned in
[`setup/versions.sh`](setup/versions.sh) (read from cf-cli `versions.json` on 2026-12-08):

| Item | Version | Where it comes from |
|---|---|---|
| sky130 PDK (sky130A, sky130B) | open_pdks `3e0e31dc` | [ciel](https://github.com/fossi-foundation/ciel), ChipFoundry release mirror (as `cf setup`) |
| Docker image with magic, netgen, KLayout | `ghcr.io/librelane/librelane:2.4.6` | LibreLane 2.4.6 = ChipFoundry `openlane-2` tag CI2511 |
| magic | 8.3.489 (`0c36365`) | tool versions of that image |
| netgen | 1.5.278 | 〃 |
| KLayout | 0.29.4 | 〃 |

```bash
setup/install.sh python       # Python venv setup/.venv with requirements.txt (pdk and tools create it when missing)
setup/install.sh pdk          # sky130A + sky130B with ciel into $PDK_ROOT (default ~/.ciel)
setup/install.sh tools        # magic + netgen built from source into setup/tools/, KLayout module + application 0.29.4
setup/install.sh docker       # or: pull the Docker image and run with ./run_cell.sh <netlist> --docker
setup/install.sh all --dry-run   # print the commands only
```

Copied without git (zip download, drag and drop), the scripts may lose their execute bit and stop with
`Permission denied`: run `chmod +x run_cell.sh setup/install.sh`, or start them with `bash`.

- **Python (`python`)**: the venv comes from the system `python3` (3.10+); Debian / Ubuntu need `python3-venv` for it
  (`sudo apt update && sudo apt install python3-venv`). `config.sh` uses `setup/.venv/bin/python` when it exists. `PYTHON=/path/to/python`
  makes `setup/install.sh` install into that Python instead.
- **Native (`tools`)**: building magic and netgen needs a C compiler, make, m4, csh / tcsh, git and the Tcl/Tk, X11,
  cairo, OpenGL, ncurses and zlib headers (Debian / Ubuntu: `sudo apt update && sudo apt install build-essential m4 tcsh
  csh git tcl-dev tk-dev libx11-dev libcairo2-dev libglu1-mesa-dev libncurses-dev zlib1g-dev`; on Debian / Ubuntu
  `setup/install.sh tools` checks them first and prints the packages still missing). The KLayout Python module and application come
  in 0.29.4, or, where 0.29.4 has no build (Python 3.12, Ubuntu 24.04), the newest 0.29 release (0.29.12). The application
  is the klayout.org package of the system (Ubuntu deb, CentOS / Rocky rpm, installed with `sudo apt` / `sudo dnf`); a
  `klayout` already on `PATH` is left as is, and other systems get the [klayout.de/build.html](https://www.klayout.de/build.html)
  link. `config.sh` uses `setup/tools/bin/{magic,netgen}` when they
  exist, else the tools on `PATH`.
- **Docker (`--docker`)**: `run_cell.sh` runs itself inside the image, with the repository and `$PDK_ROOT` mounted at
  their host paths. OR-Tools is not in the image; the first run creates `setup/.venv-docker/` (the image's Python plus
  `ortools` from pip) and reuses it. The Docker path has not been tested by the author yet.
- Any installation of the tools and the PDK works; these are the versions the ChipFoundry flow uses.

## Input netlist

One file per cell: `<CELL>.sp` must contain `.SUBCKT <CELL>`.

```spice
.SUBCKT OTA5T inp inn vbn out VDD VSS
*.PININFO inp:I inn:I vbn:I out:O VDD:B VSS:B
*.DUMMY MN1 MN2 MDN1 MDN2
*.DUMMY MP3 MP4 MDP1 MDP2
MN1 x inp tail VSS nfet_01v8 W=16u L=1u M=1
MN2 out inn tail VSS nfet_01v8 W=16u L=1u M=1
MP3 x x VDD VDD pfet_01v8 W=16u L=1u M=1
MP4 out x VDD VDD pfet_01v8 W=16u L=1u M=1
MN5 tail vbn VSS VSS nfet_01v8 W=16u L=1u M=1
MDN1 VSS VSS VSS VSS nfet_01v8 W=4u L=1u M=1
MDN2 VSS VSS VSS VSS nfet_01v8 W=4u L=1u M=1
MDP1 VDD VDD VDD VDD pfet_01v8 W=4u L=1u M=1
MDP2 VDD VDD VDD VDD pfet_01v8 W=4u L=1u M=1
.ENDS
```

- **`*.PININFO`** gives the port directions: `I` (input), `O` (output) or `B` (bidirectional). A port without it is classified
  automatically:
  - a net that reaches a device body becomes `B`;
  - a net that only reaches gates becomes an input;
  - anything else becomes an output.
- **Supplies:** a `B` port that is a device body is a supply. The PMOS body net gets the top ring and rail, the NMOS body net the
  bottom ring and rail. A `B` port that is not a body is a signal pin and goes to the right edge like an output.
- **Inputs and outputs:** inputs get pins on the left edge and outputs on the right. Use `--pin NAME:L|R|LR` to change this.
- **Matched pairs:** two devices with the same model, W, L and body are matched automatically when they form
  - a differential pair: the same source on a tail node that a device outside the pair feeds from a rail, different gates
    and drains (MN1 / MN2 above);
  - a current mirror: the same gate and source, one of them diode-connected (MP3 / MP4 above);
  - a cross-coupled pair: each gate on the other's drain.

  Each device is split into as many W / n units as the fingers W takes at `fwmax` (even, at least 2; one finger per unit) and
  the units stand in one row as A B B A repeated: W 4u gives A B B A, W 16u gives A B B A A B B A, W 24u gives A B B A A B B A A B B A, with equal centroids
  and mirrored source / drain orientation. A device joins at most one pair; three or more equal candidates are left alone.
  Comment lines inside the `.SUBCKT` change the choice:
  - `*.MATCH MN1 MN2` matches that pair whatever its topology (the same model, W, L and body; one line per pair);
    its devices leave the automatic search;
  - `*.NOMATCH` turns the automatic search off, so only the `*.MATCH` pairs are matched;
  - `*.DUMMY MN1 MN2 MD1 MD2` puts the dummy transistors MD1 and MD2 at the left and right ends of the matched pair
    MN1 / MN2, next to its units. Write the dummies in the netlist like any device, with their terminals tied as you want
    them (e.g. `MD1 VSS VSS VSS VSS nfet_01v8 W=4u L=1u`). Each is one unit of the pair: the same model, L and body, and W
    equal to the unit width (W of MN1 / the unit count), one finger.

  The run prints the pairs and how each was found: `matched (common centroid): N1 / N2 ABBAABBA (differential pair)`.
- **Sizes and fingers:** `M=` multiplies W. Fingers are chosen from the maximum finger width (`fwmax`, default 5 um) unless
  `--dev` sets them.
- **Device types:** all devices of a cell are 1.8 V, or all are 5 V.
- **Sub-cells:** the netlist may call other subcircuits (`X1 a y VDD VSS INV`). Their transistors are pulled into this cell and
  laid out flat; the layout has no hierarchy. Each called subcircuit must be in its own file `<MASTER>.sp` (here `INV.sp`) in
  the same folder as the input netlist.

## Options

```
./run_cell.sh <netlist.sp> [options]       ./run_cell.sh --help lists them all, ./run_cell.sh --version prints the version
  --variant NAME               output folder / layout cell suffix (default: plain)
  --dev MN1:w=4,l=1,nf=2       override W / L / finger count of a device
  --keep                       keep the magic extraction files of a passing cell
  --settings FILE              your settings file (= CELLGEN_SETTINGS): only its keys, over the defaults
  --docker                     run inside the LibreLane image (see Installation)
  every settings.json key, as --key-name VALUE (table below), e.g.
  --cell-height 20  --fwmax 5  --route-layer met3  --via-cuts 3  --pin-layer inputs:met3  --pin out:LR  --workers 8
```

### Settings

Every default of the generator is in [`src/CELL_GEN/settings.json`](src/CELL_GEN/settings.json); its `_help` block at the
top explains each key, in the order of the values below it (keys starting with `_` are not read; `//` comments are allowed
too). Each key is also a command-line option that changes it for one run. Priority: command line, then environment
variables, then the settings file. Entries marked "per cell" also take the form `{"CELL": value}` in the file (the cells
listed get the value, the others the default); an option applies to the cell being run.

| Setting | Default | Option | What it sets |
|---|---|---|---|
| `cell_height` | 0 = as low as possible | `--cell-height UM` | per cell: bottom rail edge to top rail edge, the height cells abut at. The channel grows to reach it; below the minimum the run stops and names the minimum. Wins over `channel_height`. |
| `channel_height` | 0 = what the tracks need | `--channel-height UM` | per cell: routing channel between the NMOS and PMOS guard rings |
| `channel_align` | `centre` | `--channel-align centre\|low` | per cell: trunks in a taller channel, `centre` or `low` |
| `max_width` | 0 = none | `--max-width UM` | per cell: upper limit of the cell width |
| `pmos_top` | `true` | `--pmos-top true\|false` | per cell: PMOS ring and supply rail on top, NMOS and ground below (`false`: the reverse) |
| `guard_ring_width` | 0.6 um | `--guard-ring-width UM` | guard-ring strip width (>= 0.6 um) |
| `fwmax` | 5 um | `--fwmax UM` | max finger width |
| `route_layer` | `auto` | `--route-layer met2\|met3\|auto` | channel trunk metal. Device-level wiring is li1 and the vertical stubs are met1 in every mode. `met2`: internal routing stays on met1 / met2. `met3`: trunks always on met3. `auto`: met3 only when the longest trunk is longer than `m3_trunk_min_len`. |
| `m3_trunk_min_len` | 20 um | `--m3-trunk-min-len UM` | per cell: the trunk length of `route_layer auto` |
| `route_width` | 0.28 um | `--route-width UM` | signal wire width (trunks, edge pins), at least 0.14 um (met2 minimum) |
| `via_cuts` | 2 | `--via-cuts N` | cuts per via level, 1 to 4, in one column (a 1-cut pad grows to the metal's minimum area) |
| `pin_layer` | inputs / outputs met2, power met1 | `--pin-layer KEY:LAYER` | pin metal, met1 .. met4 (signal pins also `auto` = the trunk metal). A signal pin metal other than the trunk metal runs straight in from the edge to the net's first junction when nothing is in the way, else as far as it can; a via stack joins it to the trunk there. Supply rails: met1 is the ring's own metal; a higher rail is landed from the ring met1 through via arrays of every level. |
| `pin_width` | power 2 um | `--pin-width KEY:UM` | signal pins: pin and trunk width (>= `route_width`); power: rail height (>= `guard_ring_width`; a taller rail grows the cell outwards) |
| `pin_depth` | 0.4 um | `--pin-depth UM` | how far an edge pin reaches into the cell |
| `pin_side` | inputs left, outputs right | `--pin NAME:L\|R\|LR`, `--out-left` | per cell: `{"CELL": {"pin": "L" \| "R" \| "LR"}}` |
| `solver` | `place_time` 300 s, `route_time` 240 s, `workers` 1 | `--place-time S`, `--route-time S`, `--workers N` | CP-SAT time limits and threads; more workers usually find a smaller placement in the same time |
| `place_seq` | none | `--place-seq DEV,DEV,...` | per cell: placement by hand, a fixed left-to-right device order (one list per option) |
| `place_dogleg` | none | `--place-dogleg` | cells placed without vertical constraints (the channel router resolves them with doglegs) |

`KEY` of `pin_layer` / `pin_width` is `inputs`, `outputs`, `power` or a pin name; a pin name wins over its group.
`--pin-layer`, `--pin-width`, `--pin` and `--place-seq` can be given several times.

```bash
./run_cell.sh examples/netlist/OTA5T.sp --route-layer met2 --pin-layer inputs:met3 --pin-layer power:met4 --pin-width power:2.0
```

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `PDK_VARIANT` | sky130B if installed, else sky130A | PDK variant (`sky130A` or `sky130B`) |
| `OUT_DIR` | `./output` | where results go |
| `CELLGEN_SETTINGS` | none | your settings file: the keys it gives replace those of `src/CELL_GEN/settings.json` |
| `ILP_PLACE_T`, `ILP_CHAN_T`, `ILP_CORES` | from `solver` | placement / routing time limit (s), CP-SAT threads (`--place-time`, `--route-time`, `--workers` win) |
| `ILP_DET` | – | `1`: one worker with a fixed seed. Runs are reproducible unless a time limit is hit. |
| `FIRST_PTOP` | from `pmos_top` | `1`: PMOS on top, NMOS below; `0`: the reverse (`--pmos-top` wins) |
| `MAGIC_TIMEOUT` | 3600 | seconds per magic run |

DRC rule values live only in
[`src/CELL_GEN/ilp/rules_sky130.json`](src/CELL_GEN/ilp/rules_sky130.json), which holds every SkyWater periphery rule
(value, unit, flags, description) under its official name. [`src/CELL_GEN/pdk.py`](src/CELL_GEN/pdk.py) maps each rule the
generator uses to that name and reads the value from the file; it also holds the layout style, device geometry and GDS layers.

## Outputs

`output/<CELL>/plain/`:

| File | Content |
|---|---|
| `<CELL>__plain.gds` | the layout |
| `<CELL>__plain.sp` | LVS source netlist (devices as drawn: units, fingers) |
| `<CELL>__plain.draw` | drawing list (plain text, one shape / device / ring / pin per line) |
| `flow.txt` | log: plan, placement, channel, pre-check, DRC, LVS, audit |
| `magic/`, `lvs/`, `pre/` | DRC report, extraction + netgen report, KLayout pre-check |
| `work/` | engine work folder |

Quick pictures:

```bash
klayout -b -r src/CELL_GEN/render.py -rd gds=output/BUF_X4/plain/BUF_X4__plain.gds -rd png=BUF_X4.png
setup/.venv/bin/python src/CELL_GEN/render_pins.py <out_dir> output/BUF_X4/plain/BUF_X4__plain.gds     # pins + edge check
```

## Repository layout

```
run_cell.sh              entry point (checks config.sh, sets the environment, runs flow.py; --docker: inside the image)
config.sh                tool and PDK paths
VERSION                  release number (1.0)
setup/install.sh         PDK / tool installation in the ChipFoundry-flow versions
setup/versions.sh        those versions (PDK commit, magic / netgen / KLayout, Docker image)
LICENSE, NOTICE          Apache 2.0; third-party file notice
examples/netlist/        example cells
src/CELL_GEN/
  flow.py                the flow: plan + layout -> pre-check -> GDS -> DRC / LVS / audit
  gen_cell.py            layout engine (placement, channel routing, guard rings, rails, pins)
  pdk.py                 every layout number: rule-name map (values from ilp/rules_sky130.json), layout style,
                         device geometry, GDS layers
  prim.py, clean.py      drawing primitives, same-net metal clean-up
  geo_audit.py           KLayout audit of the finished GDS
  render.py, render_pins.py   pictures
  settings.json          generator defaults, per-cell overrides
  ilp/                   CP-SAT models (place.py, channel.py), rules_sky130.json (SkyWater periphery rules),
                         snap.py (reproducibility check)
src/cadauto/
  planner.py             netlist -> floorplan, runs the layout engine
  gds.py                 drawing list -> GDS (KLayout)
  verify.py              magic DRC, magic + netgen LVS, KLayout pre-check, audit
```

## Limitations

- Only MOSFETs. Resistors, capacitors and other passives are not drawn.
- One cell at a time: one NMOS group and one PMOS group with one routing channel. Larger designs are built by placing cells side
  by side; there is no hierarchy or chip assembly.
- 1.8 V and 5 V devices cannot be mixed in one cell.
- The CP-SAT solves are time-limited. Larger cells (about 16 devices or more) can give a different, equally valid placement on
  each run.

## License

Copyright 2026 HyeonWook Kim, Integrated Systems Lab (ISL), Kookmin University.
Licensed under the [Apache License 2.0](LICENSE) (see also [NOTICE](NOTICE)).

## Acknowledgements and licenses of third-party material

**PDK data the code is based on** (no PDK files are copied)

| What | Source | License |
|---|---|---|
| Rule table `ilp/rules_sky130.json` (rule names, values and descriptions copied from the documentation) | [SkyWater SKY130 periphery rules](https://skywater-pdk.readthedocs.io/en/main/rules/periphery.html) | Apache 2.0 |
| MOSFET and guard-ring geometry (values in `pdk.py` `PCELL`, drawn by `cadauto/gds.py`) | `sky130_fd_pr` devices of the [SkyWater SKY130 PDK](https://github.com/google/skywater-pdk) | Apache 2.0 |

**Tools and data used at run time** (installed by the user, not part of this repository)

| Tool | Author / project | License |
|---|---|---|
| [SkyWater SKY130 PDK](https://github.com/google/skywater-pdk) | SkyWater Technology, Google | Apache 2.0 |
| [open_pdks](https://github.com/RTimothyEdwards/open_pdks) (magic tech file, netgen setup, KLayout runset of sky130A / sky130B) | R. Timothy Edwards / efabless | Apache 2.0 |
| [KLayout](https://www.klayout.de) (application and `klayout` Python module) | Matthias Köfferlein | GNU GPL v2 or later ([klayout.de/license](https://www.klayout.de/license.html)) |
| [magic](https://github.com/RTimothyEdwards/magic) | Regents of the University of California; maintained by R. Timothy Edwards | BSD-style permissive license (Copyright 1985, 1990 Regents of the University of California) |
| [netgen](https://github.com/RTimothyEdwards/netgen) | R. Timothy Edwards | GNU GPL v1 (`Copying` file of the repository) |
| [OR-Tools](https://github.com/google/or-tools) (CP-SAT) | Google | Apache 2.0 |
| [ciel](https://github.com/fossi-foundation/ciel) (PDK download, `setup/install.sh pdk`) | FOSSi Foundation | Apache 2.0 |
| [LibreLane](https://github.com/librelane/librelane) Docker image (`--docker` only) | LibreLane contributors | Apache 2.0 (the tools inside keep their own licenses) |
| [matplotlib](https://matplotlib.org) (`render_pins.py` only) | Matplotlib Development Team | Matplotlib license (PSF-based, BSD-compatible) |

The tools are called as separate programs or imported as Python modules; none of their source code is copied into this
repository.

**Reference Papers** (no source code taken)

The placement model (x / flip variables, pairwise diffusion-sharing selectors) follows [1] and the LibreCell generator [2]. The
channel router uses the dogleg segment model of [3], solved exactly with CP-SAT.

[1] C.-K. Cheng, A. B. Kahng, B. Lin, Y. Wang, and D. Yoon, "An extended study of gear-ratio-aware standard cell layout generation
    for DTCO exploration," arXiv:2603.13665, 2026. [Online]. Available: https://arxiv.org/abs/2603.13665
    (code: https://github.com/ABKGroup/CPCellUCSD)

[2] T. Kramer, "LibreCell: an open-source standard cell generator." [Online]. Available: https://codeberg.org/librecell

[3] D. N. Deutsch, "A 'dogleg' channel router," in *Proc. 13th Design Automation Conf. (DAC)*, San Francisco, CA, USA, 1976,
    pp. 425–433, doi: 10.1145/800146.804843.
