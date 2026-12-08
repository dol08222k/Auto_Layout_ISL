#!/bin/bash
# run_cell.sh <netlist.sp> [flow.py options] -- generate the layout of one analog cell from its transistor netlist.
#   The cell name = the file name (X.sp must contain .SUBCKT X).  Tool / PDK paths: config.sh.  Outputs: $OUT_DIR (default ./output):
#     output/<cell>/<variant>/ (default plain)   GDS, LVS source .sp, drawing list <cell>__<variant>.draw, flow.txt, magic/ (DRC), lvs/ (extraction + netgen), pre/
#   steps: netlist -> plan -> CP-SAT placement + channel routing -> KLayout pre-check -> KLayout drawing (GDS)
#          -> magic DRC (drc(full)) -> magic extraction + netgen LVS (PDK setup) -> geometric audit
#   PDK variant: PDK_VARIANT=sky130A | sky130B (config.sh; default sky130B if installed, else sky130A)
#   exit code: 0 = DRC 0 + LVS MATCH, 2 = DRC errors or LVS mismatch, other = the flow stopped
#   --docker: run inside the LibreLane image of the ChipFoundry flow (setup/versions.sh; setup/install.sh docker pulls it):
#             magic, netgen and KLayout from the image, the PDK from $PDK_ROOT on the host, OR-Tools in setup/.venv-docker
#   flow.py options: --variant NAME, --dev DEV:w=..,l=..,nf=.., --keep (keep work files), --settings FILE, and every
#                    settings.json key as --key-name VALUE (--fwmax 5, --route-layer met3, --pin-layer inputs:met3, ...);
#                    the command line wins over the environment and the settings file.  ./run_cell.sh --help lists them all.
set -u
R=$(cd "$(dirname "$0")" && pwd)
case "${1:-}" in -h|--help) cd "$R/src/CELL_GEN" && CELLGEN_PROG=run_cell.sh exec "${PYTHON:-python3}" flow.py --help ;;
                 --version) echo "Auto_Layout_ISL $(cat "$R/VERSION")"; exit 0 ;; esac
