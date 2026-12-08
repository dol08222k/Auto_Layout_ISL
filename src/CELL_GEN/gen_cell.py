#!/usr/bin/env python3
"""gen_cell.py: placement + routing engine of one analog cell (called by cadauto.planner).

Cell layout: the NMOS devices and the PMOS devices, each group in its own guard ring (NMOS: PSUBFGR P+ ring = ground, PMOS: nwell + NSUBFGR
N+ ring = supply), the routing channel between the two rings.

Layers: li1 inside the rows (S/D stripes, gate contacts, source -> ring), met1 vertical stubs from every signal terminal into
the channel (crossing the ring strip), met2 (or met3 for long trunks) horizontal trunks in the channel, via stacks at the
stub / trunk crossings, edge pins at the trunk ends, a full-width met3 power rail on the outer strip of each ring.

Input: the floorplan of cadauto.planner.plan (devices from <cell>.sp); output: drawing() = the drawing list (cadauto/gds.py -> GDS).
"""
import json, math, os, re
from collections import defaultdict

# ----------------------------------------------------------------------------- rules / constants (um): all from pdk.py
import pdk, prim
_S, _T = pdk.STYLE, pdk.track_geometry()
TW = _S['ring_w']; LIW = _S['ring_li_w']; NWE = _S['nwell_ext']; OUT_GAP = _S['out_gap']; DEV_HALO = _S['dev_halo']
GC_ZONE = _S['gc_zone']; CH_MARGIN = _S['ch_margin']; COLGAP_HV = _S['colgap_hv']; VSS_GAP = _S['vss_gap']; COLGAP_LV = _S['colgap_lv']
X0 = _S['x0']
TRUNK_W = _S['pin_w']            # met2 edge-pin stub width
TRK3_W, TRK_H, TRK_GAP = _T['trunk_w'], _T['track_h'], _T['gap']   # met3 trunks (P / N delay symmetry, met3 wide)
STUB_W = _S['stub_w']; BIG_W = _S['big_w']
PO, SO = pdk.PCELL['origin'], pdk.PCELL['stripe_off']
# contacts (derived from the sky130 rules): half licon / mcon, poly / li / npc around a licon, met1 around an mcon, mcon pitch
HC = pdk.r('licon.size') / 2; MCH = pdk.r('mcon.size') / 2; MCP = pdk.r('mcon.size') + pdk.r('mcon.s')
POLY_E = HC + pdk.r('licon.poly_enc2'); LI_E = HC + pdk.r('li.licon_enc2'); NPC_E = HC + pdk.r('licon.npc_enc')
M1_E = MCH + pdk.r('m1.mcon_enc2')
GL0, IMP_E, SD_IN, SD_MC_END = _S['gate_licon_y'], _S['imp_enc'], _S['sd_m1_inset'], _S['sd_mcon_end']
RMP, RM1 = _S['ring_mcon_p'], _S['ring_m1_inset']
# junctions / pads (derived): via1 met1 pad, met1->met3 stack met3 pad, via end enclosure
V1P = pdk.via_pad('via1', 'met1'); M3H = pdk.stack_pad('met1', 'met3', 'met3')[0] / 2
VENC = max(pdk.r('m1.via1_enc2'), pdk.r('m2.via2_enc2'))
CELLNAME = {}   # filled per cell by cadauto.planner.draw
FINGERS = {}    # filled per cell by cadauto.planner.draw
WIDE_NETS = {}       # set per cell in build()


def live(msg):
    """progress written at once (env ILP_LOG = file), so long solver runs can be followed live"""
    f = os.environ.get('ILP_LOG')
    if f:
        import time as _t
        with open(f, 'a') as fh:
            fh.write(f'{_t.strftime("%H:%M:%S")} {msg}\n')


def vthr(wa, wb):
    # two met1 stubs (top / bottom) of different nets closer than this in x must not overlap in y: a stub ends in the met1 pad
    # of its junction via (via1 pad across, at least the stub), the other stub passes it at the met1 spacing (rule m1.2)
    pa, pb = max(wa, V1P[0]), max(wb, V1P[0])
    return max(pa / 2 + wb / 2, pb / 2 + wa / 2) + pdk.metal_s('met1') - 1e-6   # exactly at the limit = OK


def r3(v):
    return round(round(v * 200.0) / 200.0, 3)      # 5 nm manufacturing grid


def num(s):
    m = re.match(r'^([0-9.eE+-]+)(n|u)?$', s.strip())
    return float(m.group(1)) * (1e-3 if m.group(2) == 'n' else 1.0)


def read_sp(fn):
    devs = {}
    for ln in open(fn):
        if not ln.startswith('M'):
            continue
        t = ln.split()
        p = dict(x.split('=') for x in t[6:])
        n = t[0][1:]
        devs[n] = dict(name=n, d=t[1], g=t[2], s=t[3], b=t[4], model=t[5], w=num(p['W']), l=num(p['L']), nf=FINGERS.get(n, 1))
    return devs


# ----------------------------------------------------------------------------- floorplan (filled per cell by cadauto.planner.draw)
# FP[cell] = dict(supply, ground, out_right, blocks=[dict(name, lv, supply, bot=('N'|'P', [slots]), top=(...))],
#                match, right_pins, both_pins)
FP = {}
PINS = {}       # {cell: dict(power, inputs, outputs)}
PIN_NAME = {}   # layout pin names (default: the netlist port names)


class Geo(prim.Geo):
    """prim.Geo (raw rects, mcon de-dup, wires, vias, stacks, pins) + the engine's via helpers, every size from pdk"""

    def via1(self, x, y, net, m1=None, m2=None):
        """2-cut via1 (cuts stacked vertically), met1 / met2 pads (default = pdk pads)"""
        m1 = m1 or pdk.via_pad('via1', 'met1'); m2 = m2 or pdk.via_pad('via1', 'met2')
        x, y = r3(x), r3(y); h = pdk.r('via1.size') / 2
        for dy in pdk.via_cuts('via1'):
            self.r('via', x - h, y + dy - h, x + h, y + dy + h, net)
        self.r('met1', x - m1[0] / 2, y - m1[1] / 2, x + m1[0] / 2, y + m1[1] / 2, net)
        self.r('met2', x - m2[0] / 2, y - m2[1] / 2, x + m2[0] / 2, y + m2[1] / 2, net)

    def varr(self, lay, x0, y0, x1, y1, s=None, sp=None, net=None):
        """cut array filling a box (cut size / space default from pdk)"""
        lvl = {'via': 'via1', 'via2': 'via2', 'via3': 'via3', 'mcon': 'mcon'}[lay]
        s = s or pdk.r(pdk.VIA[lvl][3]); sp = sp or pdk.r(pdk.VIA[lvl][4])
        nx, ny = int((x1 - x0 + sp) / (s + sp)), int((y1 - y0 + sp) / (s + sp))
        if nx < 1 or ny < 1:
            return 0
        ox = r3(x0 + ((x1 - x0) - (nx * s + (nx - 1) * sp)) / 2)
        oy = r3(y0 + ((y1 - y0) - (ny * s + (ny - 1) * sp)) / 2)
        for i in range(nx):
            for j in range(ny):
                self.r(lay, ox + i * (s + sp), oy + j * (s + sp), ox + i * (s + sp) + s, oy + j * (s + sp) + s, net)
        return nx * ny

    def via12(self, x, y, net, m1w=None):
        """met1 -> met3 junction = prim stack (via1 x2 + via2 x2, pads on met1 / met2 / met3); a wider met1 stub keeps its width"""
        self.stack('met1', 'met3', x, y, net)
        a, l = pdk.via_pad('via1', 'met1')
        if m1w and m1w > a:
            self.r('met1', r3(x) - m1w / 2, r3(y) - l / 2, r3(x) + m1w / 2, r3(y) + l / 2, net)

    def via2(self, x, y, net):
        """single-cut via2 (met2 pad square with the end enclosure on all sides, met3 pad square)"""
        x, y = r3(x), r3(y); c = pdk.r('via2.size')
        e2, e3 = pdk.r('m2.via2_enc2'), pdk.r('m3.via2_enc')
        self.r('via2', x - c / 2, y - c / 2, x + c / 2, y + c / 2, net)
        self.r('met2', x - c / 2 - e2, y - c / 2 - e2, x + c / 2 + e2, y + c / 2 + e2, net)
        self.r('met3', x - c / 2 - e3, y - c / 2 - e3, x + c / 2 + e3, y + c / 2 + e3, net)

    def mcon(self, x, y, net, m1=None):
        """single mcon + met1 pad (enclosure m1.4 across, m1.5 along)"""
        c = pdk.r('mcon.size')
        m1 = m1 or (pdk.snap_up(c + 2 * pdk.r('m1.mcon_enc')), pdk.snap_up(c + 2 * pdk.r('m1.mcon_enc2')))
        x, y = r3(x), r3(y)
        self.r('mcon', x - c / 2, y - c / 2, x + c / 2, y + c / 2, net)
        self.r('met1', x - m1[0] / 2, y - m1[1] / 2, x + m1[0] / 2, y + m1[1] / 2, net)


