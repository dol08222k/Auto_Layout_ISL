"""pdk.py -- the one place for layout numbers.

Tables, nothing else in the generator may carry a geometry constant:
  RULE          which sky130 DRC rule each generator key uses, by its name in the SkyWater periphery rules
                (https://skywater-pdk.readthedocs.io/en/main/rules/periphery.html); the values are only in the rule file
                ilp/rules_sky130.json (all periphery rules) and r(key) reads them from there
  STYLE         layout style on top of the minimums (2 cuts per via level, met3 trunks, ring / rail widths, margins ...)
  PCELL         sky130_fd_pr MOSFET geometry
  LAYER         GDS layer / datatype of every drawn layer
Derived geometry (via pads, track pitch, contact pads) is computed from these by the functions below, never typed in."""
import json, math, os

_HERE = os.path.dirname(os.path.abspath(__file__))

# ----------------------------------------------------------------------------- sky130 DRC rules
# rule file ilp/rules_sky130.json -- the only place a rule value is written; RULE_VALUES: rule name -> number (um / um^2)
RULES_FILE = os.path.join(_HERE, 'ilp', 'rules_sky130.json')
RULE_VALUES = {k: e['value'] for k, e in json.load(open(RULES_FILE))['rules'].items()
               if isinstance(e, dict) and isinstance(e.get('value'), (int, float))}

# generator key -> SkyWater rule name
RULE = {
    # poly / licon / npc
    'poly.w':               'poly.1a',      'poly.s':               'poly.2',
    'poly.endcap':          'poly.8',       'poly.diff_s':          'poly.4',
    'licon.size':           'licon.1',      'licon.s':              'licon.2',
    'licon.poly_enc':       'licon.8',      'licon.poly_enc2':      'licon.8a',
    'licon.diff_enc':       'licon.5a',     'licon.diff_enc2':      'licon.5c',
    'licon.npc_enc':        'licon.15',     'licon.polycon_diff_s': 'licon.14',
    'licon.polycon_psdm_s': 'licon.9',
    'licon.tap_enc2':       'licon.7',
    'npc.w':                'npc.1',        'npc.s':                'npc.2',
    # li / mcon
    'li.w':                 'li.1',         'li.s':                 'li.3',
    'li.licon_enc2':        'li.5',         'li.area':              'li.6',
    'mcon.size':            'ct.1',         'mcon.s':               'ct.2',
    # met1 / via1
    'm1.w':                 'm1.1',         'm1.s':                 'm1.2',         'm1.area':              'm1.6',
    'm1.mcon_enc':          'm1.4',         'm1.mcon_enc2':         'm1.5',
    'via1.s':               'via.2',
    'm1.via1_enc':          'via.4a',       'm1.via1_enc2':         'via.5a',
    # met2 / via2
    'm2.w':                 'm2.1',         'm2.s':                 'm2.2',         'm2.area':              'm2.6',
    'm2.via1_enc':          'm2.4',         'm2.via1_enc2':         'm2.5',
    'via2.size':            'via2.1a',      'via2.s':               'via2.2',
    'm2.via2_enc':          'via2.4',       'm2.via2_enc2':         'via2.5',
    # met3
    'm3.w':                 'm3.1',         'm3.s':                 'm3.2',         'm3.area':              'm3.6',
    'm3.via2_enc':          'm3.4',
    # via3 / met4
    'via3.s':               'via3.2',
    'm3.via3_enc':          'via3.4',       'm3.via3_enc2':         'via3.5',
    'm4.w':                 'm4.1',         'm4.s':                 'm4.2',
    'm4.via3_enc':          'm4.3',
    # diffusion / implants / wells
    'mos.w':                'difftap.2',
    'diff.w':               'difftap.1',    'diff.s':               'difftap.3',
    'sdm.w':                'n/psd.1',      'sdm.s':                'n/psd.2',      'sdm.diff_enc':         'n/psd.5a',
    'nwell.w':              'nwell.1',      'nwell.pdiff_enc':      'difftap.8',    'nwell.ndiff_s':        'difftap.9',
    'hvi.s':                'hvi.2a',
    # exact sizes (not minimums)
    'via1.size':            'via.1a',       'via3.size':            'via3.1',       'm4.area':              'm4.4a',
}

