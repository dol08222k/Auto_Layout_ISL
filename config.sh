# config.sh -- where the tools and the sky130 open PDK are (sourced by run_cell.sh).
#   KLayout (Python module klayout.db) draws the GDS, magic does DRC + extraction, netgen compares (LVS).
#   setup/install.sh installs the ChipFoundry-flow versions (setup/versions.sh) where this file looks for them.
#   Every value can be set here or overridden from the environment, e.g.
#     PDK_ROOT=/opt/pdk PYTHON=~/venv/bin/python ./run_cell.sh examples/netlist/BUF_X4.sp

# ---- tools (default: setup/tools/bin and setup/.venv from setup/install.sh when present, else found on PATH)
_SETUP=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/setup
TOOLS_DIR=${TOOLS_DIR:-$_SETUP/tools}
_tool() { if [ -x "$TOOLS_DIR/bin/$1" ]; then echo "$TOOLS_DIR/bin/$1"; else command -v "$1"; fi; }
KLAYOUT=${KLAYOUT:-$(_tool klayout)}          # KLayout executable (geometric audit + KLayout pre-check runset)
MAGIC=${MAGIC:-$(_tool magic)}                # magic executable (DRC drc(full), LVS extraction)
NETGEN=${NETGEN:-$(_tool netgen)}             # netgen executable (LVS compare)
[ -x "$_SETUP/.venv/bin/python" ] && PYTHON=${PYTHON:-$_SETUP/.venv/bin/python}   # setup/install.sh python
PYTHON=${PYTHON:-$(command -v python3)}       # Python 3.10+ with ortools, klayout, matplotlib (requirements.txt)

# ---- sky130 open PDK (open_pdks PDK_ROOT, holding sky130A/ and / or sky130B/libs.tech/{magic,netgen,klayout})
SKY130_OPEN_PDK=${SKY130_OPEN_PDK:-${PDK_ROOT:-$HOME/.ciel}}   # default: ciel's PDK root (setup/install.sh pdk)
PDK_VARIANT=${PDK_VARIANT:-}                  # sky130A or sky130B; empty: sky130B if installed, else sky130A

# ---- optional
# OUT_DIR=/path/to/output                      # default: <this folder>/output
# MAGIC_TIMEOUT=3600                           # seconds per magic run (DRC / extraction)
