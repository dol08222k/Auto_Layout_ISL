#!/bin/bash
# setup/install.sh -- download the sky130 PDK and the tools in the versions of the ChipFoundry flow (setup/versions.sh).
#   setup/install.sh python   Python venv setup/.venv with requirements.txt (config.sh uses it when present)
#   setup/install.sh pdk      sky130A + sky130B with ciel (ChipFoundry release mirror) into $PDK_ROOT (default ~/.ciel)
#   setup/install.sh tools    magic + netgen built from source into setup/tools (TOOLS_DIR), KLayout Python module pinned
#   setup/install.sh docker   pull the LibreLane Docker image (magic, netgen, KLayout inside); then run_cell.sh --docker
#   setup/install.sh all      python + pdk + tools
#   --dry-run                 print the commands, run nothing
# pdk and tools create the venv first when it is missing. With PYTHON=/path/to/python set, that Python is used instead.
# tools also installs the KLayout application (pre-check runset, audit) from the klayout.org package of the system
# (Ubuntu deb, CentOS / Rocky rpm; sudo apt / dnf), unless a klayout is already there. Elsewhere: klayout.de/build.html.
set -u
S=$(cd "$(dirname "$0")" && pwd)
source "$S/versions.sh"
R=$(dirname "$S")
VENV=$S/.venv
OWN_PY=${PYTHON:-}                         # a Python chosen by the user: used as is, no venv
PYTHON=${OWN_PY:-$VENV/bin/python}
PDK_ROOT=${PDK_ROOT:-$HOME/.ciel}
TOOLS_DIR=${TOOLS_DIR:-$S/tools}
JOBS=${JOBS:-4}
DRY=0; WHAT=()
for a in "$@"; do
    case $a in
        --dry-run) DRY=1;;
        python|pdk|tools|docker|all) WHAT+=("$a");;
        *) echo "usage: setup/install.sh python|pdk|tools|docker|all [--dry-run]"; exit 1;;
    esac
done
[ ${#WHAT[@]} -gt 0 ] || { echo "usage: setup/install.sh python|pdk|tools|docker|all [--dry-run]"; exit 1; }

run() { echo "+ $*"; [ $DRY = 1 ] || "$@" || { echo "failed: $*"; exit 1; }; }

want() { for w in "${WHAT[@]}"; do [ "$w" = "$1" ] || [ "$w" = all -a "$1" != docker ] && return 0; done; return 1; }

# Python environment: setup/.venv (system Pythons of recent distributions refuse pip installs, PEP 668)
PY_DONE=0
need_python() {
    [ $PY_DONE = 1 ] && return; PY_DONE=1
    if [ -n "$OWN_PY" ]; then echo "== Python $OWN_PY (PYTHON set, no venv)"; return; fi
    echo "== Python venv $VENV"
    if [ ! -x "$VENV/bin/python" ]; then
        SYS=$(command -v python3) || { echo "python3 not found (3.10 or newer needed)"; exit 1; }
        "$SYS" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "$SYS is older than 3.10"; exit 1; }
        echo "+ $SYS -m venv $VENV"
        if [ $DRY = 0 ] && ! "$SYS" -m venv "$VENV"; then
            rm -rf "$VENV"
            echo "failed: $SYS -m venv $VENV"
            echo "   python3 has no venv / ensurepip module; Debian / Ubuntu: sudo apt update && sudo apt install python3-venv"
            exit 1
        fi
    fi
    run "$PYTHON" -m pip install --upgrade pip
    run "$PYTHON" -m pip install -r "$R/requirements.txt"
}

want python && need_python

# KLayout application from the klayout.org package for this system: $KLAYOUT_VER, else the version of the Python module
klayout_app() {
    local have="" dir="" ext="" inst="" mod v f url major
    if command -v klayout > /dev/null; then
        have=$(dpkg-query -W -f='${Version}' klayout 2> /dev/null || rpm -q --qf '%{VERSION}' klayout 2> /dev/null || true)
        echo "   $(command -v klayout) already there ${have:+(package $have)}; left as is"; return
    fi
    [ -r /etc/os-release ] && . /etc/os-release
    major=${VERSION_ID:-0}; major=${major%%.*}
    case ${ID:-} in
        ubuntu) dir=Ubuntu-$major; ext=deb; inst="sudo apt install -y";;
        rocky|rhel|almalinux|centos)
            case $major in 7) dir=CentOS_7;; 8) dir=CentOS_8;; 9) dir=RockyLinux_9;; esac
            ext=rpm; inst="sudo dnf install -y"; [ "$major" = 7 ] && inst="sudo yum install -y";;
    esac
    if [ -z "$dir" ]; then
        echo "   no klayout.org package rule for ${PRETTY_NAME:-this system}: install KLayout $KLAYOUT_VER from https://www.klayout.de/build.html"
        return
    fi
    command -v curl > /dev/null || { echo "   curl not found: install curl, or KLayout from https://www.klayout.de/build.html"; return; }
    mod=$("$PYTHON" -c 'import importlib.metadata as m; print(m.version("klayout"))' 2> /dev/null || true)
    for v in $KLAYOUT_VER $mod; do
        if [ $ext = deb ]; then f=klayout_${v}-1_amd64.deb; else f=klayout-${v}-0.x86_64.rpm; fi
        url=https://www.klayout.org/downloads/$dir/$f
        if curl -sfIL -o /dev/null "$url"; then
            run curl -fL -o "$SRC/$f" "$url"
            run $inst "$SRC/$f"
            return
        fi
        echo "   no KLayout $v package for $dir"
    done
    echo "   install KLayout from https://www.klayout.de/build.html (the $KLAYOUT_VER series if possible)"
}

