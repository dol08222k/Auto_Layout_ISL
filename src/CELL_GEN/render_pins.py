#!/usr/bin/env python3
"""render_pins.py: picture of a generated cell with its TOP-LEVEL pins in black (pin shape + name) and a pin-position check.
  python3 render_pins.py <out_dir> <gds> [<gds> ...]
Pin check per pin: the cell edge it touches (L / R / B / T, several when it spans a corner) or 'inside' (not on the boundary),
layer, centre.  Writes <out_dir>/<cell>.png and prints one summary line per cell + the pins that are not on an edge."""
import os, sys
import klayout.db as db
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon, Rectangle

LAYERS = [((64, 20), '#e8e0a0', 0.35, 'nwell'), ((75, 20), '#ffd6d6', 0.25, 'hvi'), ((79, 20), '#ffe2b0', 0.4, 'urpm'),
          ((65, 20), '#3cb043', 0.55, 'diff'), ((65, 44), '#1e6b25', 0.6, 'tap'), ((66, 20), '#d62728', 0.55, 'poly'),
          ((67, 20), '#9467bd', 0.35, 'li1'), ((68, 20), '#1f77b4', 0.45, 'met1'), ((69, 20), '#e377c2', 0.45, 'met2'),
          ((70, 20), '#17becf', 0.30, 'met3')]
PIN = {(68, 16): 'met1', (69, 16): 'met2', (70, 16): 'met3', (67, 16): 'li1', (71, 16): 'met4'}
LBL = {(68, 5): 'met1', (69, 5): 'met2', (70, 5): 'met3', (67, 5): 'li1', (71, 5): 'met4'}


def pins_of(ly, top):
    """top-level pin shapes with their label text (label inside / on the shape, same metal)"""
    out = []
    labels = []
    for (l, d), m in LBL.items():
        li = ly.find_layer(l, d)
        if li is None:
            continue
        for s in top.shapes(li).each():
            if s.is_text():
                labels.append((m, s.text_string, s.text_trans.disp.x, s.text_trans.disp.y))
    for (l, d), m in PIN.items():
        li = ly.find_layer(l, d)
        if li is None:
            continue
        for s in top.shapes(li).each():
            b = s.bbox()
            name = next((t for (mm, t, x, y) in labels if mm == m and b.left - 5 <= x <= b.right + 5 and b.bottom - 5 <= y <= b.top + 5), '?')
            out.append((name, m, b))
    return out


def render(gds, outdir):
    ly = db.Layout(); ly.read(gds)
    top = ly.top_cells()[0]
    bb = top.bbox(); dbu = ly.dbu
    W, H = bb.width() * dbu, bb.height() * dbu
    sc = 14.0 / max(W, H)
    fig, ax = plt.subplots(figsize=(max(4.0, W * sc) + 1.5, max(4.0, H * sc) + 1.0))
    for (l, d), col, a, nm in LAYERS:
        li = ly.find_layer(l, d)
        if li is None:
            continue
        reg = db.Region(top.begin_shapes_rec(li)).merged()
        for p in reg.each():
            pts = [(q.x * dbu, q.y * dbu) for q in p.to_simple_polygon().each_point()]
            ax.add_patch(Polygon(pts, closed=True, fc=col, ec=col, alpha=a, lw=0.2))
    pins = pins_of(ly, top)
    rows = []
    tol = 0.05 / dbu
    eb = db.Box()                                  # edge box = metal extent (implants / hvi / taps overhang the pitch box)
    for l, d in ((69, 20), (70, 20)):
        li = ly.find_layer(l, d)
        if li is not None:
            eb += db.Region(top.begin_shapes_rec(li)).bbox()
    for name, m, b in pins:
        ax.add_patch(Rectangle((b.left * dbu, b.bottom * dbu), b.width() * dbu, b.height() * dbu, fc='black', ec='black', lw=0.8, zorder=5))
        edges = ''.join(e for e, ok in (('L', b.left <= eb.left + tol), ('R', b.right >= eb.right - tol), ('B', b.bottom <= eb.bottom + tol),
                                        ('T', b.top >= eb.top - tol)) if ok) or 'inside'
        cx, cy = b.center().x * dbu, b.center().y * dbu
        rows.append((name, m, edges, cx, cy))
        ha = 'right' if 'L' in edges else 'left'
        dx = -0.3 if 'L' in edges else 0.3
        ax.text(cx + dx, cy, name, fontsize=6, color='black', ha=ha, va='center', zorder=6,
                bbox=dict(boxstyle='square,pad=0.1', fc='white', ec='none', alpha=0.75))
    ax.add_patch(Rectangle((bb.left * dbu, bb.bottom * dbu), W, H, fill=False, ec='black', lw=0.6, ls='--'))
    ax.set_xlim(bb.left * dbu - 0.12 * W - 2, bb.right * dbu + 0.12 * W + 2)
    ax.set_ylim(bb.bottom * dbu - 1, bb.top * dbu + 1)
    ax.set_aspect('equal')
    ax.set_title(f'{top.name}  {W:.2f} x {H:.2f} um   pins (black): {len(pins)}', fontsize=9)
    ax.tick_params(labelsize=6)
    plt.tight_layout()
    png = os.path.join(outdir, f'{top.name}.png')
    plt.savefig(png, dpi=150); plt.close(fig)
    return top.name, W, H, rows, png


if __name__ == '__main__':
    out = sys.argv[1]; os.makedirs(out, exist_ok=True)
    for g in sys.argv[2:]:
        name, W, H, rows, png = render(g, out)
        cnt = {}
        for r in rows:
            k = r[2][0] if r[2] != 'inside' else 'inside'
            cnt[k] = cnt.get(k, 0) + 1
        print(f'{name}|{W:.2f} x {H:.2f}|pins {len(rows)}|' + ' '.join(f'{k}:{v}' for k, v in sorted(cnt.items())))
        for r in sorted(rows, key=lambda r: (r[2], r[0])):
            print(f'   {r[0]:<14} {r[1]:<5} {r[2]:<6} ({r[3]:.2f}, {r[4]:.2f})')