# ----------------------------------------------------------------------------- layout style (on top of the minimums)
STYLE = {
    'cuts': 2,                 # every via level: 2 cuts
    'trunk_layer': 'met3',     # channel trunks on met3 (wide, low resistance)
    'stub_layer': 'met1',      # device -> trunk stubs, P and N the same layer / width (P/N delay symmetry)
    'stub_w': 0.23,            # met1 stub = S/D stripe met1 width, one signal width everywhere
    'pin_layer': 'met2',       # cell-edge signal pins
    'pin_len': 0.40,           # edge pin depth
    'pin_w': 0.28,             # edge pin height (0.28 = 2 x met2 min)
    'rail_w': 2.00,            # power rail height when settings.json / --pin-width power give none (>= ring_w)
    'ring_w': 0.60,            # guard-ring strip
    'ch_margin': 0.25,         # ring strip -> first / last track edge
    # cell construction (margins over the minimums, reason per entry)
    'ring_li_w': 0.52,         # li1 frame on the ring strip centre line (= FGR li width)
    'nwell_ext': 0.40,         # nwell beyond the N+ ring (difftap.10a 0.18 + margin)
    'out_gap': 0.60,           # diff (outer side) -> ring strip: hvdifftap 0.37 + margin
    'dev_halo': 0.33,          # power rail never closer than this to a device (diff + poly endcap)
    'gc_zone': 1.25,           # diff (channel side) -> ring strip: gate licon end 0.88 + licon.9 / n/psd.5a 0.235 + margin
    'colgap_hv': 0.40,         # 5 V diff to diff between devices: 0.30 + 0.10
    'vss_gap': 0.46,           # 5 V cells: hvi edge half of this below the bottom ring (hvdifftap.22 / .23 0.18 + margin)
    'colgap_lv': 0.50,         # 1.8 V diff to diff between devices: diff 0.27, psd.2 0.38 + margin
    'x0': 1.60,                # left edge of the rings (edge pin entries left of it)
    'big_w': 0.23,             # met1 over the S/D stripes (= stub_w, one signal width)
    'gate_licon_y': 0.435,     # diff edge -> first gate licon centre: licon.14 0.19 + half licon + licon.9 / psdm clearance
    'imp_enc': 0.13,           # nsdm / psdm beyond the device diffusion: n/psd.5a 0.125 + 0.005
    'sd_m1_inset': 0.05,       # S/D stripe met1 ends inside the stripe
    'sd_mcon_end': 0.20,       # S/D stripe: first / last mcon centre from the stripe end (met1 inset + 0.065 + half mcon)
    'ring_mcon_p': 0.40,       # mcon pitch along ring strips (> mcon pitch 0.36)
    'ring_m1_inset': 0.05,     # ring met1 inside the ring strip edges
    'src_m1_start': 0.15,      # source stripe -> ring met1 starts this far into the stripe
    'junction_merge': 0.50,    # stubs of one net closer than this at one track share one junction (via stack)
    'edge_access': 0.16,       # trunk access point inside the cell edge (pins)
    'rail_pin_len': 0.60,      # power pin depth on the rail
    'm3_trunk_min_len': 20.0,  # a channel goes up to met3 only if its longest trunk is longer (met2 0.26 um ~0.5 ohm/um ->
                               # ~10 ohm; shorter channels stay on met2 with one via level)
    'm2_trunk_ext': 0.16,      # met2 trunk beyond its end junction
    'pwr_land_inset': 0.65,    # ring-strip power landing inset from the ring ends (clear of the U-shaped ring met1)
    'hvi_ext_x': 0.40,         # hvi beyond nwell (x)
    'hvi_ext_top': 0.20,       # hvi beyond nwell (top)
    # cell outline (x): left ring edge x0 -> ring strip -> devices -> ring strip -> nwell -> edge-pin room -> cell edge
    'ring_dev_gap_lv': 0.60,   # left ring strip -> first device (1.8 V cells)
    'ring_dev_gap_hv': 0.40,   # left ring strip -> first device (5 V cells)
    'ring_dev_gap_r': 0.40,    # last device -> right ring strip
    'edge_gap': 0.70,          # nwell -> right edge-pin room
    'edge_pin_room': 0.60,     # room for the right edge pins (pin_len 0.40 + margin)
    'lv_gc_off': 0.55,         # 1.8 V series-stack gate contact: this far left of the S/D stripe, outside the device
    # channel doglegs (placement without vertical constraints only)
    'dogleg_step': 0.20,       # candidate dogleg points along a net
    'dogleg_clear': 0.60,      # no stub of another net closer than this to a dogleg point
    'dogleg_first': 0.30,      # first candidate this far inside the net's span
    'dogleg_max': 12,          # at most this many candidates per net
    'label_min_x': 0.30,       # internal net labels not left of this x
    'label_size': 0.10,        # GDS text height
}

