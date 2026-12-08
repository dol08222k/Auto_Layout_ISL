"""gds.py -- drawing list -> GDS with klayout.db.

Drawing list (written by gen_cell.drawing, one statement per line, um, '#' = comment):
  CELL  <name>                                      following statements go into this cell (the first CELL = the generated cell)
  RECT  <layer> <x0> <y0> <x1> <y1>                 shape on <layer> (pdk.LAYER), drawing purpose
  INST  <model> <name> <x> <y> <orient> w=<um> fw=<um> l=<um> nf=<n>    MOSFET, origin = left gate edge / diffusion bottom
  RING  <PSUBFGR|NSUBFGR> <name> <x0> <y0> <x1> <y1> [hv]                one guard-ring strip (tap rectangle); hv = 5 V cell
  PIN   <net> <input|output|inputOutput> <layer> <x0> <y0> <x1> <y1>   port: <layer>/16 rectangle + <layer>/5 text at its centre
  LABEL <layer|text> <x> <y> <orient> <text>        text on <layer>/5, or on text 83/44 (internal net name, not a port)
orient: R0 R90 R180 R270 MX MY.  Every device / ring parameter set becomes one sub-cell.  A sub-cell carries its own
hvi (5 V devices, hv rings): magic reads the GDS cell by cell, so an hvi drawn only in the parent cell would leave the
taps of a ring sub-cell 1.8 V (diff/tap.21).

Device and guard-ring geometry = the sky130 PDK device layouts (same shapes as the PDK parameterised cells):
  nfet_01v8 / pfet_01v8 / nfet_g5v0d10v5 / pfet_g5v0d10v5, any finger count
  PSUBFGR (p+ tap ring strip to the substrate), NSUBFGR (n+ tap ring strip in nwell)
An unknown statement or device stops the run (no silent drop)."""
import math
import klayout.db as kdb
import pdk

DBU = 0.001                                     # GDS database unit
G = pdk.GRID                                    # manufacturing grid


def nm(v):
    return int(round(v / DBU))


def _floor_grid(v):
    return math.floor(v / G + 1e-6) * G


# ----------------------------------------------------------------------------- device / guard-ring geometry (um, origin = device origin)
#   gate k: x = k * (L + SD) .. + L, y = -PEXT .. W + PEXT;  diffusion -DEXT .. last gate edge + DEXT, y 0 .. W
#   S/D stripe j (0..nf): li1 LIC wide centred at x = -SO + j * (L + SD), y 0 .. W; licon LIC at pitch LIC_P, centred,
#   end enclosure >= LI_END inside li;  implant (nsdm / psdm) IMP_X / IMP_Y beyond the diffusion, nwell (pfet) NW, hvi (5 V) HVI
#   all values from pdk.PCELL (the sky130_fd_pr device geometry)
_PC = pdk.PCELL
SD = _PC['sd_add']                  # gate-to-gate space (S/D stripe)
SO = _PC['stripe_off']              # stripe centre outside the gate edge
DEXT, PEXT = _PC['diff_ext'], _PC['poly_ext']
LIC, LIC_P, LI_END = _PC['licon'], _PC['licon_p'], _PC['li_end']
IMP_X, IMP_Y = _PC['imp_x'], _PC['imp_y']
NW_X, NW_Y = _PC['nw_x'], _PC['nw_y']
HVI = _PC['hvi']
# guard-ring strip: tap rect as given, li inset gr_li_in, contacts at licon_p centred with >= gr_end end margin,
# implant gr_imp beyond the tap, nwell gr_nw beyond the tap (NSUBFGR)
GR_LI_IN, GR_END, GR_IMP, GR_NW = _PC['gr_li_in'], _PC['gr_end'], _PC['gr_imp'], _PC['gr_nw']

MODELS = {'nfet_01v8': ('n', False), 'pfet_01v8': ('p', False), 'nfet_g5v0d10v5': ('n', True), 'pfet_g5v0d10v5': ('p', True)}
RINGS = ('PSUBFGR', 'NSUBFGR')
ORIENT = {'R0': kdb.Trans.R0, 'R90': kdb.Trans.R90, 'R180': kdb.Trans.R180, 'R270': kdb.Trans.R270,
          'MX': kdb.Trans.M0, 'MY': kdb.Trans.M90}
