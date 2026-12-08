# setup/versions.sh -- tool and PDK versions of the ChipFoundry flow (sourced by setup/install.sh and run_cell.sh --docker).
#   Source: chipfoundry/cf-cli versions.json (main, read 2026-12-08): open_pdks commit, and openlane_version CI2511 =
#   chipfoundry/openlane-2 tag CI2511 = LibreLane 2.4.6, whose nix-eda pin (f8fb90f) fixes the magic / netgen / KLayout
#   versions of its Docker image.  `cf setup` reads versions.json at run time; update the values below when it changes.

# sky130 PDK: open_pdks build installed by ciel from the ChipFoundry release mirror (as `cf setup` does)
OPEN_PDKS_COMMIT=3e0e31dcce8519a7dbb82590346db16d91b7244f
CIEL_DATA_SOURCE=static-web:https://chipfoundry.github.io/ciel-releases

# tools inside the LibreLane 2.4.6 image (nix-eda f8fb90f)
MAGIC_REV=0c36365db8921397a258abbea0369cee8d560c99      # magic 8.3.489
NETGEN_REV=1.5.278
KLAYOUT_VER=0.29.4
LIBRELANE_IMAGE=ghcr.io/librelane/librelane:2.4.6