if want pdk; then
    echo "== sky130 PDK: open_pdks $OPEN_PDKS_COMMIT -> $PDK_ROOT"
    need_python
    run "$PYTHON" -m pip install --upgrade ciel
    run env CIEL_DATA_SOURCE="$CIEL_DATA_SOURCE" "$PYTHON" -m ciel enable --pdk-root "$PDK_ROOT" --pdk-family sky130 "$OPEN_PDKS_COMMIT"
    if [ "$PDK_ROOT" = "$HOME/.ciel" ]; then
        echo "   run_cell.sh finds it there (config.sh default); PDK_VARIANT=sky130A or sky130B picks one (default sky130B)"
    else
        echo "   then: export PDK_ROOT=$PDK_ROOT   (the folder holding sky130A/ and sky130B/)"
    fi
fi

if want tools; then
    echo "== magic $MAGIC_REV + netgen $NETGEN_REV -> $TOOLS_DIR"
    # build needs: C compiler, make, m4, csh / tcsh, git and the Tcl/Tk, X11, cairo, OpenGL, ncurses, zlib headers
    DEB_PKGS="build-essential m4 tcsh csh git tcl-dev tk-dev libx11-dev libcairo2-dev libglu1-mesa-dev libncurses-dev zlib1g-dev"
    if command -v dpkg-query > /dev/null; then
        miss=(); for p in $DEB_PKGS; do
            dpkg-query -W -f='${Status}' "$p" 2> /dev/null | grep -q 'ok installed' || miss+=("$p"); done
        hint="sudo apt update && sudo apt install ${miss[*]:-}"
    else
        miss=(); for c in cc make m4 git; do command -v $c > /dev/null || miss+=("$c"); done
        command -v csh > /dev/null || command -v tcsh > /dev/null || miss+=(csh)
        hint="install them with your package manager, plus the Tcl/Tk, X11, cairo, OpenGL, ncurses and zlib development headers"
    fi
    if [ ${#miss[@]} -gt 0 ]; then
        echo "   missing build packages: ${miss[*]}"
        echo "   $hint"
        [ $DRY = 1 ] || exit 1
    fi
    SRC=$TOOLS_DIR/src
    run mkdir -p "$SRC"
    for t in magic netgen; do
        rev=$MAGIC_REV; [ $t = netgen ] && rev=$NETGEN_REV
        if [ ! -d "$SRC/$t/.git" ]; then
            run git clone https://github.com/RTimothyEdwards/$t "$SRC/$t"
        elif [ -x "$TOOLS_DIR/bin/$t" ] && [ "$(git -C "$SRC/$t" rev-parse HEAD 2> /dev/null)" = \
                "$(git -C "$SRC/$t" rev-parse -q --verify "$rev^{commit}" 2> /dev/null)" ]; then
            echo "   $t $rev already built in $TOOLS_DIR/bin"; continue
        fi
        run git -C "$SRC/$t" fetch --tags
        run git -C "$SRC/$t" checkout -q "$rev"
        run bash -c "cd '$SRC/$t' && ./configure --prefix='$TOOLS_DIR' && make -j$JOBS && make install"
    done
    echo "== KLayout Python module $KLAYOUT_VER"
    need_python
    echo "+ $PYTHON -m pip install klayout==$KLAYOUT_VER"
    if [ $DRY = 0 ] && ! "$PYTHON" -m pip install "klayout==$KLAYOUT_VER"; then
        # no $KLAYOUT_VER wheel for this Python (e.g. 3.12 has 0.29.12 only): the newest release of the same series
        echo "   no klayout $KLAYOUT_VER for this Python; taking the newest ${KLAYOUT_VER%.*}.x"
        run "$PYTHON" -m pip install "klayout~=${KLAYOUT_VER%.*}.0"
    fi
    echo "== KLayout application $KLAYOUT_VER (klayout.org package)"
    klayout_app
    echo "   config.sh uses $TOOLS_DIR/bin/{magic,netgen} when they exist"
fi

for w in "${WHAT[@]}"; do
    if [ "$w" = docker ]; then
        echo "== Docker image $LIBRELANE_IMAGE"
        run docker pull "$LIBRELANE_IMAGE"
        echo "   then: ./run_cell.sh examples/netlist/BUF_X4.sp --docker"
    fi
done
