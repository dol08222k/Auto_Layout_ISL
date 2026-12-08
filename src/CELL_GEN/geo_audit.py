# geo_audit.py: klayout batch -- hand-style layout audit of one cell GDS.
#   usage: klayout -b -r geo_audit.py -rd gds=<cell.gds> -rd top=<cell> [-rd rails=<layer>:<height>,...]
#   prints AUDIT lines: cell size, MOS count, guard rings (every N device diff inside a P+ tap ring hole, every P device inside an
#   N+ tap ring hole; devices not enclosed = bar / no ring), power rails (horizontal rails of the given layer / height, default two 1.5 um met3 rails, full cell width or not,
#   over a gate or not), met4 use, gate poly pieces with fewer than 2 licon contacts.
import pya
ly = pya.Layout(); ly.read(gds); top_ = ly.cell(top); dbu = ly.dbu
def L(a, b):
    li = ly.find_layer(a, b)
    return pya.Region(top_.begin_shapes_rec(li)) if li is not None else pya.Region()
diff, tap, nwell, poly, licon = L(65, 20), L(65, 44), L(64, 20), L(66, 20), L(66, 44)
nsdm, psdm, met3, met4 = L(93, 44), L(94, 20), L(70, 20), L(71, 20)
MLP = {'met1': (68, 20), 'met2': (69, 20), 'met3': (70, 20), 'met4': (71, 20)}
raw = {m: L(*lp) for m, lp in MLP.items()}   # unmerged drawn shapes
for r in (diff, tap, nwell, poly, licon, nsdm, psdm, met3, met4): r.merge()
bb = top_.bbox(); W, H = bb.width() * dbu, bb.height() * dbu
gates = diff & poly
devdiff = diff.interacting(gates)
pdev = devdiff & nwell; ndev = devdiff - nwell
pdev = devdiff.interacting(pdev); ndev = devdiff.interacting(ndev)   # whole diff polygons
def holes(reg):
    h = pya.Region()
    for p in reg.each():
        for k in range(p.holes()):
            h.insert(pya.Polygon(list(p.each_point_hole(k))))
    return h
ptap_holes = holes((tap & psdm).merged()) if not tap.is_empty() else pya.Region()
ntap_holes = holes((tap & nsdm).merged()) if not tap.is_empty() else pya.Region()
any_holes = holes(tap)
n_in = ndev.inside(ptap_holes).count() if not ptap_holes.is_empty() else 0
p_in = pdev.inside(ntap_holes).count() if not ntap_holes.is_empty() else 0
n_any = ndev.inside(any_holes).count() if not any_holes.is_empty() else 0
p_any = pdev.inside(any_holes).count() if not any_holes.is_empty() else 0
ngate = gates.count()
print("AUDIT %s size %.2f x %.2f um | gates %d | Ndiff %d (in P+ ring %d, in any ring %d) | Pdiff %d (in N+ ring %d, in any ring %d) | tap polygons %d, closed rings %d"
      % (top, W, H, ngate, ndev.count(), n_in, n_any, pdev.count(), p_in, p_any, tap.count(), sum(1 for p in tap.each() if p.holes() > 0)))
# met3 rails
try:
    want = [(a, float(b)) for a, b in (x.split(':') for x in rails.split(','))]
except NameError:
    want = [('met3', 1.5), ('met3', 1.5)]
found = []; taken = set()
for lay_, h_ in want:          # one full-width-ish horizontal shape of that layer and height per rail
    for k, p in enumerate(raw[lay_].each()):
        b = p.bbox(); h = b.height() * dbu; w = b.width() * dbu
        if (lay_, k) not in taken and abs(h - h_) < 0.01 and w > h:
            taken.add((lay_, k)); found.append((lay_, p)); break
full = sum(1 for _, p in found if p.bbox().width() >= 0.97 * bb.width())
hs = sorted(set('%s %.3g' % (l_, p.bbox().height() * dbu) for l_, p in found))
over = sum(1 for _, p in found if not (pya.Region(p) & gates).is_empty())
other3 = raw['met3'].count() - sum(1 for l_, _ in found if l_ == 'met3')
rail4 = sum(p.area() for l_, p in found if l_ == 'met4')
print("AUDIT %s power rails %d of %d (full width %d, %s, over a gate %d), other met3 shapes %d | met4 area outside rails %.1f um2"
      % (top, len(found), len(want), full, hs, over, other3, (met4.area() - rail4) * dbu * dbu))
# poly contacts: gate poly pieces (merged poly polygons that cross diff) and their licon count
pc = licon & poly - diff
low = 0; pieces = 0
for p in poly.each():
    r = pya.Region(p)
    if (r & diff).is_empty(): continue
    pieces += 1
    if pc.interacting(r).count() < 2: low += 1
print("AUDIT %s gate poly pieces %d, with < 2 poly contacts %d" % (top, pieces, low))
