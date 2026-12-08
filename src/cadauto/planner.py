"""planner.py -- netlist -> floorplan of one cell, and the driver of the layout engine (gen_cell).
Cell layout: the NMOS devices in one guard ring, the PMOS devices in another, the routing channel between the two rings.
plan():  netlist + W / L / nf overrides -> floorplan (devices in signal order, P / N fingers aligned, shared diffusion, pins)
draw():  gen_cell.build (CP-SAT placement + tracks, CP-SAT channel routing, rings, met3 rails, pins, spacing self-check)
         -> the cell's drawing list (rectangles, devices, guard rings, pins), drawn into GDS by cadauto.gds
solve(): plan + draw"""
import math, os, re, sys
from collections import defaultdict
from . import GEN
sys.path.insert(0, GEN)
import gen_cell as M                                                    # noqa: E402
import pdk                                                              # noqa: E402

SUBD = os.environ.get('ILP_SUBD', os.path.join(os.path.dirname(os.path.dirname(GEN)), 'examples', 'netlist'))   # input subckt folder (<cell>.sp)


def _subckt(cell, sp=None):
    """(ports, pininfo, body lines) of <cell> from its subckt file (<ILP_SUBD>/<cell>.sp unless sp is given)"""
    src = sp or f'{SUBD}/{cell}.sp'
    txt = open(src).read().replace('\n+', ' ')
    m = re.search(r'^\.SUBCKT\s+%s\s+(.*)$' % re.escape(cell), txt, re.M | re.I)
    body = txt[m.end():txt.upper().find('.ENDS', m.end())]
    pinfo = dict(x.split(':') for l in re.findall(r'^\*\.PININFO(.*)$', txt, re.M) for x in l.split())   # every PININFO line
    return src, m.group(1).split(), pinfo, body.split('\n')


def _flat(cell, nmap, prefix, out, sp=None, rc=None):
    """transistors of <cell> with nets mapped by nmap (child port -> parent net); sub-cell instances expanded recursively
    (hierarchical netlists are laid out flat): device name <inst>_<dev>, internal net <inst>_<net>"""
    _, ports, _, lines = _subckt(cell, sp)
    net = lambda n: nmap.get(n, (prefix + n) if prefix else n)
    for ln in lines:
        t = ln.split()
        if not t:
            continue
        if t[0][0] in 'Mm':
            p = {k.upper(): v for k, v in (x.split('=') for x in t[6:])}
            out.append(dict(name=prefix + t[0][1:], d=net(t[1]), g=net(t[2]), s=net(t[3]), b=net(t[4]), model=t[5],
                            w=M.num(p['W']) * int(float(p.get('M', '1'))), l=M.num(p['L'])))
        elif t[0][0] in 'Xx':
            pos = [x for x in t[1:] if '=' not in x and x != '/']
            master = pos[-1]; conn = pos[:-1]
            cports = _subckt(master)[1]
            if len(cports) != len(conn):
                raise SystemExit(f'{cell}: instance {t[0]} of {master}: {len(conn)} nets for {len(cports)} ports')
            _flat(master, {cp: net(c) for cp, c in zip(cports, conn)}, prefix + t[0][1:] + '_', out, rc=rc)
        elif t[0][0] in 'Rr' and rc is not None:
            # poly resistors, collected only when rc is given (bulk = substrate VSS)
            p = {k.lower(): v for k, v in (x.split('=') for x in t[4:] if '=' in x)}
            model = re.search(r'\$\[(\S+)\]', ln).group(1)
            rc.append(dict(name=prefix + t[0][1:], a=net(t[1]), b=net(t[2]), body='VSS', model=model, w=round(M.num(p['w']), 4), l=round(M.num(p['l']), 4),
                           line=ln))
        elif t[0][0] in 'RrCc':
            raise SystemExit(f'{cell}: {t[0]} -- resistors / capacitors are not supported (MOSFETs only)')


