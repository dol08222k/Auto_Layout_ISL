"""verify.py -- checks of one generated cell:
  magic_drc   magic drc(full) on the GDS (PDK_VARIANT sky130A / sky130B)
  lvs         magic extraction (flat, ext2spice lvs) + netgen compare with the open_pdks netgen setup against the LVS source .sp
  audit       KLayout geometric audit (rings / rails / poly contacts)
  klayout_*   KLayout sky130 runsets (pre-check of the drawn rectangles before the GDS is written)"""
import os, re, subprocess
from . import GEN

PDK = os.environ.get('SKY130_OPEN_PDK', '')        # open_pdks PDK_ROOT (<variant>/libs.tech/{magic,netgen,klayout})
VARIANT = os.environ.get('PDK_VARIANT') or ('sky130B' if os.path.isdir(os.path.join(PDK, 'sky130B')) else 'sky130A')
MAGIC = os.environ.get('MAGIC', 'magic')
NETGEN = os.environ.get('NETGEN', 'netgen')
MAGIC_TO = int(os.environ.get('MAGIC_TIMEOUT', '3600'))   # seconds per magic run
MAGICRC = os.path.join(PDK, VARIANT, 'libs.tech', 'magic', f'{VARIANT}.magicrc')
NETGEN_SETUP = os.path.join(PDK, VARIANT, 'libs.tech', 'netgen', f'{VARIANT}_setup.tcl')


