#!/usr/bin/env python3
"""flow.py -- layout of one analog cell from its transistor netlist.
  python3 flow.py <cell> [--variant NAME] [--dev DEV:w=..,l=..,nf=..] [--keep] [--settings FILE] [any settings.json key as
                  --key-name VALUE, e.g. --fwmax 5 --route-layer met3 --pin-layer inputs:met3 --cell-height 20 --workers 8]
steps:
  1 plan + draw         devices in signal order, fingers -> engine gen_cell: CP-SAT placement + channel tracks (lazy vertical
                        constraints), CP-SAT channel routing, guard rings / met3 rails / pins -> drawing list (<cell>.draw)
  2 KLayout pre-check   open_pdks sky130 KLayout runset on the drawing list's rectangles
  3 gds.write           KLayout writes the GDS (devices / guard rings drawn with the sky130 device geometry)
  4 verify              magic DRC drc(full), magic extraction + netgen LVS (PDK setup of PDK_VARIANT), ring / rail / contact audit
Results: <output>/<cell>/<variant>/flow.txt
Every settings.json key is also a command-line option; command line > environment variables > settings file."""
import argparse, glob, json, os, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # src/: cadauto


def um(v):
    return float(v)


RUN = os.environ.get('CELLGEN_PROG')                             # run_cell.sh --help
VERSION = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'VERSION')).read().strip()
ap = argparse.ArgumentParser(prog=RUN or 'flow.py', usage='run_cell.sh <netlist.sp> [options]' if RUN else None, description='Layout of one cell. Every settings.json key is also an option; '
                             'the command line wins over the environment variables and the settings file.')
ap.add_argument('cell', metavar='<netlist.sp>' if RUN else 'cell', help='the cell netlist' if RUN else 'the cell name')
ap.add_argument('--variant', default='', metavar='NAME', help='output folder / layout cell suffix (default plain)')
ap.add_argument('--dev', action='append', default=[], metavar='DEV:w=..,l=..,nf=..', help='W / L / fingers of a device')
ap.add_argument('--version', action='version', version=f'Auto_Layout_ISL {VERSION}')
ap.add_argument('--keep', action='store_true', help='keep the magic extraction files even when the cell passes')
ap.add_argument('--settings', metavar='FILE', help='your settings file (= CELLGEN_SETTINGS): only the keys it gives, over src/CELL_GEN/settings.json')
g = ap.add_argument_group('cell outline (settings.json keys)')
g.add_argument('--cell-height', type=um, metavar='UM', help='bottom rail edge to top rail edge (um), 0 = as low as possible')
g.add_argument('--channel-height', type=um, metavar='UM', help='routing channel between the guard rings (um), 0 = what the tracks need')
g.add_argument('--channel-align', choices=('centre', 'low'), help='trunks in a taller channel')
g.add_argument('--max-width', type=um, metavar='UM', help='upper limit of the cell width (um), 0 = none')
g.add_argument('--pmos-top', choices=('true', 'false'), help='PMOS ring and supply rail on top (false: NMOS on top)')
g.add_argument('--guard-ring-width', type=um, metavar='UM', help='guard-ring strip width (um, >= 0.6)')
g = ap.add_argument_group('devices')
g.add_argument('--fwmax', type=um, metavar='UM', help='max finger width (um)')
g = ap.add_argument_group('routing')
g.add_argument('--route-layer', choices=('met2', 'met3', 'auto'), help='channel trunk metal')
g.add_argument('--m3-trunk-min-len', type=um, metavar='UM', help='route-layer auto: trunk length above which the channel goes to met3 (um)')
g.add_argument('--route-width', type=um, metavar='UM', help='signal wire width (um)')
g.add_argument('--via-cuts', type=int, metavar='N', help='cuts per via level, 1 to 4')
g = ap.add_argument_group('pins')
g.add_argument('--pin-layer', action='append', default=[], metavar='KEY:LAYER', help='pin metal, KEY = inputs / outputs / power / a pin name, LAYER = met1 .. met4 (signals also auto)')
g.add_argument('--pin-width', action='append', default=[], metavar='KEY:UM', help='signal pin + trunk width; for power / a supply net the rail height')
g.add_argument('--pin-depth', type=um, metavar='UM', help='how far an edge pin reaches into the cell (um)')
g.add_argument('--pin', action='append', default=[], metavar='NAME:L|R|LR', help='edge of a signal pin (pin_side; default inputs L, outputs R)')
g.add_argument('--out-left', action='store_true', help='outputs on the left edge')
g = ap.add_argument_group('solver')
g.add_argument('--place-time', type=um, metavar='S', help='placement time limit (s)')
g.add_argument('--route-time', type=um, metavar='S', help='channel routing time limit (s)')
g.add_argument('--workers', type=int, metavar='N', help='CP-SAT threads')
g = ap.add_argument_group('placement by hand')
g.add_argument('--place-seq', action='append', default=[], metavar='DEV,DEV,...', help='fixed left-to-right order of these devices')
g.add_argument('--place-dogleg', action='store_true', help='placement without vertical constraints (doglegs in the channel)')
A = ap.parse_args()

