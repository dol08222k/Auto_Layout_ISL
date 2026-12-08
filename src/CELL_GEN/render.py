# render.py: PNG of a cell GDS for a quick look  (klayout -b -r render.py -rd gds=.. -rd png=..)
import pya
v = pya.LayoutView()
v.load_layout(gds, False)
v.max_hier()
v.clear_layers()
cols = {'64/20': (0xc0c000, 'nwell'), '75/20': (0xffb0b0, 'hvi'), '65/20': (0x00a000, 'diff'), '65/44': (0x006000, 'tap'),
        '66/20': (0xd00000, 'poly'), '67/20': (0x9040ff, 'li1'), '68/20': (0x2060ff, 'met1'), '69/20': (0xff60c0, 'met2'),
        '70/20': (0x30c0c0, 'met3'), '70/5': (0x000000, 'm3 lbl'), '69/5': (0x000000, 'm2 lbl'), '68/5': (0x000000, 'm1 lbl'),
        '71/5': (0x000000, 'm4 lbl')}
for ln, (c, nm) in cols.items():
    l, d = ln.split('/')
    p = pya.LayerPropertiesNode(); p.source = f'{l}/{d}@1'; p.fill_color = c; p.frame_color = c
    p.dither_pattern = 1 if ln in ('64/20', '75/20') else (5 if ln.startswith('70') else 2); p.name = nm
    v.insert_layer(v.end_layers(), p)
v.zoom_fit()
v.set_config('background-color', '#ffffff')
v.save_image(png, int(w) if 'w' in globals() else 900, int(h) if 'h' in globals() else 1400)
