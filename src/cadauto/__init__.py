"""cadauto: cell layout automation, one module per function, imported by flow.py.

  planner.py  netlist -> floorplan (signal order, fingers, shared diffusion, pins); runs the layout engine CELL_GEN/gen_cell.py
              (placement, channel routing, rings, met3 rails) and returns the drawing list of the cell
  gds.py      KLayout drawing: drawing list -> GDS (devices / guard rings drawn with the sky130 device geometry)
  verify.py   magic DRC, magic extraction + netgen LVS, KLayout pre-check and geometric audit (rings / rails / poly contacts)
"""
import os, sys
# the layout engine lives in CELL_GEN/ (gen_cell / pdk / prim, ilp/, settings.json); cadauto sits next to it
# (flow.py puts src/ on sys.path)
GEN = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'CELL_GEN')
if GEN not in sys.path:
    sys.path.append(GEN)
# results per cell under <output>/<cell>/<variant> (gds, drawing list, netlist, flow.txt, magic / lvs / pre-check reports)
RES = os.path.abspath(os.environ.get('CELLGEN_OUT') or os.path.join(os.path.dirname(os.path.dirname(GEN)), 'output'))   # config.sh OUT_DIR
