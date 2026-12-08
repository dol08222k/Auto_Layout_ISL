"""clean.py -- per-net metal normalisation after drawing.

The builders draw wires, via pads and pins independently; where two pieces of ONE net end up closer than the layer spacing without
touching (a notch: via pad next to a pin stub, two junction pads ...) or a piece is below the minimum area, the DRC fails although the
routing is right.  Instead of patching each case in the builders, every drawn metal layer goes through this pass:
  1. same-net gaps narrower than the spacing are filled (the gap box between the two pieces), unless the fill would come closer than
     the spacing to another net (then it is left for the DRC check to report);
  2. same-net polygons below the minimum area are stretched along their longer side.
Result: extra rectangles appended to g.rects (the original shapes stay)."""
from collections import defaultdict
import klayout.db as kdb
import pdk

U = 1000
METALS = ('li1', 'met1', 'met2', 'met3', 'met4')


def _box(a, b, c, d):
    return kdb.Box(int(round(a * U)), int(round(b * U)), int(round(c * U)), int(round(d * U)))


def normalize(g, layers=METALS):
    added = 0
    by = defaultdict(lambda: defaultdict(kdb.Region))
    for lay, a, b, c, d, n in g.rects:
        if lay in layers and n is not None:
            by[lay][n].insert(_box(a, b, c, d))
    for lay in layers:
        s = int(round(pdk.metal_s(lay) * U))
        nets = by.get(lay, {})
        allr = kdb.Region()
        for rg in nets.values():
            allr += rg
        for n, rg in nets.items():
            rg.merge()
            others = allr - rg
            others.merge()
            # 1. same-net gaps (space / notch) below the spacing -> fill
            for _ in range(3):
                ep = rg.space_check(s, False, kdb.Metrics.Projection)
                if ep.is_empty():
                    break
                keep_out = others.sized(s)
                ok = kdb.Region()
                for e in ep.each():                 # each gap filled completely or not at all (a partial fill leaves a notch)
                    p = e.polygon(0)
                    if p.area() > 0 and (kdb.Region(p) & keep_out).is_empty():
                        ok.insert(p)
                ok.merge()
                if ok.is_empty():
                    break
                rg = (rg + ok).merged()
                for bx in ok.each():
                    bb = bx.bbox()
                    g.rects.append((lay, bb.left / U, bb.bottom / U, bb.right / U, bb.top / U, n)); added += 1
            # 2. minimum area
            amin = pdk.metal_area(lay) * U * U
            for p in rg.each():
                if p.area() >= amin:
                    continue
                bb = p.bbox(); w, h = bb.width(), bb.height()
                if w >= h:
                    grow = int(amin / max(h, 1)) - w + 2 * 5
                    nb = kdb.Box(bb.left - grow // 2, bb.bottom, bb.right + grow - grow // 2, bb.top)
                else:
                    grow = int(amin / max(w, 1)) - h + 2 * 5
                    nb = kdb.Box(bb.left, bb.bottom - grow // 2, bb.right, bb.top + grow - grow // 2)
                if (kdb.Region(nb) & others.sized(s)).is_empty():
                    g.rects.append((lay, pdk.snap(nb.left / U), pdk.snap(nb.bottom / U), pdk.snap(nb.right / U), pdk.snap(nb.top / U), n))
                    added += 1
    return added