# sky130_fd_pr MOSFET geometry (not DRC rules: where the device puts its S/D stripes; cadauto/gds.py draws the devices)
PCELL = {
    'sd_add': 0.28,            # S/D stripe pitch = L + this
    'wd_add': 0.25,            # device diffusion width = nf * pitch + this
    'origin': 0.265,           # device cell left edge -> first gate edge (placement x of a device = origin - this)
    'stripe_off': 0.14,        # S/D stripe centre = gate edge - this
    'diff_ext': 0.265,         # diffusion beyond the outer gate edges
    'poly_ext': 0.15,          # gate poly beyond the diffusion (endcap)
    'licon': 0.17,             # S/D and ring contact size
    'licon_p': 0.34,           # contact pitch along a stripe / ring strip
    'li_end': 0.08,            # last S/D contact -> stripe end
    'imp_x': 0.14,             # nsdm / psdm beyond the diffusion (x)
    'imp_y': 0.13,             # nsdm / psdm beyond the diffusion (y)
    'nw_x': 0.18,              # nwell beyond the diffusion (pfet, x)
    'nw_y': 0.18,              # nwell beyond the diffusion (pfet, y)
    'hvi': 0.33,               # hvi beyond the diffusion (g5v0d10v5)
    # guard-ring strips (PSUBFGR / NSUBFGR)
    'gr_li_in': 0.04,          # li1 inset inside the tap
    'gr_end': 0.12,            # first / last contact -> strip end
    'gr_imp': 0.125,           # implant beyond the tap
    'gr_nw': 0.335,            # nwell beyond the tap (NSUBFGR)
}

LAYER = {'nwell': (64, 20), 'diff': (65, 20), 'tap': (65, 44), 'poly': (66, 20), 'licon1': (66, 44), 'li1': (67, 20), 'mcon': (67, 44),
         'met1': (68, 20), 'via': (68, 44), 'met2': (69, 20), 'via2': (69, 44), 'met3': (70, 20), 'via3': (70, 44), 'met4': (71, 20),
         'npc': (95, 20), 'nsdm': (93, 44), 'psdm': (94, 20), 'hvi': (75, 20), 'hvntm': (125, 20), 'text': (83, 44)}
PIN_DT = 16
GRID = 0.005


def r(key):
    """value of a RULE key, read from the rule file"""
    return RULE_VALUES[RULE[key]]


def snap(v):
    return round(round(v / GRID) * GRID, 3)


def snap_up(v):
    return round(math.ceil(v / GRID - 1e-9) * GRID, 3)


# ----------------------------------------------------------------------------- vias: cut, enclosures, pads
VIA = {   # level: (cut layer, lower metal, upper metal, size, space, lower enc / enc on the two cut-row ends, upper enc / ends)
    'mcon': ('mcon', 'li1', 'met1', 'mcon.size', 'mcon.s', (0.0, 0.0), ('m1.mcon_enc', 'm1.mcon_enc2')),
    'via1': ('via', 'met1', 'met2', 'via1.size', 'via1.s', ('m1.via1_enc', 'm1.via1_enc2'), ('m2.via1_enc', 'm2.via1_enc2')),
    'via2': ('via2', 'met2', 'met3', 'via2.size', 'via2.s', ('m2.via2_enc', 'm2.via2_enc2'), ('m3.via2_enc', 'm3.via2_enc')),
    'via3': ('via3', 'met3', 'met4', 'via3.size', 'via3.s', ('m3.via3_enc', 'm3.via3_enc2'), ('m4.via3_enc', 'm4.via3_enc')),
}
METAL_ORDER = ['li1', 'met1', 'met2', 'met3', 'met4']


def _v(x):
    return x if isinstance(x, float) else r(x)