# External tools get stdin from /dev/null: under `timeout` they run outside the terminal's foreground process group,
# and a read from the terminal (magic's Tcl console after the script) would stop them (SIGTTIN) instead of ending.
def _magic(tcl, d, log):
    r = subprocess.run(['bash', '-c', f'cd {d} && PDK_ROOT={PDK} PDK={VARIANT} timeout {MAGIC_TO} {MAGIC} -dnull -noconsole '
                        f'-rcfile {MAGICRC} {tcl}'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    open(os.path.join(d, log), 'w').write(r.stdout)
    return r.stdout


def magic_drc(gds, cell, workdir):
    """magic drc(full) of the GDS with the PDK_VARIANT tech file (sky130B = sky130A rules + the ReRAM rr1.* rules):
    -> (total count, [(count, why), ...])"""
    gds, workdir = os.path.abspath(gds), os.path.abspath(workdir)
    d = os.path.join(workdir, 'magic'); os.makedirs(d, exist_ok=True)
    tcl = os.path.join(d, f'magic_{cell}.tcl')
    open(tcl, 'w').write(f"""crashbackups stop
drc off
gds read {gds}
load {cell}
select top cell
drc on
drc euclidean on
drc style drc(full)
drc check
drc catchup
puts "MAGIC_DRC count_total [drc list count total]"
foreach {{why boxes}} [drc listall why] {{ puts "MAGIC_DRC [llength $boxes] $why" }}
puts "MAGIC_DONE"
quit -noprompt
""")
    out = _magic(tcl, d, f'magic_{cell}.log')
    if 'MAGIC_DONE' not in out:
        return None, [(0, 'magic did not finish')]
    m = re.search(r'MAGIC_DRC count_total (\d+)', out)
    whys = [(int(a), b) for a, b in re.findall(r'^MAGIC_DRC (\d+) (.+)$', out, re.M) if not b.startswith('count_total')]
    return (int(m.group(1)) if m else None), whys


def netgen_source(src_sp, out):
    """the generator's LVS source (M<name> d g s b <model> W=..u L=..u M=..) -> netgen source with the open_pdks device names:
    X<name> d g s b sky130_fd_pr__<model> w=<um> l=<um> [mult=..]  (magic extracts sky130 MOSFETs as these sub-circuit calls)"""
    o = []
    for ln in open(src_sp):
        t = ln.split()
        if t and t[0][0] in 'Mm' and len(t) >= 6:
            p = {k.upper(): v for k, v in (x.split('=') for x in t[6:] if '=' in x)}
            um = lambda v: float(v[:-1]) if v.lower().endswith('u') else float(v) * 1e6
            m = int(float(p.get('M', '1')))
            o.append(f'X{t[0]} {" ".join(t[1:5])} sky130_fd_pr__{t[5]} w={um(p["W"]):g} l={um(p["L"]):g}' + (f' mult={m}' if m > 1 else ''))
        else:
            o.append(ln.rstrip('\n'))
    open(out, 'w').write('\n'.join(o) + '\n')
    return out


def lvs(gds, cell, src_sp, workdir):
    """magic extraction + netgen -> 'MATCH' / 'MATCH (property errors)' / 'MISMATCH: ...' / 'NO RESULT ...'"""
    gds, src_sp, workdir = os.path.abspath(gds), os.path.abspath(src_sp), os.path.abspath(workdir)
    d = os.path.join(workdir, 'lvs'); os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        if f.endswith(('.ext', '.spice', '.out', '.log')):
            os.remove(os.path.join(d, f))
    tcl = os.path.join(d, f'extract_{cell}.tcl')
    open(tcl, 'w').write(f"""crashbackups stop
drc off
gds read {gds}
load {cell}
select top cell
extract path {d}
extract do local
extract all
ext2spice lvs
ext2spice hierarchy off
ext2spice subcircuit top on
ext2spice -p {d} -o {d}/{cell}.ext.spice
puts "EXT_DONE"
quit -noprompt
""")
    out = _magic(tcl, d, f'extract_{cell}.log')
    lay = os.path.join(d, f'{cell}.ext.spice')
    if 'EXT_DONE' not in out or not os.path.exists(lay):
        return 'NO RESULT (magic extraction did not finish)'
    src = netgen_source(src_sp, os.path.join(d, f'{cell}.src.spice'))
    rpt = os.path.join(d, f'{cell}.lvs.out')
    r = subprocess.run(['bash', '-c', f'cd {d} && timeout 900 {NETGEN} -batch lvs "{lay} {cell}" "{src} {cell}" {NETGEN_SETUP} {rpt}'],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    open(os.path.join(d, f'netgen_{cell}.log'), 'w').write(r.stdout)
    if not os.path.exists(rpt):
        return 'NO RESULT (netgen did not run)'
    txt = open(rpt, errors='replace').read()
    k = txt.rfind('Final result:')
    if k < 0:
        return 'NO RESULT'
    fin = ' '.join(txt[k + 13:k + 300].split())
    if fin.startswith('Circuits match uniquely'):
        return 'MATCH (property errors)' if re.search(r'Property errors were found', txt) else 'MATCH'
    return 'MISMATCH: ' + fin[:120]


def audit(gds, cell, rails=None):
    """rails: [(net, layer, y0, y1)] of the power rails as drawn (default: two 1.5 um met3 rails)"""
    rd = ['-rd', 'rails=' + ','.join(f'{l}:{round(y1 - y0, 3)}' for _, l, y0, y1 in rails)] if rails else []
    r = subprocess.run(['klayout', '-b', '-r', f'{GEN}/geo_audit.py', '-rd', f'gds={gds}', '-rd', f'top={cell}'] + rd,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    return [re.sub(r'^AUDIT \S+ ', '', l) for l in r.stdout.split('\n') if l.startswith('AUDIT')]


# ----------------------------------------------------------------------------- KLayout pre-check
# the official open_pdks sky130 KLayout runset (BEOL: li / mcon / met1-5 / vias, + off-grid) on the shapes the drawing list
# creates (RECT lines; device / guard-ring sub-cells are drawn later by gds.py) -> run BEFORE the GDS as an early report of
# routing violations.  magic DRC + LVS on the GDS stay the final check.
KLAYOUT_DECK = os.environ.get('SKY130_KLAYOUT_DRC') or os.path.join(PDK, VARIANT, 'libs.tech', 'klayout', 'drc', f'{VARIANT}.lydrc')
GDS_LP = {'li1': (67, 20), 'mcon': (67, 44), 'met1': (68, 20), 'via': (68, 44), 'met2': (69, 20), 'via2': (69, 44), 'met3': (70, 20),
          'via3': (70, 44), 'met4': (71, 20), 'poly': (66, 20), 'licon1': (66, 44), 'npc': (95, 20), 'diff': (65, 20), 'tap': (65, 44),
          'nwell': (64, 20), 'hvi': (75, 20), 'nsdm': (93, 44), 'psdm': (94, 20)}


def _touching(it):
    """an rdb item that is an edge pair at distance 0 (the two edges meet)"""
    import klayout.db  # noqa: F401  (binds DEdgePair for the rdb values)
    for v in it.each_value():
        if v.is_edge_pair():
            ep = v.edge_pair()
            return ep.distance() < 1e-6
    return False


def _rdb_count(rdb):
    import klayout.rdb as krdb
    db_ = krdb.ReportDatabase(''); db_.load(rdb)
    cnt = {}
    for it in db_.each_item():
        c = db_.category_by_id(it.category_id()).name()
        if 'density' in c.lower():
            continue
        if c.endswith('.3ab') and _touching(it):        # huge-metal spacing on metal that touches the wide shape: the
            continue                                    # runset's sized(-1.5) split of one connected polygon, not a gap
        cnt[c] = cnt.get(c, 0) + 1
    return sum(cnt.values()), [f'{k}: {v}' for k, v in sorted(cnt.items())]


def klayout_pre(il, W, name):
    """-> (number of violations, ['category: count', ...]) of the KLayout sky130 BEOL runset on the drawing list's rectangles"""
    import klayout.db as kdb
    ly = kdb.Layout(); ly.dbu = 0.001; top = ly.create_cell(name)
    lid = {}
    for m in re.finditer(r'^(RECT|PIN) (.*)$', il, re.M):
        t = m.group(2).split()
        if m.group(1) == 'PIN':
            t = t[2:]                                    # PIN <net> <dir> <layer> x0 y0 x1 y1
        lay = t[0]
        if lay not in GDS_LP:
            continue
        l, d = GDS_LP[lay]
        if m.group(1) == 'PIN':
            d = 16
        if (l, d) not in lid:
            lid[(l, d)] = ly.layer(l, d)
        x0, y0, x1, y1 = (float(v) for v in t[1:5])
        top.shapes(lid[(l, d)]).insert(kdb.Box(int(round(x0 * 1000)), int(round(y0 * 1000)), int(round(x1 * 1000)), int(round(y1 * 1000))))
    os.makedirs(W, exist_ok=True)
    gds = os.path.join(W, f'{name}.pre.gds'); rdb = os.path.join(W, f'{name}.pre.lyrdb')
    ly.write(gds)
    subprocess.run(['timeout', '600', 'klayout', '-b', '-r', KLAYOUT_DECK, '-rd', f'input={gds}', '-rd', f'report={rdb}'],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists(rdb):
        return -1, ['KLayout pre-check did not run']
    return _rdb_count(rdb)