def read_netlist(cell, sp=None, overrides=None, rc=None, fwmax=5.0):
    """(source file, ports, pininfo, devices, matched pairs) of <cell>; matched pairs split into units"""
    src, ports, pinfo, _ = _subckt(cell, sp)
    ov = overrides or {}
    flat = []
    _flat(cell, {p: p for p in ports}, '', flat, sp, rc=rc)
    devs = {}
    for d in flat:
        o = ov.get(d['name'], {})
        devs[d['name']] = dict(d, w=o.get('w', d['w']), l=o.get('l', d['l']), nf_ov=int(o['nf']) if 'nf' in o else None)
    rails = {p for p in ports if pinfo.get(p) == 'B'} | {d['b'] for d in devs.values()}
    pairs = split_match(src, cell, devs, rails, fwmax)
    return src, ports, pinfo, devs, pairs


def _units_ok(w, n):
    wu = w / n
    return abs(round(wu / pdk.GRID) * pdk.GRID - wu) < 1e-9 and wu >= pdk.r('mos.w') - 1e-9


def auto_pattern(w, fwmax):
    """ABBA repeated, one finger per unit: as many units per device as the fingers W takes at fwmax (even, >= 2); fewer
    when W / units is off the grid or below the minimum width; None when not even 2 units fit"""
    nf = max(2, math.ceil(w / fwmax - 1e-9))
    nf += nf % 2
    for n in range(nf, 1, -2):
        if _units_ok(w, n):
            return 'ABBA' * (n // 2)
    return None


def find_pairs(devs, rails):
    """matched pairs found in the netlist: two devices with the same model, W, L and body that form
      a differential pair  (the same source, not a rail: a tail node fed from a rail by a device outside the pair;
                           different gates and drains),
      a current mirror     (the same gate and source, one of them diode-connected; the diode device is A),
      a cross-coupled pair (each gate on the other's drain).
    A device joins at most one pair (rules in this order); a candidate group of more than two devices is left alone."""
    key = lambda d: (d['model'], round(d['w'], 4), round(d['l'], 4), d['b'])
    names = sorted(n for n in devs if not (devs[n]['d'] in rails and devs[n]['s'] in rails))   # not dummies / tie-offs
    used, pairs = set(), []

    def take(cands, rule):
        for a, b in cands:
            if a not in used and b not in used:
                used.update((a, b))
                pairs.append((a, b, rule))
    def tail_fed(t, pair):
        # a real tail: a device outside the pair with one S/D on the tail node and the other on a rail
        return any(n not in pair and t in (devs[n]['d'], devs[n]['s'])
                   and ({devs[n]['d'], devs[n]['s']} - {t}) & rails for n in names)
    grp = defaultdict(list)
    for n in names:
        if devs[n]['s'] not in rails:
            grp[(key(devs[n]), devs[n]['s'])].append(n)
    take([tuple(g) for g in grp.values() if len(g) == 2 and devs[g[0]]['g'] != devs[g[1]]['g']
          and devs[g[0]]['d'] != devs[g[1]]['d'] and tail_fed(devs[g[0]]['s'], g)], 'differential pair')
    grp = defaultdict(list)
    for n in names:
        grp[(key(devs[n]), devs[n]['g'], devs[n]['s'])].append(n)
    take([tuple(sorted(g, key=lambda x: devs[x]['d'] != devs[x]['g'])) for g in grp.values() if len(g) == 2
          and devs[g[0]]['d'] != devs[g[1]]['d'] and any(devs[x]['d'] == devs[x]['g'] for x in g)], 'current mirror')
    take([(a, b) for k, a in enumerate(names) for b in names[k + 1:]
          if key(devs[a]) == key(devs[b]) and devs[a]['g'] == devs[b]['d'] and devs[b]['g'] == devs[a]['d']
          and devs[a]['d'] != devs[a]['g']], 'cross-coupled pair')
    return pairs


def split_match(src, cell, devs, rails=(), fwmax=5.0):
    """matched pairs -> common-centroid units.  Comment lines inside the .SUBCKT of <cell>:
      (none)              pairs found automatically (find_pairs)
      *.MATCH <A> <B>     this pair is matched (any rule; the same model, W, L and body); its devices leave the automatic search
      *.NOMATCH           no automatic pairs (only the *.MATCH pairs)
      *.DUMMY <A> <B> <L> <R>   dummies L and R at the left / right end of the matched pair A / B: the same model, L and body
                          as the pair and W = one unit of it; the group L, units, R stands together in one row
    Each device of a pair is split into n unit devices of W / n (<dev>_u0 .. ; same nets, L, model; n from auto_pattern)
    -> devs[unit]['match'] = (group, 'A' | 'B', index, position in the pattern).  The placement ILP puts the units of a group
    in one row in the pattern order with equal centroids (ilp/place.py, match=).  The units of one device are parallel
    devices: the LVS source written by write_sp lists the units, netgen also matches the original netlist (parallel MOS
    reduction).  Returns [(devA, devB, pattern, rule)]"""
    txt = open(src).read()
    m = re.search(r'^\.SUBCKT\s+%s\b(.*?)^\.ENDS' % re.escape(cell), txt, re.M | re.S | re.I)
    if not m:
        return []
    body = m.group(1)
    key = lambda d: (d['model'], round(d['w'], 4), round(d['l'], 4), d['b'])

    def dev(n, tag):                                  # netlist name (MN1) or device name (N1)
        for c in (n, n[1:] if n[:1].upper() == 'M' else None):
            if c in devs:
                return c
        raise SystemExit(f'{cell}: {tag} {n}: no such device (devices: {", ".join(sorted(devs))})')
    dums = []
    for ln in re.findall(r'^\*\.DUMMY\b(.*)$', body, re.M):
        t = ln.split()
        if len(t) != 4:
            raise SystemExit(f'{cell}: *.DUMMY{ln}: give the matched pair and the two dummies (left, right), '
                             'e.g. *.DUMMY MN1 MN2 MD1 MD2')
        dums.append((ln, [dev(x, '*.DUMMY') for x in t]))
    dset = [x for _, t in dums for x in t[2:]]
    if len(dset) != len(set(dset)):
        raise SystemExit(f'{cell}: *.DUMMY: a dummy can serve one pair only')
    todo, used = [], set()
    for ln in re.findall(r'^\*\.MATCH\b(.*)$', body, re.M):
        t = ln.split()
        if len(t) != 2:
            raise SystemExit(f'{cell}: *.MATCH{ln}: give two devices, e.g. *.MATCH MN1 MN2')
        a, b = dev(t[0], '*.MATCH'), dev(t[1], '*.MATCH')
        if a == b or {a, b} & used or {a, b} & set(dset):
            raise SystemExit(f'{cell}: *.MATCH{ln}: a device can be in one pair only')
        if key(devs[a]) != key(devs[b]):
            raise SystemExit(f'{cell}: *.MATCH{ln}: {a} and {b} differ in model, W, L or body '
                             f'({key(devs[a])} / {key(devs[b])})')
        p = auto_pattern(devs[a]['w'], fwmax)
        if not p:
            raise SystemExit(f'{cell}: *.MATCH{ln}: W {devs[a]["w"]:g} cannot be split into 2 units of at least the minimum width')
        used.update((a, b))
        todo.append((a, b, p, '*.MATCH'))
    if not re.search(r'^\*\.NOMATCH\b', body, re.M):
        for a, b, rule in find_pairs({n: d for n, d in devs.items() if n not in used and n not in dset}, set(rails)):
            p = auto_pattern(devs[a]['w'], fwmax)
            if p:
                todo.append((a, b, p, rule))
    for ln, (a, b, l_, r_) in dums:                   # dummies: one unit each, at the ends of their pair's row
        k = next((i for i, q in enumerate(todo) if {q[0], q[1]} == {a, b}), None)
        if k is None:
            raise SystemExit(f'{cell}: *.DUMMY{ln}: {a} / {b} is not a matched pair (pairs: '
                             + (', '.join(f'{q[0]} / {q[1]}' for q in todo) or 'none') + ')')
        if l_ == r_ or {l_, r_} & {a, b} or {l_, r_} & {x for q in todo for x in q[:2]}:
            raise SystemExit(f'{cell}: *.DUMMY{ln}: the dummies must be two other devices, not in a matched pair')
        wu = devs[a]['w'] / todo[k][2].count('A')
        for x in (l_, r_):
            d = devs[x]
            if (d['model'], round(d['l'], 4), d['b']) != (devs[a]['model'], round(devs[a]['l'], 4), devs[a]['b']) \
                    or abs(d['w'] - wu) > 1e-6:
                raise SystemExit(f'{cell}: *.DUMMY{ln}: {x} must be one unit of {a} / {b}: {devs[a]["model"]} W={wu:g}u '
                                 f'L={devs[a]["l"]:g}u, body {devs[a]["b"]} ({x}: {d["model"]} W={d["w"]:g}u L={d["l"]:g}u, '
                                 f'body {d["b"]})')
        devs[l_].update(dummy=(k, 'L'), nf_ov=1)
        devs[r_].update(dummy=(k, 'R'), nf_ov=1)
        todo[k] = todo[k][:3] + (f'{todo[k][3]}, dummies {l_} {r_}',)
    for k, (a, b, p, how) in enumerate(todo):
        nu = p.count('A')
        pos = {'A': [i for i, c in enumerate(p) if c == 'A'], 'B': [i for i, c in enumerate(p) if c == 'B']}
        for role, n in zip('AB', (a, b)):
            d = devs.pop(n)
            for i in range(nu):
                devs[f'{n}_u{i}'] = dict(d, name=f'{n}_u{i}', w=d['w'] / nu, nf_ov=None, match=(k, role, i, pos[role][i]), unit_of=n)
    return todo


def write_sp(fn, cell, ports, pinfo, devs, note=''):
    lines = [f'M{n} {d["d"]} {d["g"]} {d["s"]} {d["b"]} {d["model"]} W={d["w"]:g}u L={d["l"]:g}u M=1' for n, d in devs.items()]
    open(fn, 'w').write(f'* {cell} -- LVS source written by cadauto.planner {note}\n.SUBCKT {cell} {" ".join(ports)}\n'
                        f'*.PININFO {" ".join(f"{k}:{v}" for k, v in pinfo.items())}\n' + '\n'.join(lines) + '\n.ENDS\n')


def _sd(nf, j, swap, d):
    """net of S/D stripe j (0..nf) of device d, as gen_cell draws it (swap only for nf = 1)"""
    if swap and nf == 1:
        return d['d'] if j == 0 else d['s']
    return d['s'] if j % 2 == 0 else d['d']


def chain_ok(names, devs, fingers):
    """can these devices sit in one shared-diffusion slot (same finger width / L, matching nets at every joint)?"""
    fw = lambda n: devs[n]['w'] / fingers[n]
    if any(abs(fw(a) - fw(b)) > 1e-6 or abs(devs[a]['l'] - devs[b]['l']) > 1e-9 for a, b in zip(names, names[1:])):
        return False
    ends = [((False, True) if fingers[n] == 1 else (False,)) for n in names]
    def rec(k, prev_right):
        if k == len(names):
            return True
        n = names[k]; nf = fingers[n]
        for sw in ends[k]:
            if prev_right is None or _sd(nf, 0, sw, devs[n]) == prev_right:
                if rec(k + 1, _sd(nf, nf, sw, devs[n])):
                    return True
        return False
    return rec(0, None)


def plan(cell, sp=None, overrides=None, fwmax=5.0, out_left=False, lay_cell=None, pin_side=None, layout=None):
    """stage-based planner:
    stage  = the devices driving one output node: all devices whose drain / source touches it, plus the devices behind a private
             series node (a net only between two devices of one type, not a gate, not a port: NAND / NOR stacks)
    slots  = per stage one P slot and one N slot (the stage devices as one shared-diffusion tuple when the nets allow it, else
             consecutive single slots), stages ordered by logic level from the inputs; neighbouring stages merge their supply
             diffusion when the edge devices allow it (same fw / L, even fingers)
    P slots go in the PMOS ring, N slots in the NMOS ring (PMOS on top unless settings pmos_top false or FIRST_PTOP=0)"""
    src, ports, pinfo, devs, pairs = read_netlist(cell, sp, overrides, fwmax=fwmax)
    kind = lambda d: 'P' if d['model'].startswith('pfet') else 'N'
    bodies = {d['b'] for d in devs.values()}
    missing = [p for p in ports if p not in pinfo]
    if missing:                                         # no PININFO for some ports: B = device body, I = only on gates, O = rest
        gates_ = {d['g'] for d in devs.values()}; sd_ = {t for d in devs.values() if not d['g'] == d['s'] == d['b'] for t in (d['d'], d['s'])}   # antenna diodes do not count
        for p in missing:
            pinfo[p] = 'B' if p in bodies else ('I' if p in gates_ and p not in sd_ else 'O')
    power = [p for p in ports if pinfo.get(p) == 'B' and p in bodies]                    # supplies = device bodies (isn is a signal)
    inputs = [p for p in ports if pinfo.get(p) == 'I']
    outputs = [p for p in ports if pinfo.get(p) == 'O' or (pinfo.get(p) == 'B' and p not in bodies)]
    gates = {d['g'] for d in devs.values()}
    sdu = defaultdict(list)
    for n, d in devs.items():
        for t in (d['d'], d['s']):
            sdu[t].append(n)
    private = {t for t, us in sdu.items() if t not in power and t not in ports and t not in gates and len(us) == 2
               and kind(devs[us[0]]) == kind(devs[us[1]])}
    # stage of every device = its output node (series devices follow the partner behind their private node)
    def outnode(n):
        d = devs[n]
        cand = [t for t in (d['d'], d['s']) if t not in power and t not in private]
        return cand[0] if cand else None
    stage_of = {}
    for n in devs:
        o = outnode(n)
        if o is not None:
            stage_of[n] = o
    for _ in range(4):
        for n in devs:
            if n not in stage_of:
                d = devs[n]
                for t in (d['d'], d['s']):
                    if t in private:
                        m = next(x for x in sdu[t] if x != n)
                        if m in stage_of:
                            stage_of[n] = stage_of[m]
    for n in devs:
        stage_of.setdefault(n, n)
    for n, d in devs.items():                       # the units of one matched group (+ its dummies) form one stage (one slot)
        if d.get('match') or d.get('dummy'):
            stage_of[n] = f'MATCH{(d.get("match") or d.get("dummy"))[0]}'
    stages = defaultdict(list)
    for n in sorted(devs):
        stages[stage_of[n]].append(n)
    # signal order: depth-first walk from the stages driven by the inputs along gate connections (keeps chains contiguous),
    # the stages driving output ports last; level = walk depth (report only)
    succ = {st: sorted({stage_of[m] for m in devs if devs[m]['g'] == st and stage_of[m] != st}) for st in stages}
    start = sorted({stage_of[n] for n in devs if devs[n]['g'] in inputs})
    order, seen, depth = [], set(), {}
    def walk(st, dd):
        if st in seen:
            return
        seen.add(st); depth[st] = dd
        if st not in outputs:
            order.append(st)
        for nx in succ[st]:
            walk(nx, dd + 1)
    for st in start:
        walk(st, 0)
    order += [st for st in sorted(stages) if st in outputs and st in seen]
    order += [st for st in sorted(stages) if st not in seen and st not in inputs]
    order = [st for st in sorted(stages) if st in inputs] + order     # stages on an input net (antenna diodes) first, next to the input
    order = list(dict.fromkeys(order))                                # a stage named after an input net was listed twice
    level = lambda st: depth.get(st, -1)
    # fingers: per stage ONE finger count for P and N (fingers aligned in the column): nf from the widest stage device,
    # fw <= fwmax, 5 nm grid, nf even when > 1; a device whose W / nf is off the grid gets its own count
    fingers = {}
    def nf_for(w, base):
        return next(q for q in range(base, base * 8 + 2) if (q == 1 or q % 2 == 0) and abs(round(w / q / 0.005) * 0.005 - w / q) < 1e-9)
    for st in order:
        mem = stages[st]
        base = max(1, math.ceil(max(devs[n]['w'] for n in mem) / fwmax - 1e-9))
        try:
            nf = next(q for q in range(base, base * 8 + 2) if (q == 1 or q % 2 == 0)
                      and all(abs(round(devs[n]['w'] / q / 0.005) * 0.005 - devs[n]['w'] / q) < 1e-9 and devs[n]['w'] / q >= 0.42 for n in mem))
        except StopIteration:
            nf = None
        for n in mem:
            w = devs[n]['w']
            fingers[n] = devs[n]['nf_ov'] or (nf if nf else nf_for(w, max(1, math.ceil(w / fwmax - 1e-9))))
    # series chains first in supply -> output order, parallel devices around the shared output
    def row_order(mem):
        if len(mem) < 2:
            return mem
        sup = [n for n in mem if devs[n]['s'] in power or devs[n]['d'] in power]
        rest = [n for n in mem if n not in sup]
        return sup[:1] + rest + sup[1:]
    stage_slots = []
    for st in order:
        cell_slots = {}
        for k in 'PN':
            mem = row_order([n for n in stages[st] if kind(devs[n]) == k])
            if len(mem) > 1 and (chain_ok(mem, devs, fingers) or st.startswith('MATCH')):   # matched units: one slot (same block)
                cell_slots[k] = [tuple(mem)]
            else:
                cell_slots[k] = list(mem)
        n_ = max(len(cell_slots['P']), len(cell_slots['N']), 1)
        for k in 'PN':
            cell_slots[k] += [None] * (n_ - len(cell_slots[k]))
        stage_slots.append((st, cell_slots))
    is_lvd = lambda n: devs[n]['model'].endswith('01v8')
    if len({is_lvd(n) for n in devs}) > 1:
        raise SystemExit(f'{cell}: 1.8 V and 5 V devices mixed -- one cell holds one device type only (all 01v8 or all g5v0d10v5)')
    lv = all(is_lvd(n) for n in devs)
    sP, sN = [], []                                  # one P slot over one N slot per column; neighbours merge shared diffusion
    for st, cs in stage_slots:
        for p, q in zip(cs['P'], cs['N']):
            if sP and p and q and sP[-1] and sN[-1]:
                tp = (sP[-1] if isinstance(sP[-1], tuple) else (sP[-1],)) + (p if isinstance(p, tuple) else (p,))
                tn = (sN[-1] if isinstance(sN[-1], tuple) else (sN[-1],)) + (q if isinstance(q, tuple) else (q,))
                if chain_ok(list(tp), devs, fingers) and chain_ok(list(tn), devs, fingers):   # nets match at the joint
                    sP[-1], sN[-1] = tp, tn
                    continue
            sP.append(p); sN.append(q)
    supply = next((d['b'] for d in devs.values() if kind(d) == 'P'), power[0])
    ground = next((d['b'] for d in devs.values() if kind(d) == 'N'), power[-1])
    ptop = (os.environ['CELLGEN_FIRST_PTOP'] != '0' if os.environ.get('CELLGEN_FIRST_PTOP')    # FIRST_PTOP over settings
            else bool(pdk.cell_value(pdk.SETTINGS, 'pmos_top', cell, True)))
    blk = dict(name='b0', lv=lv, supply=supply)
    blk.update(bot=('N', sN), top=('P', sP)) if ptop else blk.update(bot=('P', sP), top=('N', sN))
    P = dict(cell=cell, lay_cell=lay_cell or cell, src=src, ports=ports, pinfo=pinfo, devs=devs, power=power, inputs=inputs,
             outputs=outputs, stages=[(st, stages[st], level(st)) for st in order], fingers=fingers, slots_P=sP, slots_N=sN,
             supply=supply, ground=ground, is_lv=lv, out_left=out_left)
    P['fp'] = dict(supply=supply, ground=ground, out_right=not out_left, blocks=[blk])
    if layout:                                    # route_layer / route_width / pin_layer / pin_width (gen_cell.layout_options)
        P['fp'].update(layout)
    mg = defaultdict(lambda: ([], [], [], [None, None]))   # matched groups ([A units], [B units], [units in pattern order],
    for n, d in sorted(devs.items(), key=lambda t: (t[1].get('match') or (0, '', 0, 0))[3]):   # [left, right dummy]) -> ILP
        if d.get('match'):
            g_ = mg[d['match'][0]]
            g_[0 if d['match'][1] == 'A' else 1].append(n)
            g_[2].append(n)
    for n, d in devs.items():
        if d.get('dummy'):
            mg[d['dummy'][0]][3][0 if d['dummy'][1] == 'L' else 1] = n
    if mg:
        P['match'] = [mg[k] for k in sorted(mg)]
        P['match_pairs'] = pairs
        P['fp'] = dict(P['fp'], match=P['match'])
    if pin_side:                       # per-pin edge, L / R / LR (both edges); pins not named keep the default sides
        sides = {n: (pin_side.get(n) or ('R' if (n in outputs and not out_left) else 'L')) for n in inputs + outputs}
        bad = [n for n in pin_side if n not in sides]
        if bad:
            raise SystemExit(f'--pin / pin_side: not a signal pin of {cell}: {bad} (signal pins {inputs + outputs})')
        bad = {n: v for n, v in sides.items() if v not in ('L', 'R', 'LR')}
        if bad:
            raise SystemExit(f'--pin / pin_side: {bad}: the edge is L, R or LR')
        P['fp'] = dict(P['fp'], out_right=False, right_pins=[n for n, v in sides.items() if v == 'R'],
                       both_pins=[n for n, v in sides.items() if v == 'LR'])
        P['pin_side'] = sides
    return P


def device_params(P):
    """{instance: [(param, type, value)]} as the rule engine draws them (w total, fw, l, fingers)"""
    out = {}
    for n, d in P['devs'].items():
        nf = P['fingers'][n]
        out[n] = [('w', 'string', f'{d["w"]:g}u'), ('fw', 'string', f'{d["w"] / nf:g}u'), ('l', 'string', f'{d["l"]:g}u'),
                  ('fingers', 'float', f'{float(nf)}')]
    return out


def report(P):
    fw = lambda n: P['devs'][n]['w'] / P['fingers'][n]
    return '\n'.join([
        f'PLAN {P["cell"]} -> {P["lay_cell"]}: {len(P["devs"])} devices',
        '  stages (signal order): ' + ' | '.join(f"L{l}:{st}={'/'.join(m)}" for st, m, l in P['stages']),
        '  fingers: ' + ', '.join(f'{n} {P["fingers"][n]}x{fw(n):g}u/L{P["devs"][n]["l"]:g}' for n in P['devs']),
        f'  P slots {P["slots_P"]}', f'  N slots {P["slots_N"]}',
        '  matched (common centroid): ' + ('; '.join(f'{a} / {b} {p} ({how})' for a, b, p, how in P.get('match_pairs', [])) or 'none'),
        f'  supply {P["supply"]} ground {P["ground"]} lv {P["is_lv"]} pins I {P["inputs"]} O {P["outputs"]} B {P["power"]}'
        + (f' sides {P["pin_side"]}' if P.get('pin_side') else '')])


def draw(P, workdir, key='AUTO'):
    """-> (drawing list, engine report lines, self-check errors); writes <workdir>/<lay_cell>.sp (= LVS source).
    The plan goes to the engine (gen_cell.build): CP-SAT placement + tracks, CP-SAT channel routing, drawing."""
    import io, contextlib
    cwd = os.getcwd(); os.makedirs(workdir, exist_ok=True); os.chdir(workdir)
    try:
        write_sp(f'{P["lay_cell"]}.sp', P['lay_cell'], P['ports'], P['pinfo'], P['devs'])
        M.FINGERS.update(P['fingers']); M.CELLNAME[key] = P['lay_cell']
        M.PINS[key] = dict(power=P['power'], outputs=P['outputs'], inputs=P['inputs']); M.PIN_NAME[key] = {}
        M.FP[key] = dict(P['fp'])
        with contextlib.redirect_stdout(io.StringIO()):
            g, rep, info = M.build(key)
        P['last_info'] = info                              # pins / size of the drawn cell
        xs = [q[1] for q in g.rects] + [q[3] for q in g.rects]; ys = [q[2] for q in g.rects] + [q[4] for q in g.rects]
        rep = [f'  layout {max(xs) - min(xs):.2f} x {max(ys) - min(ys):.2f} um ({(max(xs) - min(xs)) * (max(ys) - min(ys)):.0f} um2)'] + rep
        errs = M.self_check(g)
        il = M.drawing(key, g, info)
    finally:
        os.chdir(cwd)
    return il, rep, errs


# ----------------------------------------------------------------------------- solve
def solve(cell, W, **plan_kw):
    """plan + draw of <cell> in <W>/work -> dict(P, il, rep, errs, area) or dict(error)"""
    try:
        P = plan(cell, **plan_kw)
        il, rep, errs = draw(P, os.path.join(W, 'work'))
    except SystemExit as e:
        return dict(error=str(e)[:300])
    m = re.search(r'layout ([\d.]+) x ([\d.]+) um', '\n'.join(rep))
    return dict(P=P, il=il, rep=rep, errs=errs, area=float(m.group(1)) * float(m.group(2)) if m else float('inf'))