def via_cuts(level, n=None):
    """cut centres (offsets along the cut row) of an n-cut via of this level"""
    n = n or STYLE['cuts']
    _, _, _, sz, sp, _, _ = VIA[level]
    pitch = r(sz) + r(sp)
    return [snap((k - (n - 1) / 2) * pitch) for k in range(n)]


def via_pad(level, metal, n=None):
    """(across, along) size of the metal pad of an n-cut via on its lower or upper metal: enc on the sides across the cut row,
    the larger end enclosure along the row (one-of-two-adjacent-sides rule satisfied on the row ends)"""
    n = n or STYLE['cuts']
    cut, lo, hi, sz, sp, enc_lo, enc_hi = VIA[level]
    enc, enc2 = enc_lo if metal == lo else enc_hi
    s = r(sz)
    row = n * s + (n - 1) * r(sp)
    a, l = snap_up(s + 2 * _v(enc)), snap_up(row + 2 * max(_v(enc), _v(enc2)))
    if metal != 'li1' and a * l < metal_area(metal):        # a lone pad (1 cut) longer along the row to the metal's min area
        l = snap_up(metal_area(metal) / a)
    return a, l


def stack_levels(m_from, m_to):
    a, b = METAL_ORDER.index(m_from), METAL_ORDER.index(m_to)
    lo, hi = min(a, b), max(a, b)
    return [lvl for lvl, v in VIA.items() if lo <= METAL_ORDER.index(v[1]) < hi]


def stack_pad(m_from, m_to, metal, n=None):
    """pad of metal `metal` in a via stack m_from..m_to (largest over the levels touching that metal)"""
    pads = [via_pad(lvl, metal, n) for lvl in stack_levels(m_from, m_to) if metal in VIA[lvl][1:3]]
    return (max(p[0] for p in pads), max(p[1] for p in pads)) if pads else (0.0, 0.0)


def metal_w(layer):
    return {'li1': r('li.w'), 'met1': r('m1.w'), 'met2': r('m2.w'), 'met3': r('m3.w'), 'met4': r('m4.w')}[layer]


def metal_s(layer):
    return {'li1': r('li.s'), 'met1': r('m1.s'), 'met2': r('m2.s'), 'met3': r('m3.s'), 'met4': r('m4.s')}[layer]


def metal_area(layer):
    return {'li1': r('li.area'), 'met1': r('m1.area'), 'met2': r('m2.area'), 'met3': r('m3.area'), 'met4': r('m4.area')}[layer]


# ----------------------------------------------------------------------------- channel tracks (derived)
def track_geometry():
    """trunk width, track height and gap of a channel on STYLE trunk_layer with stub_layer stubs: the tallest pad of the junction
    stack (stub layer -> trunk layer) sets the track height, the trunk layer spacing the gap"""
    tl, sl = STYLE['trunk_layer'], STYLE['stub_layer']
    hs = [stack_pad(sl, tl, m)[1] for m in METAL_ORDER[METAL_ORDER.index(sl):METAL_ORDER.index(tl) + 1]]
    gaps = [metal_s(tl)] + [metal_s(m) - 0.0 for m in METAL_ORDER[METAL_ORDER.index(sl):METAL_ORDER.index(tl)]]
    return dict(trunk_w=metal_w(tl), track_h=max(hs), gap=max(metal_s(tl), max(gaps)), pitch=snap_up(max(hs) + metal_s(tl)))


# ----------------------------------------------------------------------------- rule check at import
def rule_check():
    """every rule name used by RULE must have a number in the rule file"""
    missing = [f'{key}: {name}' for key, name in RULE.items() if name not in RULE_VALUES]
    if missing:
        raise SystemExit(f'pdk.py: rule names without a value in {os.path.basename(RULES_FILE)}:\n  ' + '\n  '.join(missing))


rule_check()


# ----------------------------------------------------------------------------- settings.json (user settings)
DEFAULT_SETTINGS = os.path.join(_HERE, 'settings.json')       # the defaults: every key
SETTINGS_FILE = os.environ.get('CELLGEN_SETTINGS') or DEFAULT_SETTINGS   # another file (CELLGEN_SETTINGS, --settings): over it