MARKERS = ('poly_res',)             # generator-only markers (resistor body), not written


def _licon_row(lo, hi, end):
    """licon positions (lower edges) along lo..hi: pitch LIC_P, centred, >= end from both ends"""
    span_max = hi - lo - 2 * end
    if span_max < LIC - 1e-9:
        return []
    n = int(math.floor((span_max - LIC) / LIC_P + 1e-9)) + 1
    span = (n - 1) * LIC_P + LIC
    s0 = lo + _floor_grid((hi - lo - span) / 2)
    return [round(s0 + k * LIC_P, 4) for k in range(n)]


def fet_shapes(model, fw, L, nf):
    """[(layer, x0, y0, x1, y1)] of one device (origin = left gate edge, diffusion bottom)"""
    if model not in MODELS:
        raise SystemExit(f'gds.py: device model {model} is not drawn (supported: {", ".join(MODELS)})')
    typ, hv = MODELS[model]
    p = L + SD
    xr = (nf - 1) * p + L
    s = [('diff', -DEXT, 0, xr + DEXT, fw)]
    for k in range(nf):
        s.append(('poly', k * p, -PEXT, k * p + L, fw + PEXT))
    ys = _licon_row(0, fw, LI_END)
    for j in range(nf + 1):
        cx = -SO + j * p
        s.append(('li1', cx - LIC / 2, 0, cx + LIC / 2, fw))
        s += [('licon1', cx - LIC / 2, y, cx + LIC / 2, y + LIC) for y in ys]
    s.append(('nsdm' if typ == 'n' else 'psdm', -DEXT - IMP_X, -IMP_Y, xr + DEXT + IMP_X, fw + IMP_Y))
    if typ == 'p':
        s.append(('nwell', -DEXT - NW_X, -NW_Y, xr + DEXT + NW_X, fw + NW_Y))
    if hv:
        s.append(('hvi', -DEXT - HVI, -HVI, xr + DEXT + HVI, fw + HVI))
    return s


def ring_shapes(kind, x0, y0, x1, y1, hv=False):
    """[(layer, ...)] of one guard-ring strip (PSUBFGR: p+ tap to the substrate, NSUBFGR: n+ tap in nwell); hv: + hvi"""
    s = [('tap', x0, y0, x1, y1), ('li1', x0 + GR_LI_IN, y0 + GR_LI_IN, x1 - GR_LI_IN, y1 - GR_LI_IN)]
    if x1 - x0 >= y1 - y0:                                  # horizontal strip: contacts along x, centred in y
        yc = y0 + _floor_grid((y1 - y0 - LIC) / 2)
        s += [('licon1', x, yc, x + LIC, yc + LIC) for x in _licon_row(x0, x1, GR_END)]
    else:
        xc = x0 + _floor_grid((x1 - x0 - LIC) / 2)
        s += [('licon1', xc, y, xc + LIC, y + LIC) for y in _licon_row(y0, y1, GR_END)]
    if kind == 'PSUBFGR':
        s.append(('psdm', x0 - GR_IMP, y0 - GR_IMP, x1 + GR_IMP, y1 + GR_IMP))
    elif kind == 'NSUBFGR':
        s.append(('nsdm', x0 - GR_IMP, y0 - GR_IMP, x1 + GR_IMP, y1 + GR_IMP))
        s.append(('nwell', x0 - GR_NW, y0 - GR_NW, x1 + GR_NW, y1 + GR_NW))
    else:
        raise SystemExit(f'gds.py: guard ring {kind} not supported')
    if hv:
        s.append(('hvi', x0 - HVI, y0 - HVI, x1 + HVI, y1 + HVI))
    return s


