#!/usr/bin/env python3
"""snap.py: fingerprint of the generated layout (drawing list) per cell, deterministic solver (ILP_DET=1).
Used to prove a code cleanup changes nothing:  ILP_DET=1 python ilp/snap.py <out.json> <cell> ..."""
import hashlib, io, contextlib, json, os, sys
os.environ['ILP_DET'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # src/: cadauto
from cadauto import planner, RES                             # noqa: E402
out = {}
for a in sys.argv[2:]:
    cell = a.split(':')[0]
    P = planner.plan(cell, fwmax=5.0, lay_cell=f'{cell}__snap')
    with contextlib.redirect_stdout(io.StringIO()):
        il, rep, errs = planner.draw(P, os.path.join(RES, cell, 'snap'))
    i = P['last_info']
    if os.environ.get('SNAP_DRAW'):                       # keep the drawing list for a line-by-line diff
        open(os.path.join(os.environ['SNAP_DRAW'], f'{cell}.draw'), 'w').write(il)
    out[cell] = dict(sha=hashlib.sha1(il.encode()).hexdigest(), W=i['W'], H=i['H'], lines=len(il.split('\n')))
    print(cell, out[cell], flush=True)
json.dump(out, open(sys.argv[1], 'w'), indent=1)