def read_settings(path=SETTINGS_FILE):
    """settings.json: JSON with // comments (a // outside a string starts a comment to the end of the line); {} when absent"""
    try:
        txt = open(path).read()
    except FileNotFoundError:
        if os.path.abspath(path) != os.path.abspath(DEFAULT_SETTINGS):
            raise SystemExit(f'settings file {path} not found (--settings / CELLGEN_SETTINGS)')
        return {}
    keep = []
    for line in txt.splitlines():
        inq = esc = False
        for i, ch in enumerate(line):
            if esc:
                esc = False
            elif inq and ch == '\\':
                esc = True
            elif ch == '"':
                inq = not inq
            elif not inq and line.startswith('//', i):
                line = line[:i]
                break
        keep.append(line)
    try:
        return json.loads('\n'.join(keep))
    except json.JSONDecodeError as e:
        raise SystemExit(f'{path}: {e}')


def cell_value(settings, key, cell, default):
    """settings value of key for one cell: a plain value applies to every cell, {cell: value} to the cells listed"""
    v = settings.get(key, default)
    if isinstance(v, dict):
        v = v.get(cell, default)
    return default if v is None else v


def _apply_settings(s):
    """the three STYLE values settings.json may change: guard_ring_width, pin_depth, via_cuts"""
    def on_grid(v):
        return abs(round(v / GRID) * GRID - v) < 1e-9
    w = float(s.get('guard_ring_width', STYLE['ring_w']))
    if w < 0.6 - 1e-9 or not on_grid(w):
        raise SystemExit(f'guard_ring_width {w}: at least 0.6 um, on the {GRID} um grid (settings.json or --guard-ring-width)')
    d = float(s.get('pin_depth', STYLE['pin_len']))
    if d < 0.2 - 1e-9 or not on_grid(d):
        raise SystemExit(f'pin_depth {d}: at least 0.2 um, on the {GRID} um grid (settings.json or --pin-depth)')
    n = s.get('via_cuts', STYLE['cuts'])
    if not isinstance(n, int) or not 1 <= n <= 4:
        raise SystemExit(f'via_cuts {n}: 1, 2, 3 or 4 (settings.json or --via-cuts)')
    grow = max(0.0, d - STYLE['pin_len'])            # a deeper edge pin: more room on both cell edges
    STYLE.update(ring_w=w, ring_li_w=snap(w - 2 * PCELL['gr_li_in']),     # li frame = the ring strip's li (no notch at corners)
                 rail_w=max(STYLE['rail_w'], w), cuts=n, pin_len=d,
                 x0=snap(STYLE['x0'] + grow), edge_pin_room=snap(STYLE['edge_pin_room'] + grow))


def merge_settings(s, ov):
    """command-line values (flow.py -> CELLGEN_OVERRIDE, JSON) over the settings file: pin_layer, pin_width and solver merge
    key by key, pin_side and place_seq cell by cell, place_dogleg adds cells, every other key is replaced"""
    for k, v in ov.items():
        if k in ('pin_layer', 'pin_width', 'solver'):
            s[k] = dict(s.get(k, {}), **v)
        elif k == 'pin_side':
            s[k] = dict(s.get(k, {}), **{c: dict(s.get(k, {}).get(c, {}), **pv) for c, pv in v.items()})
        elif k == 'place_seq':
            s[k] = dict(s.get(k, {}), **v)
        elif k == 'place_dogleg':
            s[k] = sorted(set(s.get(k, [])) | set(v))
        else:
            s[k] = v
    return s


# the defaults, then a settings file of the user (only the keys it gives), then the command line
SETTINGS = read_settings(DEFAULT_SETTINGS)
if os.path.abspath(SETTINGS_FILE) != os.path.abspath(DEFAULT_SETTINGS):
    SETTINGS = merge_settings(SETTINGS, read_settings(SETTINGS_FILE))
SETTINGS = merge_settings(SETTINGS, json.loads(os.environ.get('CELLGEN_OVERRIDE') or '{}'))
_apply_settings(SETTINGS)

if __name__ == '__main__':
    print('rule check OK:', len(RULE), 'rules used, values from', os.path.relpath(RULES_FILE, _HERE))
    for key, name in RULE.items():
        print(f'  {key:22s} {name:10s} {r(key)}')
    for lvl in VIA:
        print(lvl, 'cuts', via_cuts(lvl), {m: via_pad(lvl, m) for m in VIA[lvl][1:3]})
    print('stack met1->met3 pads', {m: stack_pad('met1', 'met3', m) for m in ('met1', 'met2', 'met3')})
    print('tracks', track_geometry())