# ----------------------------------------------------------------------------- drawing list -> GDS
def write(text, gds):
    """drawing list -> GDS file; returns {cell: summary} (first entry = the generated cell)"""
    ly = kdb.Layout(); ly.dbu = DBU
    lid = {}

    def layer(name, dt=None):
        if name not in pdk.LAYER:
            raise SystemExit(f'gds.py: layer {name} not in pdk.LAYER')
        l, d = pdk.LAYER[name]
        key = (l, d if dt is None else dt)
        if key not in lid:
            lid[key] = ly.layer(*key)
        return lid[key]

    def box(c, lay, x0, y0, x1, y1, dt=None):
        c.shapes(layer(lay, dt)).insert(kdb.Box(nm(min(x0, x1)), nm(min(y0, y1)), nm(max(x0, x1)), nm(max(y0, y1))))

    def text_at(c, lay, x, y, s, ori='R0', dt=None):
        t = kdb.Text(s, kdb.Trans(ORIENT[ori], nm(x), nm(y)))
        t.size = nm(pdk.STYLE['label_size']); t.halign = kdb.Text.HAlignCenter; t.valign = kdb.Text.VAlignCenter
        c.shapes(layer(lay, dt)).insert(t)

    subs, cells, info = {}, {}, {}

    def sub(key, shapes):
        if key not in subs:
            c = ly.create_cell(key)
            for s in shapes:
                box(c, *s)
            subs[key] = c
        return subs[key]

    cur = None
    for k, raw in enumerate(text.split('\n'), 1):
        t = raw.split('#', 1)[0].split()
        if not t:
            continue
        op, a = t[0], t[1:]
        try:
            if op == 'CELL':
                cur = cells.get(a[0]) or ly.create_cell(a[0]); cells[a[0]] = cur
                info.setdefault(a[0], dict(rect=0, dev=0, ring=0, pin=0, label=0, terms={}))
                continue
            if cur is None:
                raise SystemExit('statement before the first CELL line')
            n = info[cur.name]
            if op == 'RECT':
                if a[0] not in MARKERS:
                    box(cur, a[0], *map(float, a[1:5])); n['rect'] += 1
            elif op == 'PIN':
                net, typ, lay = a[0], a[1], a[2]
                x0, y0, x1, y1 = map(float, a[3:7])
                box(cur, lay, x0, y0, x1, y1, pdk.PIN_DT)
                text_at(cur, lay, round((x0 + x1) / 2, 3), round((y0 + y1) / 2, 3), net, dt=5)
                n['pin'] += 1; n['terms'][net] = typ
            elif op == 'LABEL':
                lay, x, y, ori, s = a[0], float(a[1]), float(a[2]), a[3], a[4]
                text_at(cur, lay, x, y, s, ori, None if lay == 'text' else 5); n['label'] += 1
            elif op == 'RING':
                kind, name, x0, y0, x1, y1 = a[0], a[1], *map(float, a[2:6])
                hv = a[6:] == ['hv']
                if a[6:] and not hv:
                    raise SystemExit(f'unknown ring option {a[6:]}')
                c = sub(f'{kind}_{nm(x0)}_{nm(y0)}_{nm(x1)}_{nm(y1)}' + ('_hv' if hv else ''), ring_shapes(kind, x0, y0, x1, y1, hv))
                cur.insert(kdb.CellInstArray(c.cell_index(), kdb.Trans())); n['ring'] += 1
            elif op == 'INST':
                model, name, x, y, ori = a[0], a[1], float(a[2]), float(a[3]), a[4]
                prm = dict(p.split('=') for p in a[5:])
                fw, L, nf = float(prm['fw']), float(prm['l']), int(prm['nf'])
                c = sub(f'{model}_w{fw:g}_l{L:g}_nf{nf}'.replace('.', 'p'), fet_shapes(model, fw, L, nf))
                cur.insert(kdb.CellInstArray(c.cell_index(), kdb.Trans(ORIENT[ori], nm(x), nm(y)))); n['dev'] += 1
            else:
                raise SystemExit(f'unknown statement {op}')
        except (IndexError, ValueError, KeyError) as e:
            raise SystemExit(f'gds.py: line {k} not understood ({type(e).__name__} {e}): {raw.strip()[:160]}')
        except SystemExit as e:
            raise SystemExit(f'gds.py: line {k}: {e}: {raw.strip()[:160]}')
    ly.write(gds)
    for name, c in cells.items():
        bb = c.dbbox()
        info[name]['bbox'] = (round(bb.left, 3), round(bb.bottom, 3), round(bb.right, 3), round(bb.top, 3))
    return info