def dev_geo(dv):
    L, nf = dv['l'], dv['nf']
    fw = dv['w'] / nf
    p = L + pdk.PCELL['sd_add']
    return dict(L=L, nf=nf, fw=fw, p=p, wd=nf * p + pdk.PCELL['wd_add'], lv=dv['model'].endswith('01v8'))


# settings.json (read by pdk.read_settings, // comments allowed): generator defaults and per-cell values
SETTINGS = pdk.SETTINGS
PLACE_SEQ = SETTINGS.get('place_seq', {})      # {cell: [[dev, ...]]} fixed left -> right device order
PLACE_DOGLEG = set(SETTINGS.get('place_dogleg', []))   # cells placed without vertical constraints (doglegs in the channel)


def net_cell(cell):
    """the netlist cell name (settings.json keys) of a layout cell: CELLNAME is <cell>__<variant>"""
    return CELLNAME.get(cell, cell).split('__')[0]


def CV(key, cell, default):
    """settings value for this cell: a plain value for every cell or {cell: value} (pdk.cell_value)"""
    return pdk.cell_value(SETTINGS, key, net_cell(cell), default)


def solver(key, env, default):
    """CP-SAT setting: the environment variable over settings.json solver.<key> over the default"""
    return float(os.environ.get(env) or SETTINGS.get('solver', {}).get(key, default))


SIG_LAYERS = ('met1', 'met2', 'met3', 'met4')     # edge-pin layers of signals (+ 'auto' = the channel trunk layer)
PWR_LAYERS = ('met1', 'met2', 'met3', 'met4')     # power rail layers
ROUTE_LAYERS = ('met2', 'met3', 'auto')           # channel trunk layer (met1 = the vertical stubs, always)


def on_grid(v):
    return abs(v / pdk.GRID - round(v / pdk.GRID)) < 1e-6


def layout_options(cell, fp):
    """route / pin layers and widths of the cell: the floorplan's values (command line) over settings.json over pdk.STYLE.
    pin_layer / pin_width keys: inputs, outputs, power or a net name (a net name wins over its class)"""
    pl = dict(SETTINGS.get('pin_layer', {}), **fp.get('pin_layer', {}))
    pw = dict(SETTINGS.get('pin_width', {}), **fp.get('pin_width', {}))
    rl = fp.get('route_layer', SETTINGS.get('route_layer', 'auto'))
    rw = float(fp.get('route_width', SETTINGS.get('route_width', _S['pin_w'])))
    ins, outs, pwr = PINS[cell]['inputs'], PINS[cell]['outputs'], PINS[cell]['power']
    known = set(ins) | set(outs) | set(pwr) | {'inputs', 'outputs', 'power'}
    bad = [k for k in list(pl) + list(pw) if k not in known]
    if bad:
        raise SystemExit(f'pin_layer / pin_width: {bad} are not pins of {CELLNAME.get(cell, cell)} (pins {ins + outs + pwr}) '
                         'nor inputs / outputs / power')
    if rl not in ROUTE_LAYERS:
        raise SystemExit(f'route_layer {rl}: one of {ROUTE_LAYERS}')
    if rw < pdk.metal_w('met2') - 1e-9 or not on_grid(rw):
        raise SystemExit(f'route_width {rw}: at least {pdk.metal_w("met2")} um, on the {pdk.GRID} um grid')
    opt = dict(route_layer=rl, route_width=rw, sig_layer={}, sig_width={}, pwr_layer={}, pwr_h={})
    for kind, names in (('inputs', ins), ('outputs', outs)):
        for n in names:
            L = pl.get(n, pl.get(kind, _S['pin_layer']))
            if L not in SIG_LAYERS + ('auto',):
                raise SystemExit(f'pin_layer {n}: {L}, one of {SIG_LAYERS + ("auto",)}')
            opt['sig_layer'][n] = L
            if n in pw or kind in pw:
                w = float(pw.get(n, pw.get(kind)))
                if w < rw - 1e-9 or not on_grid(w):
                    raise SystemExit(f'pin_width {n}: {w}, at least the route width {rw} um, on the {pdk.GRID} um grid')
                opt['sig_width'][n] = w
    for n in pwr:
        L = pl.get(n, pl.get('power', 'met1'))
        if L not in PWR_LAYERS:
            raise SystemExit(f'pin_layer {n}: {L}, one of {PWR_LAYERS}')
        h = float(pw.get(n, pw.get('power', _S['rail_w'])))
        if h < TW - 1e-9 or not on_grid(h):
            raise SystemExit(f'pin_width {n}: rail height {h}, at least the ring strip width {TW} um, on the {pdk.GRID} um grid')
        opt['pwr_layer'][n], opt['pwr_h'][n] = L, h
    return opt