SP=${1:?usage: run_cell.sh <netlist.sp> [flow.py options]}; shift
[ -f "$SP" ] || { echo "netlist $SP not found"; exit 1; }
SP=$(cd "$(dirname "$SP")" && pwd)/$(basename "$SP"); CELL=$(basename "$SP" .sp)
grep -qi "^\.SUBCKT *$CELL\b" "$SP" || { echo "$SP: no .SUBCKT $CELL (the file name must be the cell name)"; exit 1; }
A=()                                         # --settings FILE relative to where run_cell.sh is called (flow.py runs in src/CELL_GEN)
while [ $# -gt 0 ]; do
    case $1 in
        --settings) f=${2:-}; case $f in /*|'') ;; *) f=$PWD/$f ;; esac; A+=("$1" "$f"); shift; [ $# -gt 0 ] && shift ;;
        --settings=*) f=${1#--settings=}; case $f in /*) ;; *) f=$PWD/$f ;; esac; A+=("--settings=$f"); shift ;;
        *) A+=("$1"); shift ;;
    esac
done
set -- ${A[@]+"${A[@]}"}
source "$R/config.sh"
# ---- --docker: the same run inside the ChipFoundry-flow image (repository and PDK mounted at their host paths)
DOCKER=0; ARGS=()
for a in "$@"; do if [ "$a" = --docker ]; then DOCKER=1; else ARGS+=("$a"); fi; done
set -- ${ARGS[@]+"${ARGS[@]}"}
if [ $DOCKER = 1 ]; then
    source "$R/setup/versions.sh"
    command -v docker > /dev/null || { echo "docker not found"; exit 1; }
    [ -d "$SKY130_OPEN_PDK" ] || { echo "PDK $SKY130_OPEN_PDK not found (setup/install.sh pdk)"; exit 1; }
    case $SP in "$R"/*) ;; *) echo "--docker: the netlist must be inside $R (mounted into the container)"; exit 1;; esac
    PDK=$(cd "$SKY130_OPEN_PDK" && pwd -P)
    exec docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$R:$R" -v "$PDK:$PDK" -w "$R" \
        -e PDK_ROOT="$PDK" -e PDK_VARIANT="$PDK_VARIANT" -e TOOLS_DIR=/nonexistent -e OUT_DIR="${OUT_DIR:-}" \
        "$LIBRELANE_IMAGE" bash -c '
V=$PWD/setup/.venv-docker
if [ ! -x "$V/bin/python" ]; then
    python3 -m venv --system-site-packages "$V" && "$V/bin/python" -m pip install -q ortools || exit 1
fi
PYTHON=$V/bin/python bash ./run_cell.sh "$@"' run_cell "$SP" "$@"
fi
OUT=${OUT_DIR:-$R/output}
# ---- check every path of config.sh
bad=0
need() { [ -n "$2" ] && [ -e "$2" ] || { echo "config.sh: $1 -> ${2:-(not on PATH)} not found"; bad=1; }; }
need KLAYOUT "$KLAYOUT"; need MAGIC "$MAGIC"; need NETGEN "$NETGEN"; need PYTHON "$PYTHON"
if [ $bad = 1 ]; then
    echo "   setup/install.sh tools installs them (magic + netgen into setup/tools/bin, KLayout from the klayout.org package)"
    echo "   or use all three from the Docker image: setup/install.sh docker, then ./run_cell.sh <netlist> --docker"
fi
if [ -z "$PDK_VARIANT" ]; then
    if [ -d "$SKY130_OPEN_PDK/sky130B" ]; then PDK_VARIANT=sky130B; else PDK_VARIANT=sky130A; fi
fi
case $PDK_VARIANT in sky130A|sky130B) ;; *) echo "config.sh: PDK_VARIANT $PDK_VARIANT (sky130A or sky130B)"; bad=1;; esac
V=$PDK_VARIANT
need SKY130_OPEN_PDK "$SKY130_OPEN_PDK/$V/libs.tech/magic/$V.magicrc"
need SKY130_OPEN_PDK "$SKY130_OPEN_PDK/$V/libs.tech/netgen/${V}_setup.tcl"
need SKY130_OPEN_PDK "$SKY130_OPEN_PDK/$V/libs.tech/klayout/drc/$V.lydrc"
"$PYTHON" -c "import ortools, klayout.db" 2> /dev/null || { echo "PYTHON $PYTHON: ortools / klayout modules missing (setup/install.sh python)"; bad=1; }
[ $bad = 0 ] || exit 1
# ---- environment for the flow
export PATH=$(dirname "$KLAYOUT"):$(dirname "$MAGIC"):$(dirname "$NETGEN"):$PATH
export MAGIC NETGEN SKY130_OPEN_PDK PDK_VARIANT CELLGEN_OUT=$OUT ILP_SUBD=$(dirname "$SP")
[ -n "${MAGIC_TIMEOUT:-}" ] && export MAGIC_TIMEOUT
if [ -n "${FIRST_PTOP:-}" ]; then export CELLGEN_FIRST_PTOP=$FIRST_PTOP; fi   # FIRST_PTOP=0 / 1 over settings.json pmos_top
mkdir -p "$OUT"
VAR=plain; prev=
for a in "$@"; do [ "$prev" = --variant ] && VAR=$a; prev=$a; done
cd "$R/src/CELL_GEN" && "$PYTHON" flow.py "$CELL" "$@"
rc=$?
W=$OUT/$CELL/$VAR
echo "== $CELL: outputs in $W"
[ $rc = 0 ] || { echo "flow.py failed (exit $rc)"; exit $rc; }
grep -E "^(KLayout pre-check|GDS|MAGIC|LVS|AUDIT)" "$W/flow.txt" 2> /dev/null
grep -q "^MAGIC DRC (sky130[AB] drc(full)): 0 " "$W/flow.txt" && grep -q "^LVS (magic extraction + netgen): MATCH$" "$W/flow.txt" || exit 2