ovr = {}                                                         # command line -> settings (pdk.merge_settings)
for k in ('cell_height', 'channel_height', 'channel_align', 'max_width', 'guard_ring_width', 'fwmax', 'route_layer',
          'm3_trunk_min_len', 'route_width', 'via_cuts', 'pin_depth'):
    if getattr(A, k) is not None:
        ovr[k] = getattr(A, k)
if A.pmos_top is not None:
    ovr['pmos_top'] = A.pmos_top == 'true'
    os.environ['CELLGEN_FIRST_PTOP'] = '1' if ovr['pmos_top'] else '0'           # over FIRST_PTOP
for k, items, cv in (('pin_layer', A.pin_layer, str), ('pin_width', A.pin_width, float)):
    if items:
        ovr[k] = {a: cv(b) for a, b in (x.split(':', 1) for x in items)}
if A.pin:
    ovr['pin_side'] = {A.cell: {a: b.upper() for a, b in (x.split(':', 1) for x in A.pin)}}
for k, env in (('place_time', 'ILP_PLACE_T'), ('route_time', 'ILP_CHAN_T'), ('workers', 'ILP_CORES')):
    if getattr(A, k) is not None:
        ovr.setdefault('solver', {})[k] = getattr(A, k)
        os.environ[env] = str(getattr(A, k))                     # over the environment variable
if A.place_seq:
    ovr['place_seq'] = {A.cell: [x.split(',') for x in A.place_seq]}
if A.place_dogleg:
    ovr['place_dogleg'] = [A.cell]
if A.settings:
    os.environ['CELLGEN_SETTINGS'] = os.path.abspath(A.settings)
os.environ['CELLGEN_OVERRIDE'] = json.dumps(ovr)
from cadauto import RES, planner, verify, gds as gdsw          # noqa: E402  (pdk reads the settings + CELLGEN_OVERRIDE)
import pdk                                                       # noqa: E402
CFG = {k: v for k, v in pdk.SETTINGS.items() if not k.startswith('_')}
ov = {n: {k: float(v) for k, v in (x.split('=') for x in kv.split(','))} for n, kv in (d.split(':', 1) for d in A.dev)}
var = A.variant or 'plain'
lay = A.cell if var == 'base' else f'{A.cell}__{var}'
W = os.path.join(RES, A.cell, var); os.makedirs(W, exist_ok=True)
log = []
os.environ.setdefault('ILP_LOG', os.path.join(W, 'flow.live.txt'))
open(os.path.join(W, 'flow.live.txt'), 'w').close()


def say(s):
    print(s, flush=True); log.append(s)
    with open(os.path.join(W, 'flow.live.txt'), 'a') as fh:     # live log (flow.txt is written at the end)
        fh.write(s + '\n')


say(f'Auto_Layout_ISL {VERSION}: {A.cell} {var}')
PIN_SIDE = {k: v.upper() for k, v in CFG.get('pin_side', {}).get(A.cell, {}).items()} or None   # settings pin_side + --pin
say(f'settings: {CFG}' + (f'\ncommand line: {ovr}' if ovr else ''))
r = planner.solve(A.cell, W, overrides=ov, fwmax=CFG['fwmax'], out_left=A.out_left,
                  layout={k: CFG[k] for k in ('route_layer', 'route_width', 'pin_layer', 'pin_width') if k in CFG},
                  lay_cell=lay, pin_side=PIN_SIDE)
if 'error' in r:
    open(os.path.join(W, 'flow.txt'), 'w').write('\n'.join(log) + '\n')
    raise SystemExit(f'no layout: {r["error"]}')
P, il, rep, errs = r['P'], r['il'], r['rep'], r['errs']
say(planner.report(P)); say('\n'.join(rep)); say(f'  engine self-check: {len(errs)} issues')
nv, cats = verify.klayout_pre(il, os.path.join(W, 'pre'), lay)
say(f'KLayout pre-check: {nv} violations {cats[:6]}')
planner.write_sp(os.path.join(W, f'{lay}.sp'), lay, P['ports'], P['pinfo'], P['devs'])      # LVS source
open(os.path.join(W, f'{lay}.draw'), 'w').write(il)
gds = os.path.join(W, f'{lay}.gds')
gi = gdsw.write(il, gds)[lay]
say(f'GDS (KLayout) {gds}: bbox {gi["bbox"]}, rects {gi["rect"]}, devices {gi["dev"]}, guard-ring strips {gi["ring"]}, '
    f'pins {gi["pin"]}, labels {gi["label"]}')
for x in ('magic', 'lvs'):
    shutil.rmtree(os.path.join(W, x), ignore_errors=True)
mg, mw_ = verify.magic_drc(gds, lay, W); say(f'MAGIC DRC ({verify.VARIANT} drc(full)): {mg} {mw_[:6]}')
lv = verify.lvs(gds, lay, os.path.join(W, lay + '.sp'), W)
say(f'LVS (magic extraction + netgen): {lv}')
say('AUDIT ' + ' / '.join(verify.audit(gds, lay, rails=P['last_info']['rails'])))
open(os.path.join(W, 'flow.txt'), 'w').write('\n'.join(log) + '\n')
if not A.keep and lv == 'MATCH' and mg == 0:      # a passing cell keeps the drawing list, GDS, sp, magic DRC log, netlists, netgen report
    for f in glob.glob(os.path.join(W, 'lvs', '*.ext')):
        os.remove(f)
    print(f'cleaned {W} (use --keep to keep the work files)')