def build(cell):
    global WIDE_NETS, TRUNK_W
    devs = read_sp(f'{CELLNAME[cell]}.sp')
    fp = FP[cell]
    OPT = layout_options(cell, fp)
    # signal width (channel trunks, pins and the channel's pin-conflict distance vthr); port nets wider through pin_width
    TRUNK_W = OPT['route_width']
    WIDE_NETS = {n: w for n, w in OPT['sig_width'].items() if w > TRUNK_W}
    blk = fp['blocks'][0]                            # the N and P device groups (bot / top)
    lv = blk.get('lv', False)
    g = Geo()
    rep = []

    def ring_net(kind):
        return fp['ground'] if kind == 'N' else blk['supply']

    def sd_net(dv, dg, j, swap):
        if swap and dg['nf'] == 1:
            return dv['d'] if j == 0 else dv['s']
        return dv['s'] if j % 2 == 0 else dv['d']

    def lv_pad_x(dv, dg, ox, swap, rnet):
        # LV (L 0.15) gate contact: above the S/D stripe that goes to the supply ring (no stub there);
        # both S/D are signals (series stack) -> lv_gc_off left of the gate, outside the device
        for j in (0, 1):
            if sd_net(dv, dg, j, swap) == rnet:
                return ox + j * dg['p'] - SO
        return ox - SO - _S['lv_gc_off']

    def dev_pins(n, xl, swap, side, rnet):
        dv, dg = devs[n], dev_geo(devs[n])
        ox = xl + PO
        out = []
        if not (dv['g'] == rnet and dv['g'] == dv['s']):
            for k in range(dg['nf']):
                xg = ox + k * dg['p'] + dg['L'] / 2
                if dg['lv']:            # LV gate contact (L-shaped poly)
                    xg = lv_pad_x(dv, dg, ox, swap, rnet)
                out.append((dv['g'], xg, side, STUB_W, n, 'g'))
        for j in range(dg['nf'] + 1):
            net = sd_net(dv, dg, j, swap)
            if net == rnet:
                continue
            out.append((net, ox + j * dg['p'] - SO, side, STUB_W, n, 'sd'))
        return out

    # ---------------- placement (x) by CP-SAT
    import importlib.util as _iu
    def _ilp(name):
        spec = _iu.spec_from_file_location(f'ilp_{name}', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ilp', f'{name}.py'))
        mod = _iu.module_from_spec(spec); spec.loader.exec_module(mod)
        return mod
    flat = lambda sl: [m for s_ in sl if s_ for m in (s_ if isinstance(s_, tuple) else (s_,))]
    rows_ = {'bot': flat(blk['bot'][1]), 'top': flat(blk['top'][1])}
    rn = {'bot': ring_net(blk['bot'][0]), 'top': ring_net(blk['top'][0])}
    side_of = {d: s_ for s_ in rows_ for d in rows_[s_]}

    def geo(d):
        g_ = dev_geo(devs[d])
        return dict(nf=g_['nf'], p=g_['p'], fw=g_['fw'], l=devs[d]['l'], wd=g_['wd'], s=devs[d]['s'], d=devs[d]['d'],
                    g=devs[d]['g'], b=devs[d]['b'])

    def pins_at(d, s_, sd):
        return [(q[0], q[1]) for q in dev_pins(d, 0.0, s_, sd, rn[sd])]

    def pad(d):                                      # LV gate contact room (next to a supply stripe, else left of the device)
        if not lv:
            return 0.0
        series = not any(sd_net(devs[d], dev_geo(devs[d]), j, False) == rn[side_of[d]] for j in (0, 1))
        return 0.15 + (0.70 if series else 0.0)

    def share_ok(p, s1, q, s2):                      # LV gate pads sit on the supply stripe (lv_pad_x): p's right stripe and q's left
        gp, gq = dev_geo(devs[p]), dev_geo(devs[q])  # stripe become one stripe when shared
        if not (gp['lv'] and gq['lv']):
            return True
        xp = lv_pad_x(devs[p], gp, 0.0, s1, rn[side_of[p]])
        xq = lv_pad_x(devs[q], gq, 0.0, s2, rn[side_of[q]])
        on_p, on_q = abs(xp - (gp['nf'] * gp['p'] - SO)) < 1e-6, abs(xq + SO) < 1e-6
        # a pad on the shared stripe touches the neighbour's gate poly (0.14 from the stripe): only when the gates are one net;
        # two pads on it never (e.g. a dummy with both S/D on the supply next to a device whose pad sits on that stripe)
        return not (on_p and on_q) and not ((on_p or on_q) and devs[p]['g'] != devs[q]['g'])

    def out_right(n):                                # pin on the right edge (outputs placed right)
        return (bool(fp.get('out_right')) and n in PINS[cell]['outputs']) or n in fp.get('right_pins', [])
    edge_nets = set(PINS[cell]['inputs']) | set(PINS[cell]['outputs'])
    ext_r = {n for n in edge_nets if out_right(n)} | set(fp.get('both_pins', []))
    ext_l = edge_nets - {n for n in edge_nets if out_right(n)}
    fb_ = max([dev_geo(devs[d])['fw'] for d in rows_['bot']] + [0.0])
    ft_ = max([dev_geo(devs[d])['fw'] for d in rows_['top']] + [0.0])
    h_fix = 4 * TW + 2 * OUT_GAP + 2 * GC_ZONE + fb_ + ft_ + 2 * CH_MARGIN
    x0_ = X0 + TW + (_S['ring_dev_gap_lv'] if lv else _S['ring_dev_gap_hv'])
    seq_ = [lst for lst in ([d for d in l_ if d in side_of] for l_ in PLACE_SEQ.get(net_cell(cell), [])) if len(lst) > 1]
    dogleg = net_cell(cell) in PLACE_DOGLEG
    live(f'{cell}: placement ILP start, {len(side_of)} devices')
    # max_width (settings) caps the cell width, i.e. the right device edge: the area optimum may spread the devices to dodge
    # channel pin conflicts; a cap trades the gaps for channel tracks
    w_cell = float(CV('max_width', cell, 0) or 0)
    w_dev = w_cell - (_S['ring_dev_gap_r'] + TW + NWE + _S['edge_gap'] + _S['edge_pin_room']) if w_cell else None
    r = _ilp('place').place(rows_, geo, pins_at, x0_, COLGAP_LV if lv else COLGAP_HV, pad, ext_l, ext_r, h_fix,
                            time_limit=solver('place_time', 'ILP_PLACE_T', 300), w_max=w_dev,
                            vdist=0.0 if dogleg else vthr(STUB_W, STUB_W), share_ok=share_ok, seq=seq_,
                            match=[tuple(g_) for g_ in fp.get('match', [])], workers=int(solver('workers', 'ILP_CORES', 1)))
    if r.get('status') not in ('OPTIMAL', 'FEASIBLE'):
        if w_cell:
            raise SystemExit(f'{net_cell(cell)}: no placement fits max_width {w_cell:g} um ({r.get("status")}); '
                             'try a wider cell (settings.json max_width or --max-width)')
        raise SystemExit(f'{net_cell(cell)}: ILP placement {r.get("status")}')
    rep.append(f'  ILP place+track {r["status"]} W {r["W"]:.2f} tracks {r["K"]} shares {len(r["shares"])} '
               f'vertical constraints {r["vconstraints"]} of {r["vpairs"]} ({r["rounds"]} rounds, {r["time"]:.1f} s, '
               f'objective {r["objective"]:.0f} bound {r["bound"]:.0f}) x0 {x0_:.2f}')
    live(f'{cell}: placement ILP {r["status"]} W {r["W"]:.2f} tracks {r["K"]} ({r["rounds"]} rounds, {r["time"]:.1f} s, '
         f'objective {r["objective"]:.0f} bound {r["bound"]:.0f})')
    row_dev = {s_: sorted([(d, r['x'][d], r['swap'][d]) for d in rows_[s_]], key=lambda t: t[1]) for s_ in rows_}
    xr = max([r['x'][d] + dev_geo(devs[d])['wd'] for d in side_of] + [x0_])
    x0, x1 = X0, xr + _S['ring_dev_gap_r'] + TW     # ring x extent
    WCELL = x1 + NWE + _S['edge_gap'] + _S['edge_pin_room']   # cell width: rings + nwell + room for the edge pins

    # ---------------- channel pins of every device terminal
    pins = []
    for side in ('bot', 'top'):
        for n, xl, sw in row_dev[side]:
            pins += dev_pins(n, xl, sw, side, rn[side])
    # nets that only meet on one shared diffusion stripe (stack nodes like dnx / unx): no stub, no trunk
    allp = defaultdict(list)
    for q in pins:
        allp[q[0]].append(q)
    # (never a cell pin: an input / output needs its trunk to reach the cell edge)
    diff_only = {n for n, ps in allp.items() if n not in edge_nets and len(ps) >= 2 and all(q[5] == 'sd' for q in ps)
                 and len({q[2] for q in ps}) == 1 and max(q[1] for q in ps) - min(q[1] for q in ps) < 1e-6}
    pins = [q for q in pins if q[0] not in diff_only]
    if diff_only:
        rep.append(f'  diffusion-only nets (shared stripe, no metal route): {sorted(diff_only)}')

    # ---------------- channel routing (exact, CP-SAT)
    nets = defaultdict(list)
    for q in pins:
        nets[q[0]].append(q[1])
    for n in list(nets):
        if n in edge_nets:                           # the trunk runs on to the edge = the pin
            nets[n].append(WCELL - _S['edge_access'] if out_right(n) else _S['edge_access'])
            if n in fp.get('both_pins', []):
                nets[n].append(WCELL - _S['edge_access'])
    # a net whose P and N terminals sit in one column and go nowhere else (no edge pin) = one straight met1 line through the
    # channel, no trunk, no via
    direct = set()
    for n in list(nets):
        ps = [q for q in pins if q[0] == n]
        if n not in edge_nets and len({round(q[1], 4) for q in ps}) == 1 and {q[2] for q in ps} == {'top', 'bot'}:
            direct.add(n)
    for n in direct:
        nets.pop(n)
    pins = [q for q in pins if q[0] not in direct]
    span = {n: (min(xs), max(xs)) for n, xs in nets.items()}
    width = {n: WIDE_NETS.get(n, TRUNK_W) for n in nets}
    IC = _ilp('channel')                             # Deutsch segments, track per segment
    pinset = {(q[0], round(q[1], 4)) for q in pins}
    acc = [(n, x) for n, xs_ in nets.items() for x in xs_ if (n, round(x, 4)) not in pinset]
    cuts_ = None
    if dogleg:
        # no vertical constraints in the placement -> the channel may need doglegs away from the net's own pins: extra dogleg
        # points every dogleg_step along each net where no stub of another net comes within dogleg_clear
        cuts_ = {}
        d_step, d_clr, d_first, d_max = _S['dogleg_step'], _S['dogleg_clear'], _S['dogleg_first'], _S['dogleg_max']
        for n_, (lo_, hi_) in span.items():
            oth_ = [q[1] for q in pins if q[0] != n_]
            xs_ = [round(lo_ + d_first + d_step * k, 3) for k in range(int(max(0.0, hi_ - lo_ - d_clr) / d_step) + 1)]
            xs_ = [x for x in xs_ if all(abs(x - q) >= d_clr for q in oth_)]
            if xs_:
                cuts_[n_] = xs_[::max(1, len(xs_) // d_max)]
    cpins = [(q[0], q[1], q[2], q[3]) for q in pins]
    rr = IC.route(cpins, acc, vthr, time_limit=30.0, order=[], cuts=cuts_, workers=int(solver('workers', 'ILP_CORES', 1)))
    if rr.get('K') is None:                          # large channels -> one longer solve before giving up
        rr = IC.route(cpins, acc, vthr, time_limit=solver('route_time', 'ILP_CHAN_T', 240), order=[], cuts=cuts_,
                      workers=int(solver('workers', 'ILP_CORES', 1)))
    if rr.get('K') is None:
        raise SystemExit(f'{cell}: ILP channel {rr.get("status")}')
    segs = {n: [list(s_) for s_ in v] for n, v in rr['segs'].items()}
    for n in nets:
        segs.setdefault(n, [list(span[n])])
    tracks = rr['tracks']
    placed_ = {s_ for row in tracks for s_ in row}
    tracks += [[(n, k)] for n in segs for k in range(len(segs[n])) if (n, k) not in placed_]
    rep.append(f'  ILP channel {rr["status"]} {rr["K"]} tracks (density bound {rr["lb"]}), doglegs {rr["doglegs"]}')
    live(f'{cell}: channel ILP {rr["status"]} {rr["K"]} tracks (density bound {rr["lb"]})')
    # channel layer by need -- met3 only when the longest trunk is long (resistance), else met2 + one via level
    maxlen = max([c - a for v in segs.values() for a, c in v] + [0.0])
    tlayer = OPT['route_layer']
    if tlayer == 'auto':
        tlayer = 'met3' if maxlen > float(CV('m3_trunk_min_len', cell, _S['m3_trunk_min_len'])) else 'met2'
    th, tg = (TRK_H, TRK_GAP) if tlayer == 'met3' else (max(V1P[1], pdk.via_pad('via1', 'met2')[1]), pdk.metal_s('met2'))
    # track heights on two grid steps: the track centre (y + h / 2) stays on the grid
    track_h = [2 * pdk.snap_up(max([width[sg[0]] for sg in row] + [th]) / 2) for row in tracks]
    track_gap = [tg] * (len(tracks) - 1) + [0.0]
    # edge pins on a pin layer other than the trunk metal: the pin metal and its via stack (pin layer -> trunk layer, anywhere
    # between the edge and the trunk's first junction) must keep the metal spacing to the pins and trunks of the tracks
    # around -> widen the gap below a track where needed (e.g. met3 pins on neighbouring met2 tracks)
    PWL = {'met1': _S['pin_w'], 'met2': TRUNK_W, 'met3': max(TRUNK_W, TRK3_W), 'met4': max(TRUNK_W, pdk.metal_w('met4'))}

    def pin_feat(n, h_row):
        L = OPT['sig_layer'].get(n, 'auto')
        if L in ('auto', tlayer):
            return None
        a_, b_ = sorted((pdk.METAL_ORDER.index(L), pdk.METAL_ORDER.index(tlayer)))
        f = {m: pdk.stack_pad(L, tlayer, m)[1] / 2 for m in pdk.METAL_ORDER[a_:b_ + 1]}
        f[L] = max(f[L], max(PWL[L], WIDE_NETS.get(n, 0.0)) / 2)
        f[tlayer] = max(f[tlayer], h_row / 2)
        return f
    t_ext = M3H if tlayer == 'met3' else _S['m2_trunk_ext']        # trunk metal beyond its end junction
    items = []                                       # per track: [(x0, x1, {metal: half height})], x = drawn metal extent
    for row, h in zip(tracks, track_h):
        it = []
        for (n, k) in row:
            a, c = segs[n][k]
            it.append((a - t_ext, c + t_ext, {tlayer: h / 2}))
            f = pin_feat(n, h)
            if f:
                L_ = OPT['sig_layer'][n]
                hw_ = max(pdk.stack_pad(L_, tlayer, m)[0] for m in f) / 2     # via stack: half pad width across x
                if a <= _S['edge_access'] + 1e-6:
                    it.append((0.0, c + hw_, f))
                if c >= WCELL - _S['edge_access'] - 1e-6:
                    it.append((a - hw_, WCELL, f))
        items.append(it)

    def need_d(i, j):                                # centre distance tracks i and j need
        d = 0.0
        for (a, c, f) in items[i]:
            for (a2, c2, f2) in items[j]:            # a metal shared by both, closer in x than its spacing
                d = max([d] + [f[m] + f2[m] + pdk.metal_s(m) for m in f
                               if m in f2 and a < c2 + pdk.metal_s(m) and a2 < c + pdk.metal_s(m)])
        return d
    yc_, widened = [], []
    for j, h in enumerate(track_h):
        base = yc_[-1] + track_h[j - 1] / 2 + track_gap[j - 1] + h / 2 if j else h / 2
        need = max([base] + [yc_[i] + need_d(i, j) for i in range(j)])
        if need > base + 1e-6:
            track_gap[j - 1] = pdk.snap_up(track_gap[j - 1] + need - base)
            widened.append(j)
            base = yc_[-1] + track_h[j - 1] / 2 + track_gap[j - 1] + h / 2
        yc_.append(base)
    if widened:
        rep.append(f'  edge pins: gap widened below track(s) {widened} (pin metal / via spacing)')
    ch_min = 2 * CH_MARGIN + sum(track_h) + sum(track_gap)       # the channel the tracks need (ring to ring)
    rep.append(f'  {len(nets)} nets ({len(direct)} straight met1), {len(tracks)} tracks on {tlayer} '
               f'(longest trunk {maxlen:.1f} um), channel needs {ch_min:.2f}')

    # ---------------- vertical placement: bottom ring, bottom row, channel, top row, top ring
    kb, kt = blk['bot'][0], blk['top'][0]
    fb = max([dev_geo(devs[n])['fw'] for n in rows_['bot']] + [0.0])
    ft = max([dev_geo(devs[n])['fw'] for n in rows_['top']] + [0.0])
    yb0 = OPT['pwr_h'].get(ring_net(kb), _S['rail_w']) - TW   # bottom rail [0, rail height] ends at the ring's inner edge
    row_b = (yb0 + TW + OUT_GAP, yb0 + TW + OUT_GAP + fb)   # bottom row (channel-side diff edge = row_b[1])
    sb = row_b[1] + GC_ZONE                          # ring strip below the channel
    # channel height: settings cell_height (rail bottom 0 to the top rail's top) or channel_height, else what the tracks need
    pwr_top = OPT['pwr_h'].get(ring_net(kt), _S['rail_w'])
    top_at = lambda c_: sb + TW + c_ + TW + GC_ZONE + ft + OUT_GAP + pwr_top   # top rail top for channel height c_
    h_set = float(CV('cell_height', cell, 0) or 0)
    c_set = float(CV('channel_height', cell, 0) or 0)
    if h_set:
        ch_need = pdk.snap(h_set - top_at(0.0))
        if ch_need < ch_min - 1e-6:
            raise SystemExit(f'{net_cell(cell)}: cell_height {h_set:g} um is below the {pdk.snap_up(top_at(ch_min)):.3f} um this cell needs '
                             f'(settings.json cell_height or --cell-height)')
    elif c_set:
        ch_need = pdk.snap(c_set)
        if ch_need < ch_min - 1e-6:
            raise SystemExit(f'{net_cell(cell)}: channel_height {c_set:g} um is below the {ch_min:.3f} um the {len(tracks)} tracks on '
                             f'{tlayer} need (settings.json channel_height or --channel-height)')
    else:
        ch_need = ch_min
    pad_ = ch_need - ch_min
    rep.append(f'  channel {ch_need:.2f} um (tracks need {ch_min:.2f})' + (f', cell_height {h_set:g}' if h_set else
               f', channel_height {c_set:g}' if c_set else ''))
    ch = (sb + TW, sb + TW + ch_need)
    st = ch[1]                                       # ring strip above the channel
    row_t = (st + TW + GC_ZONE, st + TW + GC_ZONE + ft)
    top_y0 = row_t[1] + OUT_GAP                      # top ring strip
    HTOP = top_y0 + TW
    rep.append(f'  y {yb0:.2f} .. {HTOP:.2f}  channel {ch[0]:.2f}-{ch[1]:.2f}  x {x0:.2f}-{x1:.2f}')
    rep.append(f'  cell: width {WCELL:.2f} (rings to {x1:.2f}), top {HTOP:.2f} (+nwell {NWE})')

    # ---------------- rings, wells: (kind, y0, y1, net, channel side)
    rings = [(kb, yb0, sb + TW, ring_net(kb), 'T'), (kt, st, HTOP, ring_net(kt), 'B')]
    nw_rects = []
    for kind, ya, yb, rnet, cs in rings:
        # U-shaped met1 on the three non-channel strips (the channel-side strip stays li: stubs cross it), mcons every 0.4
        yf0, yf1 = (ya, ya + TW) if cs == 'T' else (yb - TW, yb)
        g.r('met1', x0 + RM1, yf0 + RM1, x1 - RM1, yf1 - RM1, rnet)
        g.r('met1', x0 + RM1, ya + RM1, x0 + TW - RM1, yb - RM1, rnet)
        g.r('met1', x1 - TW + RM1, ya + RM1, x1 - RM1, yb - RM1, rnet)
        nx = int((x1 - x0 - TW) / RMP)
        nym = max(1, int((yf1 - yf0 - TW) / RMP) + 1)
        for k in range(nx):
            xm = x0 + TW / 2 + k * RMP + pdk.snap(((x1 - x0 - TW) - (nx - 1) * RMP) / 2)
            for q in range(nym):
                ymc = (yf0 + yf1) / 2 + (q - (nym - 1) / 2) * RMP
                g.r('mcon', xm - MCH, ymc - MCH, xm + MCH, ymc + MCH, rnet)
        ny = int((yb - ya - 2 * TW) / RMP)
        for k in range(ny):
            ym = ya + TW + RMP / 2 + k * RMP
            for xm in (x0 + TW / 2, x1 - TW / 2):
                g.r('mcon', xm - MCH, ym - MCH, xm + MCH, ym + MCH, rnet)
        master = 'PSUBFGR' if kind == 'N' else 'NSUBFGR'
        gid = f'{blk["name"]}_{kind}{int(round(ya * 100))}'
        for s_, a, bb, c, d in [('B', x0, ya, x1, ya + TW), ('T', x0, yb - TW, x1, yb), ('L', x0, ya + TW, x0 + TW, yb - TW),
                                ('R', x1 - TW, ya + TW, x1, yb - TW)]:
            g.insts.append(f'RING {master} GR_{gid}_{s_} {r3(a)} {r3(bb)} {r3(c)} {r3(d)}' + ('' if lv else ' hv'))
        c0, c1 = TW / 2 - LIW / 2, TW / 2 + LIW / 2
        for a, bb, c, d in [(x0 + c0, ya + c0, x1 - c0, ya + TW - c0), (x0 + c0, yb - TW + c0, x1 - c0, yb - c0),
                            (x0 + c0, ya + c0, x0 + c1, yb - c0), (x1 - c1, ya + c0, x1 - c0, yb - c0)]:
            g.r('li1', a, bb, c, d, rnet)
        if kind == 'P':
            nw_rects.append((x0 - NWE, ya - NWE, x1 + NWE, yb + NWE))

    # ---------------- devices + terminals
    def dev_inst(n, ox, oy):
        dv, dg = devs[n], dev_geo(devs[n])
        g.insts.append(f'INST {dv["model"]} {n} {r3(ox)} {r3(oy)} R0 w={dv["w"]:g} fw={dg["fw"]:g} l={dv["l"]:g} nf={dg["nf"]}')

    diff_lab = {}   # diffusion-only net -> label position on its shared S/D stripe
    stubs = []      # (net, x, y_from, w) met1 stubs to the trunks
    imps = defaultdict(list)
    for side in ('bot', 'top'):
        kind = blk[side][0]
        lo, hi = row_b if side == 'bot' else row_t
        rnet = rn[side]
        for n, xl, swap in row_dev[side]:
            dv, dg = devs[n], dev_geo(devs[n])
            fw, ox = dg['fw'], xl + PO
            if side == 'bot':     # channel above: diff top at hi
                oy = hi - fw; ye = hi; sgn = 1; yout = oy
                ring_in = rings[0][1] + TW
            else:                 # channel below: diff bottom at lo
                oy = lo; ye = lo; sgn = -1; yout = oy + fw
                ring_in = rings[1][2] - TW
            dev_inst(n, ox, oy)
            imps[(side, 'nsdm' if kind == 'N' else 'psdm')].append((ox - PO - IMP_E, oy - IMP_E, ox - PO + dg['wd'] + IMP_E, oy + fw + IMP_E))
            # gate contacts (channel side)
            tie = dv['g'] == rnet and dv['g'] == dv['s']
            for k in range(dg['nf']):
                xga, xgb = ox + k * dg['p'], ox + k * dg['p'] + dg['L']
                xg = (xga + xgb) / 2
                yl = ye + sgn * GL0                           # first licon centre
                yl2 = yl + sgn * MCP                          # second licon (2 contacts per gate)
                ya_, yb_ = min(yl, yl2), max(yl, yl2)
                g.r('poly', xga, ye, xgb, ye + sgn * (GL0 + MCP + POLY_E), dv['g'])
                if dg['lv']:        # pad above the supply S/D stripe, poly = gate up + one bend (L shape)
                    xc = lv_pad_x(dv, dg, ox, swap, rnet)
                    g.r('poly', min(xc - POLY_E, xga), ya_ - POLY_E, max(xc + POLY_E, xgb), yb_ + POLY_E, dv['g'])
                else:
                    xc = xg
                for yy in (yl, yl2):
                    g.r('licon1', xc - HC, yy - HC, xc + HC, yy + HC, None)
                g.r('npc', xc - NPC_E, ya_ - NPC_E, xc + NPC_E, yb_ + NPC_E, None)
                g.r('li1', xc - HC, ya_ - LI_E, xc + HC, yb_ + LI_E, dv['g'])
                if tie:       # diode: gate -> its own source stripe (li), no stub
                    xs0 = ox - SO if not swap else ox + dg['p'] - SO
                    g.r('li1', xs0 - HC, ye, xs0 + HC, yl + sgn * LI_E, rnet)
                    g.r('li1', min(xc, xs0) - HC, yl - LI_E, max(xc, xs0) + HC, yl + LI_E, rnet)
                    continue
                for yy in (yl, yl2):
                    g.r('mcon', xc - MCH, yy - MCH, xc + MCH, yy + MCH, dv['g'])
                g.r('met1', xc - STUB_W / 2, ya_ - M1_E, xc + STUB_W / 2, yb_ + M1_E, dv['g'])
                stubs.append((dv['g'], xc, yl2, STUB_W))
            # S/D
            for j in range(dg['nf'] + 1):
                net = sd_net(dv, dg, j, swap)
                xs = ox + j * dg['p'] - SO
                g.r('li1', xs - HC, oy, xs + HC, oy + fw, net)       # device stripe (for the self-check)
                # every S/D stripe: mcon array at the minimum pitch along the whole li stripe + met1 over the whole stripe
                ny = max(1, int((fw - 2 * SD_MC_END) / MCP) + 1)   # first / last mcon >= 0.065 inside the met1 ends
                y0m = oy + (fw - (ny - 1) * MCP) / 2
                for q in range(ny):
                    g.r('mcon', xs - MCH, y0m + q * MCP - MCH, xs + MCH, y0m + q * MCP + MCH, net)
                g.r('met1', xs - BIG_W / 2, oy + SD_IN, xs + BIG_W / 2, oy + fw - SD_IN, net)
                if net == rnet:
                    # source -> ring (outer side): li + met1 (met1 joins the U-shaped met1 of the ring strip)
                    ystrip_c = ring_in - sgn * TW / 2
                    g.r('li1', xs - HC, yout, xs + HC, ystrip_c, net)
                    g.r('met1', xs - BIG_W / 2, yout + sgn * min(_S['src_m1_start'], fw / 2), xs + BIG_W / 2, ystrip_c, net)
                    continue
                ys = ye - sgn * SD_IN                    # stub leaves the stripe met1 at its channel-side end
                if net in diff_only:                    # shared stripe, no route: label it on the stripe
                    diff_lab.setdefault(net, (xs, oy + fw / 2))
                    continue
                stubs.append((net, xs, ys, STUB_W))
    for (side, imp), rs in imps.items():
        g.r(imp, min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs), None)

    # ---------------- trunks + stubs (met1) + junction stacks
    seg_y = defaultdict(list)    # net -> [(x0, x1, y)] trunk pieces (doglegs: several per net)
    extra = (ch[1] - ch[0]) - ch_need
    # a channel taller than the tracks need (settings cell_height / channel_height): the room splits half above, half below
    # the trunks (settings channel_align 'low': all of it above)
    frac = 0.0 if CV('channel_align', cell, CV('ch_pad_align', cell, 'centre')) == 'low' else 0.5
    # on the grid: every track centre (start + h / 2 + gaps, all on the grid) then stays on it, so the vias snap nowhere
    y = pdk.snap_up(ch[0] + CH_MARGIN + extra / 2 + pad_ * frac)

    def pin_via(n):
        """edge net n with a pin layer other than the trunk layer: (left x, right x, half width) of its via stack trunk layer
        -> pin layer, just inside the pin (the pin itself holds only the pin metal); None when the trunk is the pin"""
        L = OPT['sig_layer'].get(n, 'auto')
        if n not in edge_nets or L in ('auto', tlayer):
            return None
        hw = max(pdk.via_pad(v, m)[0] for v in pdk.stack_levels(L, tlayer) for m in pdk.VIA[v][1:3]) / 2
        return r3(_S['pin_len'] + hw), r3(WCELL - _S['pin_len'] - hw), hw
    pin_trunk = {}       # (net, 'L' | 'R') -> index in g.rects of the trunk piece cut at the pin via (shortened by edge_pin)
    for row, h, gp in zip(tracks, track_h, track_gap):
        yc = y + h / 2
        for (n, k) in row:
            a, c = segs[n][k]
            seg_y[n].append((a, c, yc))
            pv = pin_via(n)                              # the trunk stops at the pin via (no trunk metal on the pin)
            cut_a = pv is not None and abs(a - _S['edge_access']) < 1e-6
            cut_c = pv is not None and abs(c - (WCELL - _S['edge_access'])) < 1e-6
            if cut_a:
                pin_trunk[(n, 'L')] = len(g.rects)
            if cut_c:
                pin_trunk[(n, 'R')] = len(g.rects)
            if tlayer == 'met3':
                w = max(width[n], TRK3_W)
                g.r('met3', pv[0] if cut_a else max(0.0, a - M3H), yc - w / 2,
                    pv[1] if cut_c else min(WCELL, c + M3H), yc + w / 2, n)   # never past the cell edge
            else:
                g.r('met2', pv[0] if cut_a else a - _S['m2_trunk_ext'], yc - width[n] / 2,
                    pv[1] if cut_c else c + _S['m2_trunk_ext'], yc + width[n] / 2, n)
        y += h + gp

    def ty(n, x):
        """y of the trunk piece of net n that covers x (nearest piece otherwise)"""
        L = seg_y[n]
        cov = [q for q in L if q[0] - 1e-6 <= x <= q[1] + 1e-6]
        return (cov or sorted(L, key=lambda q: min(abs(x - q[0]), abs(x - q[1]))))[0][2]
    track_y = {n: L[0][2] for n, L in seg_y.items()}   # one y per net (labels)
    vreq = defaultdict(list)     # (net, y) -> [(x, w)]
    dline = defaultdict(list)
    for (net, x, yf, w) in stubs:
        if net in direct:
            dline[(net, round(x, 4), w)].append(yf); continue
        ys = [q[2] for q in seg_y[net] if q[0] - 1e-6 <= x <= q[1] + 1e-6] or [ty(net, x)]
        yt = max(ys, key=lambda v: abs(v - yf))                  # the stub runs to the farthest piece (dogleg at a pin column)
        g.r('met1', x - w / 2, min(yf, yt), x + w / 2, max(yf, yt), net)
        for v in ys:
            vreq[(net, r3(v))].append((x, w))
    for (net, x_, w_), ys_ in dline.items():          # straight met1 P -> N in one column
        g.r('met1', x_ - w_ / 2, min(ys_), x_ + w_ / 2, max(ys_), net)
    junc = defaultdict(list)     # (net, y) -> x of the junction stacks (stub met1 -> trunk) on that trunk
    for (net, yt), xs in vreq.items():
        xs.sort()
        clusters = [[xs[0]]]
        for x, w in xs[1:]:
            if x - clusters[-1][-1][0] < _S['junction_merge']:
                clusters[-1].append((x, w))
            else:
                clusters.append([(x, w)])
        for cl in clusters:
            xa = min(x - max(w, V1P[0]) / 2 for x, w in cl)
            xb = max(x + max(w, V1P[0]) / 2 for x, w in cl)
            xc = r3(sum(x for x, w in cl) / len(cl))
            yt = r3(yt)
            junc[(net, yt)].append(xc)
            if tlayer == 'met3':
                g.via12(xc, yt, net)                              # 2 cuts per via level, met1 -> met3
            else:
                g.via1(xc, yt, net)                               # met2 channel: one via level
            g.r('met1', min(xa, xc - V1P[0] / 2), yt - V1P[1] / 2, max(xb, xc + V1P[0] / 2), yt + V1P[1] / 2, net)

    # ---------------- edge pins: the trunk end, on the pin layer (pin_layer option)
    pins_out = []        # (name, term type, layer, (x0, y0, x1, y1))
    PW = {'met1': _S['pin_w'], 'met2': TRUNK_W, 'met3': max(TRUNK_W, TRK3_W), 'met4': max(TRUNK_W, pdk.metal_w('met4'))}

    def pin_layer(n):
        return OPT['sig_layer'][n]

    MET = ('met1', 'met2', 'met3', 'met4', 'met5')

    def shapes_clear(rs, n, near):
        """rs = [(layer, x0, y0, x1, y1)]: no metal shape of another net within the metal spacing (near = shapes to test)"""
        for (lay, a, b, c, d) in rs:
            if lay not in MET:
                continue
            sp = pdk.metal_s(lay)
            for q in near:
                if q[0] == lay and q[1] < c + sp - 1e-6 and q[3] > a - sp + 1e-6 and q[2] < d + sp - 1e-6 and q[4] > b - sp + 1e-6:
                    return False
        return True

    def edge_pin(n, xp, yp):
        """edge pin of net n at (xp .. xp + pin_len, yp) -> (layer, rect).  The trunk end is the pin when the layers agree
        (auto).  Else first the pin metal from the cell edge to a via stack pin layer -> trunk layer just inside the pin (the
        pin itself holds only the pin metal); extend_pins() then moves that via inwards (pass 2, every pin already drawn)"""
        L = pin_layer(n)
        L = tlayer if L == 'auto' else L
        xe = xp + _S['pin_len']
        wl = max(PW[L], WIDE_NETS.get(n, 0.0))                       # io_width: the port's trunk / pin as wide as set
        if L == tlayer:
            g.r(tlayer, xp, yp - wl / 2, xe, yp + wl / 2, n)        # the trunk on to the edge
            return L, (xp, r3(yp - wl / 2), xe, r3(yp + wl / 2))
        vl, vr, hw = pin_via(n)
        right = xp > WCELL / 2
        v0 = vr if right else vl
        i0_ = len(g.rects)
        for q in pin_shapes(n, L, right, yp, wl, hw, v0, None):
            g.r(*q)
        pend.append(dict(n=n, L=L, right=right, yp=yp, wl=wl, hw=hw, v0=v0, idx=(i0_, len(g.rects))))
        return L, (xp, r3(yp - wl / 2), xe, r3(yp + wl / 2))

    def pin_shapes(n, L, right, yp, wl, hw, vx, jx):
        """via stack pin layer -> trunk layer at vx (none at the net's junction jx when the stack met1 -> trunk there already
        covers it) + the pin metal from the cell edge to it"""
        t = Geo()
        lv_in = set(pdk.stack_levels(L, tlayer)) <= set(pdk.stack_levels('met1', tlayer))   # L between met1 and the trunk
        if not (jx is not None and lv_in and abs(vx - jx) < 1e-6):
            t.stack(L, tlayer, vx, yp, n)
        t.r(L, vx - hw if right else 0.0, yp - wl / 2, WCELL if right else vx + hw, yp + wl / 2, n)
        return t.rects

    def extend_pins():
        """pass 2: each pin metal runs straight in as far as it can -- to the net's first junction on that trunk (the stub
        met1 -> trunk stack nearest the edge) when nothing is in the way (every other pin is drawn by now), else to the
        innermost clean point between that junction and the pin.  A point is clean when the pin metal + via stack keep the
        metal spacing to other nets and add no PRE_DRC violation (width, spacing / notch, area, via enclosure) to the shapes
        around.  None there: further in, up to the trunk's last junction.  The via stack moves to the point found, the trunk
        starts at it and the first via just inside the pin is removed; no clean point at all: the via stays at the pin and
        the run reports it (the DRC runs name the rule)"""
        drop = set()
        for p in pend:
            n, L, right, yp, wl, hw, v0 = p['n'], p['L'], p['right'], p['yp'], p['wl'], p['hw'], p['v0']
            js = junc.get((n, r3(yp)), [])
            jx = pdk.snap((max(js) if right else min(js)) if js else v0)    # vias are drawn on the grid
            jfar = pdk.snap((min(js) if right else max(js)) if js else v0)  # the trunk's last junction
            own = set(range(*p['idx']))
            band = [q for i, q in enumerate(g.rects) if i not in own and i not in drop
                    and q[0] in PRE_DRC_LAYERS and q[2] < yp + 3.0 and q[4] > yp - 3.0]
            near = [q for q in band if q[5] != n]
            base = sum(e[4] for e in drc_rects(band))

            def clean(vx):
                rs = [q[:5] for q in pin_shapes(n, L, right, yp, wl, hw, vx, jx)]
                return shapes_clear(rs, n, near) and sum(e[4] for e in drc_rects(band + rs)) <= base
            step = 0.05 if right else -0.05            # jx -> v0 (outwards), then jx -> jfar (inwards)
            cand = [jx]
            while (cand[-1] + step < v0 - 1e-6) if right else (cand[-1] + step > v0 + 1e-6):
                cand.append(pdk.snap(cand[-1] + step))
            cand.append(v0)
            x_ = jx
            while (x_ - step > jfar + 1e-6) if right else (x_ - step < jfar - 1e-6):
                x_ = pdk.snap(x_ - step)
                cand.append(x_)
            cand.append(jfar)
            vx = next((c_ for c_ in cand if clean(c_)), None)
            if vx is None or abs(vx - v0) < 1e-6:          # the via stays at the pin
                rep.append(f'  pin {n}: {L} via at the pin (x {v0:.3f})' +
                           ('' if vx is not None else ' -- WARNING: no DRC-clean via point found, see the DRC report'))
                continue
            for q in pin_shapes(n, L, right, yp, wl, hw, vx, jx):
                g.r(*q)
            drop |= own
            ti = pin_trunk.get((n, 'R' if right else 'L'))
            if ti is not None:            # the trunk now starts at the moved via (at the first junction when the via is past it)
                lay, a, b, c, d, nn = g.rects[ti]
                g.rects[ti] = (lay, a, b, pdk.snap(max(vx, jx) + hw), d, nn) if right else \
                    (lay, pdk.snap(min(vx, jx) - hw), b, c, d, nn)
            rep.append(f'  pin {n}: {L} from the {"right" if right else "left"} edge to x {vx:.3f}'
                       + (' (first junction)' if abs(vx - jx) < 1e-6 and js else
                          ' (past the first junction)' if (vx < jx if right else vx > jx) else ''))
        for i in sorted(drop, reverse=True):
            del g.rects[i]
    pend = []
    for typ, names in (('input', PINS[cell]['inputs']), ('output', PINS[cell]['outputs'])):
        for n in names:
            yt = ty(n, WCELL - _S['edge_access'] if out_right(n) else _S['edge_access'])
            L_, q_ = edge_pin(n, WCELL - _S['pin_len'] if out_right(n) else 0.0, yt)
            pins_out.append((n, typ, L_, q_))
            if n in fp.get('both_pins', []):         # right-edge piece (doglegged trunks may end on another track)
                L_, q_ = edge_pin(n, WCELL - _S['pin_len'], ty(n, WCELL - _S['edge_access']))
                pins_out.append((n, typ, L_, q_))
    extend_pins()

    # ---------------- power pins: a rail (pin_layer power, default met3; height pin_width power, default 1.5 um) on the outer
    # strip of the net's ring, across the full cell width, landed from the ring met1 with via arrays and pieces of the metals in
    # between (rail edge on the ring's inner edge: the rail never covers a device)
    CUT = {'via1': 'via', 'via2': 'via2', 'via3': 'via3'}

    def land(n, rl, xa, ya_, xb_, yb_):
        """met1 ring strip -> rail layer rl: via arrays of every level, pieces of the metals in between; pieces keep clear of
        other nets' shapes on those metals crossing the landing band"""
        levels = pdk.stack_levels('met1', rl)
        mids = [pdk.VIA[lv][2] for lv in levels][:-1]           # metals strictly between met1 and the rail layer
        # other nets' shapes on a middle metal cut the landing at that metal's spacing (rules m2.2, m3.2)
        cuts = sorted([(a - pdk.metal_s(lay), c + pdk.metal_s(lay)) for (lay, a, b2, c, d, nn) in g.rects
                       if lay in mids and nn not in (n, None) and b2 < yb_ + pdk.metal_s(lay) and d > ya_ - pdk.metal_s(lay)
                       and c > xa - pdk.metal_s(lay) and a < xb_ + pdk.metal_s(lay)])
        # shortest piece: one cut of every level with its enclosure, and the middle metals' minimum area
        land_min = max([pdk.r(pdk.VIA[lv][3]) + 2 * max(pdk._v(q) for q in pdk.VIA[lv][5] + pdk.VIA[lv][6]) for lv in levels]
                       + [pdk.metal_area(m) / (yb_ - ya_) for m in mids] + [0.0])
        pieces, x = [], xa
        for a, c in cuts:
            if a > x:
                pieces.append((x, min(a, xb_)))
            x = max(x, c)
        if x < xb_:
            pieces.append((x, xb_))
        for pa, pb in pieces:
            if pb - pa < land_min - 1e-9:
                continue
            for m in mids:
                g.r(m, pa, ya_, pb, yb_, n)
            for lv in levels:
                _, _, _, _, _, elo, ehi = pdk.VIA[lv]
                e = max(pdk._v(q) for q in elo + ehi)             # the larger enclosure on every side of the array
                g.varr(CUT[lv], pa + e, ya_ + e, pb - e, yb_ - e, net=n)

    rails_out = []       # (net, layer, y0, y1)
    for pn in PINS[cell]['power']:
        ring = [rg for rg in rings if rg[3] == pn]
        if not ring:
            raise SystemExit(f'no ring for power pin {pn}')
        kind, ya, yb, rnet, cs = ring[0]
        s0 = ya if cs == 'T' else yb - TW            # the outer (non-channel) strip
        RL, PWR_W = OPT['pwr_layer'][pn], OPT['pwr_h'][pn]
        top_cut = CUT[pdk.stack_levels('met1', RL)[-1]] if RL != 'met1' else None
        nv0 = sum(1 for q in g.rects if q[0] == top_cut and q[5] == pn)
        land(pn, RL, x0 + _S['pwr_land_inset'], s0 + RM1, x1 - _S['pwr_land_inset'], s0 + TW - RM1)
        ra, rb = (s0 + TW - PWR_W, s0 + TW) if cs == 'T' else (s0, s0 + PWR_W)   # bottom ring: rail goes down, top ring: up
        ra, rb = r3(ra), r3(rb)
        g.r(RL, 0.0, ra, WCELL, rb, pn)
        pins_out.append((pn, 'inputOutput', RL, (0.0, ra, _S['rail_pin_len'], rb)))
        rails_out.append((pn, RL, ra, rb))
        nv = sum(1 for q in g.rects if q[0] == top_cut and q[5] == pn) - nv0
        rep.append(f'  power pin {pn:5s}: {RL} rail y {ra:7.3f}-{rb:7.3f}' + (f', {nv} {top_cut}' if top_cut else ' (on the ring met1)'))
        for lo, hi in (row_b, row_t):                # power rails never over a device (diff + poly endcap)
            if ra < hi + DEV_HALO - 1e-6 and rb > lo - DEV_HALO + 1e-6:
                rep.append(f'  WARNING rail {pn} {ra:.3f}-{rb:.3f} over devices {lo - DEV_HALO:.3f}-{hi + DEV_HALO:.3f}')

    # per-net metal normalisation (same-net gaps below the spacing filled, minimum areas)
    import clean
    nfix = clean.normalize(g)
    if nfix:
        rep.append(f'  clean.normalize: {nfix} same-net fill / area rectangles')
    for (a, b2, c, d) in nw_rects:
        g.r('nwell', a, b2, c, d, None)
    if not lv:                                       # 5 V cell: hvi over both rings
        g.r('hvi', x0 - NWE - _S['hvi_ext_x'], yb0 - VSS_GAP / 2, x1 + NWE + _S['hvi_ext_x'], HTOP + NWE + _S['hvi_ext_top'], None)
    return g, rep, dict(W=WCELL, H=HTOP, span=span, track_y=track_y, pins=pins_out, diff_lab=diff_lab, rails=rails_out)


# ----------------------------------------------------------------------------- self-check (same-layer, different-net)
SPACE = {'poly': pdk.r('poly.s'), 'li1': pdk.metal_s('li1'), 'met1': pdk.metal_s('met1'), 'met2': pdk.metal_s('met2'), 'met3': pdk.metal_s('met3'), 'met4': pdk.metal_s('met4')}


# geometric pre-DRC of everything the generator draws (KLayout regions, merged per layer,
# net-independent: spacing = between AND inside polygons, i.e. notches), values = the sky130 rules read by pdk.r() from the rule
# file ilp/rules_sky130.json.  Device / guard-ring interiors are not in g (drawn by cadauto/gds.py); magic DRC on the
# GDS stays the final gate.
PRE_DRC = [   # (rule, layer, check, value, [layer2]); values via pdk.r() from ilp/rules_sky130.json
    ('li.1', 'li1', 'width', pdk.r('li.w')), ('li.3', 'li1', 'space', pdk.r('li.s')),
    ('m1.1', 'met1', 'width', pdk.r('m1.w')), ('m1.2', 'met1', 'space', pdk.r('m1.s')), ('m1.6', 'met1', 'area', pdk.r('m1.area')),
    ('m2.1', 'met2', 'width', pdk.r('m2.w')), ('m2.2', 'met2', 'space', pdk.r('m2.s')), ('m2.6', 'met2', 'area', pdk.r('m2.area')),
    ('m3.1', 'met3', 'width', pdk.r('m3.w')), ('m3.2', 'met3', 'space', pdk.r('m3.s')), ('m3.6', 'met3', 'area', pdk.r('m3.area')),
    ('ct.2', 'mcon', 'space', pdk.r('mcon.s')), ('m1.4', 'met1', 'enc', pdk.r('m1.mcon_enc'), 'mcon'),
    ('via.2', 'via', 'space', pdk.r('via1.s')), ('via.4a', 'met1', 'enc', pdk.r('m1.via1_enc'), 'via'),
    ('m2.4', 'met2', 'enc', pdk.r('m2.via1_enc'), 'via'),
    ('via2.2', 'via2', 'space', pdk.r('via2.s')), ('via2.4', 'met2', 'enc', pdk.r('m2.via2_enc'), 'via2'),
    ('m3.4', 'met3', 'enc', pdk.r('m3.via2_enc'), 'via2'),
    ('via2.1a', 'via2', 'size', pdk.r('via2.size')), ('via.1a', 'via', 'size', pdk.r('via1.size')), ('ct.1', 'mcon', 'size', pdk.r('mcon.size')),
    ('m4.1', 'met4', 'width', pdk.r('m4.w')), ('m4.2', 'met4', 'space', pdk.r('m4.s')), ('m4.4a', 'met4', 'area', pdk.r('m4.area')),
    ('via3.2', 'via3', 'space', pdk.r('via3.s')), ('via3.4', 'met3', 'enc', pdk.r('m3.via3_enc'), 'via3'),
    ('m4.3', 'met4', 'enc', pdk.r('m4.via3_enc'), 'via3'), ('via3.1', 'via3', 'size', pdk.r('via3.size')),
]
PRE_DRC_LAYERS = {r_[1] for r_ in PRE_DRC} | {r_[4] for r_ in PRE_DRC if len(r_) > 4}


def pre_drc(g):
    return [f'pre-DRC {name} {lay} {chk} {v}: {cnt} near ({x:.2f},{y:.2f})' for name, lay, chk, v, cnt, x, y in drc_rects(g.rects)]


def drc_rects(rects):
    """PRE_DRC on rects [(layer, x0, y0, x1, y1, ...)] (merged per layer, net-independent) -> [(rule, layer, check, value,
    count, x, y)], x / y = lower left of the violations' bounding box"""
    import klayout.db as kdb
    U = 1000
    reg = defaultdict(kdb.Region)
    for q in rects:
        lay, a, b, c, d = q[:5]
        reg[lay].insert(kdb.Box(int(round(a * U)), int(round(b * U)), int(round(c * U)), int(round(d * U))))
    for r in reg.values():
        r.merge()
    out = []
    for rule in PRE_DRC:
        name, lay, chk, v = rule[:4]
        r = reg.get(lay)
        if r is None or r.is_empty():
            continue
        dv = int(round(v * U))
        if chk == 'width':
            e = r.width_check(dv, False, kdb.Metrics.Euclidian)
        elif chk == 'space':
            e = r.space_check(dv, False, kdb.Metrics.Euclidian)
        elif chk == 'area':
            e = r.with_area(None, int(round(v * U * U)), False)
        elif chk == 'size':
            e = r.with_bbox_width(dv, dv + 1, True) + r.with_bbox_height(dv, dv + 1, True)
        else:   # enclosure of layer2 by layer: layer2 outside the metal, or inside but closer than v to its edge
            r2 = reg.get(rule[4])
            if r2 is None or r2.is_empty():
                continue
            e = (r2 - r)
            e = e + r.enclosing_check(r2, dv, False, kdb.Metrics.Projection).edges().extended_out(1) if not e.is_empty() else \
                r.enclosing_check(r2, dv, False, kdb.Metrics.Projection)
        cnt = e.count() if hasattr(e, 'count') else e.size()
        if cnt:
            bb = e.bbox()
            out.append((name, lay, chk, v, cnt, bb.left / U, bb.bottom / U))
    return out


def _covered(x0, y0, x1, y1, rects):
    """gap box fully covered by the union of rects (several fill pieces around a trunk count)"""
    import klayout.db as kdb
    U = 1000
    gap = kdb.Region(kdb.Box(round(x0 * U), round(y0 * U), round(x1 * U), round(y1 * U)))
    cov = kdb.Region()
    for q in rects:
        if q[0] < x1 and q[2] > x0 and q[1] < y1 and q[3] > y0:
            cov.insert(kdb.Box(round(q[0] * U), round(q[1] * U), round(q[2] * U), round(q[3] * U)))
    return (gap - cov).is_empty()


def self_check(g):
    errs = []
    by = defaultdict(list)
    for lay, a, b, c, d, n in g.rects:
        if lay in SPACE and n is not None:
            by[lay].append((a, b, c, d, n))
    for lay, rs in by.items():
        s = SPACE[lay]
        rs.sort()
        for i in range(len(rs)):
            a, b, c, d, n = rs[i]
            for j in range(i + 1, len(rs)):
                a2, b2, c2, d2, n2 = rs[j]
                if a2 > c + s:
                    break
                dx = max(a2 - c, a - c2, 0)
                dy = max(b2 - d, b - d2, 0)
                if n2 == n:
                    # same-net notch on metal -- two pieces of one net closer than the spacing without touching
                    # (merged polygon with a notch, m2.2 / m3.2 at the met3-trunk edge pins) unless a third piece fills the gap
                    if lay.startswith('met') and (dx > 1e-6 or dy > 1e-6) and dx < s - 1e-6 and dy < s - 1e-6 and \
                            (dx * dx + dy * dy) < (s - 1e-6) ** 2:
                        gx0, gx1 = (min(c, c2), max(a, a2)) if dx > 0 else (max(a, a2), min(c, c2))
                        gy0, gy1 = (min(d, d2), max(b, b2)) if dy > 0 else (max(b, b2), min(d, d2))
                        if not _covered(gx0, gy0, gx1, gy1, [q for q in rs if q[4] == n]):   # by the union of the net's pieces
                            errs.append(f'{lay} notch {n} ({a},{b};{c},{d}) ({a2},{b2};{c2},{d2})')
                    continue
                if (dx == 0 and dy == 0) or (dx < s - 1e-6 and dy < s - 1e-6 and (dx * dx + dy * dy) < (s - 1e-6) ** 2):
                    errs.append(f'{lay} {n}/{n2} ({a},{b};{c},{d}) ({a2},{b2};{c2},{d2})')
    try:
        errs += pre_drc(g)
    except ImportError:
        pass
    return errs


def drawing(cell, g, info):
    """the drawing list of the cell (format: cadauto/gds.py): CELL, device / guard-ring instances, rectangles, pins, net labels"""
    o = [f'# {CELLNAME[cell]} (generated by gen_cell.py)',
         '#   N and P devices in own guard rings, routing channel between the rings, met3 power rails.',
         f'CELL {CELLNAME[cell]}']
    o += g.insts
    seen = set()
    for lay, a, b, c, d, n in g.rects:
        key = (lay, a, b, c, d)
        if key in seen:
            continue
        seen.add(key)
        o.append(f'RECT {lay} {a} {b} {c} {d}')
    pinfo = {}          # pin direction = netlist PININFO (I / O / B)
    for ln in open(f'{CELLNAME[cell]}.sp'):
        if ln.startswith('*.PININFO'):
            pinfo = {k: {'I': 'input', 'O': 'output', 'B': 'inputOutput'}[v] for k, v in (x.split(':') for x in ln.split()[1:])}
    for n0, typ, lay, (x0, y0, x1, y1) in info['pins']:
        n = PIN_NAME[cell].get(n0, n0)
        o.append(f'PIN {n} {pinfo.get(n0, typ)} {lay} {r3(x0)} {r3(y0)} {r3(x1)} {r3(y1)}')
    # internal net labels: one per net per channel on the trunk centre, on the text layer (not a connectivity
    # layer: a met2 label in the top cell would be taken as a PORT by LVS -> pin mismatch)
    pins = {pn for pn, *_ in info['pins']}
    nl = 0
    for n, (a, c) in sorted(info['span'].items()):
        if n in pins or n not in info['track_y']:
            continue
        a_ = max(a, _S['label_min_x'])
        o.append(f'LABEL text {r3(a_ + (c - a_) / 2)} {r3(info["track_y"][n])} R0 {n}')
        nl += 1
    for n, (x, y) in sorted(info.get('diff_lab', {}).items()):
        o.append(f'LABEL text {r3(x)} {r3(y)} R90 {n}')
        nl += 1
    print(f'  internal net labels: {nl}')
    return '\n'.join(o) + '\n'
