"""prim.py -- drawing primitives of the generator.  Every shape the cell builders make goes through these; their
sizes come from pdk.py only (no numbers here except geometry arithmetic).

  Geo.r(layer, x0, y0, x1, y1, net)        raw rectangle (snapped to the 5 nm grid)
  Geo.wire(layer, x0, y0, x1, y1, net, w)  horizontal / vertical centre-line wire, default width = STYLE / layer minimum
  Geo.via(level, x, y, net, n, along)      n-cut via of one level (mcon / via1 / via2) with both metal pads
  Geo.stack(m_from, m_to, x, y, net)       stacked vias between two metals (e.g. met1 -> met3 junction), pads on every metal
  Geo.pin(layer, x0, y0, x1, y1, net, typ) pin rectangle = drawing rectangle of the same size + pin record
The mcon de-duplication of the old engine is kept (a second mcon closer than the mcon spacing is dropped)."""
from collections import defaultdict
import pdk
from pdk import snap

CUTS = ('licon1', 'mcon', 'via', 'via2', 'via3', 'via4')


class Geo:
    def __init__(self):
        self.rects = []          # (layer, x0, y0, x1, y1, net)
        self.insts = []          # INST / RING lines of the drawing list (cadauto/gds.py)
        self.pins = []           # (net, type, layer, (x0, y0, x1, y1))
        self._mc = defaultdict(list)

    # ------------------------------------------------------------------ raw
    def r(self, lay, x0, y0, x1, y1, net=None):
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        if lay in CUTS:          # cuts keep their exact size: centre on the grid, then the edges
            w, h = round(x1 - x0, 3), round(y1 - y0, 3)
            cx, cy = snap((x0 + x1) / 2), snap((y0 + y1) / 2)
            x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        if lay == 'mcon':
            p = pdk.r('mcon.size') + pdk.r('mcon.s')
            key = (int(cx / 0.5), int(cy / 0.5))
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for (qx, qy) in self._mc[(key[0] + i, key[1] + j)]:
                        if abs(qx - cx) < p - 1e-6 and abs(qy - cy) < p - 1e-6:
                            return
            self._mc[key].append((cx, cy))
        self.rects.append((lay, snap(x0), snap(y0), snap(x1), snap(y1), net))

    # ------------------------------------------------------------------ wires
    def wire(self, lay, x0, y0, x1, y1, net, w=None, ext=None):
        """centre-line wire; ext = extension past both ends (default w / 2, so two wires meeting at a point overlap fully)"""
        w = w or (pdk.STYLE['stub_w'] if lay == pdk.STYLE['stub_layer'] else pdk.metal_w(lay))
        e = w / 2 if ext is None else ext
        if abs(y1 - y0) < 1e-9:
            self.r(lay, min(x0, x1) - e, y0 - w / 2, max(x0, x1) + e, y0 + w / 2, net)
        elif abs(x1 - x0) < 1e-9:
            self.r(lay, x0 - w / 2, min(y0, y1) - e, x0 + w / 2, max(y0, y1) + e, net)
        else:
            raise ValueError('wire must be horizontal or vertical')

    # ------------------------------------------------------------------ vias
    def via(self, level, x, y, net, n=None, along='y'):
        """n-cut via (cut row along x or y) + its lower / upper metal pads"""
        cut, lo, hi, sz, *_ = pdk.VIA[level]
        s = pdk.r(sz)
        x, y = snap(x), snap(y)
        for o in pdk.via_cuts(level, n):
            cx, cy = (x, y + o) if along == 'y' else (x + o, y)
            self.r(cut, cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2, net)
        for m in (lo, hi):
            a, l = pdk.via_pad(level, m, n)
            if a <= 0:
                continue
            w, h = (a, l) if along == 'y' else (l, a)
            self.r(m, x - w / 2, y - h / 2, x + w / 2, y + h / 2, net)

    def stack(self, m_from, m_to, x, y, net, n=None, along='y'):
        for lvl in pdk.stack_levels(m_from, m_to):
            self.via(lvl, x, y, net, n, along)

    # ------------------------------------------------------------------ pins
    def pin(self, lay, x0, y0, x1, y1, net, typ):
        """pin shape on lay (+ the same drawing rectangle, x.5 rules: pin inside drawing)"""
        self.r(lay, x0, y0, x1, y1, net)
        self.pins.append((net, typ, lay, (snap(min(x0, x1)), snap(min(y0, y1)), snap(max(x0, x1)), snap(max(y0, y1)))))
