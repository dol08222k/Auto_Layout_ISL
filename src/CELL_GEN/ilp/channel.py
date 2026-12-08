"""channel.py -- exact channel routing, Deutsch dogleg model solved with CP-SAT.

Every net's trunk is cut at each of its interior pin columns into segments (Deutsch 1976); each segment gets a track variable.
  horizontal: segments of different nets whose x ranges come closer than HSEP must use different tracks
  vertical:   a top pin of net A and a bottom pin of net B closer than vthr -> every segment of A touching A's pin column lies above
              every segment of B touching B's pin column (the stubs never meet)
  doglegs:    two consecutive segments of one net may sit on different tracks; the net's own pin stub at their shared column joins them
Objective (lexicographic by weights): fewest tracks, then fewest doglegs (consecutive segments on different tracks).
route(pins, access, vthr, kmax) -> dict(status, K, segs={net: [[x0, x1]]}, track={(net, k): t}, tracks=[[(net, k)], ...] bottom -> top)
The output is the engine's own trunk-piece format (gen_cell draws stubs to the farthest piece at a pin column, vias on each)."""
from collections import defaultdict
import os
from ortools.sat.python import cp_model

HSEP = 0.75          # different nets on one track: x ranges at least this far apart (trunk end 0.16 x 2 + met2 space + via pads)


def route(pins, access, vthr, kmax=None, time_limit=30.0, workers=8, hsep=HSEP, apart=(), vmin=1, order=(), cuts=None):
    """pins: [(net, x, 'top'|'bot', w)]; access: [(net, x)] trunk must reach x (bus column / edge pin / lane);
    vthr(w1, w2): top / bottom stubs closer than this conflict; hsep: same-track gap between nets (caller's via pads)
    apart: [(net_a, net_b, x, dt)] -- the segments of a and b at column x at least dt tracks apart
    cuts: {net: [x]} -- extra dogleg points (a 2-pin net may change tracks there; the caller picks x where no stub of
    another net comes near, so a jog there needs no vertical constraint)"""
    pts = defaultdict(set)
    for n, x, s, w in pins:
        pts[n].add(round(x, 4))
    for n, x in access:
        pts[n].add(round(x, 4))
    pinx = defaultdict(set)
    for n, x, s, w in pins:
        pinx[n].add(round(x, 4))
    for n, xs_ in (cuts or {}).items():
        lo_, hi_ = min(pts[n]), max(pts[n])
        for x in xs_:
            if lo_ + 1e-6 < round(x, 4) < hi_ - 1e-6:
                pts[n].add(round(x, 4)); pinx[n].add(round(x, 4))
    segs = {}
    for n, xs in pts.items():
        xs = sorted(xs)
        if len(xs) == 1:
            segs[n] = [[xs[0], xs[0]]]
            continue
        cuts = [xs[0]] + [x for x in xs[1:-1] if x in pinx[n]] + [xs[-1]]
        segs[n] = [[cuts[k], cuts[k + 1]] for k in range(len(cuts) - 1)]
    sid = [(n, k) for n in sorted(segs) for k in range(len(segs[n]))]
    lb = 1
    xs_all = sorted({x for v in segs.values() for s in v for x in s})
    for x in xs_all:                                   # density lower bound
        lb = max(lb, len({n for (n, k) in sid if segs[n][k][0] - hsep / 2 < x < segs[n][k][1] + hsep / 2}))
    K = kmax or (len(sid) + 1)
    m = cp_model.CpModel()
    t = {s: m.NewIntVar(0, K - 1, f't_{s[0]}_{s[1]}') for s in sid}
    # horizontal exclusion
    for i, a in enumerate(sid):
        a0, a1 = segs[a[0]][a[1]]
        for b in sid[i + 1:]:
            if a[0] == b[0]:
                continue
            b0, b1 = segs[b[0]][b[1]]
            if a0 < b1 + hsep and b0 < a1 + hsep:
                m.Add(t[a] != t[b])
    # vertical constraints
    def touching(n, x):
        return [(n, k) for k, (a0, a1) in enumerate(segs[n]) if a0 - 1e-6 <= x <= a1 + 1e-6]
    tops = [p for p in pins if p[2] == 'top']; bots = [p for p in pins if p[2] == 'bot']
    pairs = set()
    for pt in tops:
        for pb in bots:
            if pt[0] != pb[0] and abs(pt[1] - pb[1]) < vthr(pt[3], pb[3]):
                for sa in touching(pt[0], round(pt[1], 4)):
                    for sb in touching(pb[0], round(pb[1], 4)):
                        pairs.add((sa, sb))
    for sa, sb in pairs:                               # vmin: tracks apart so the two stubs' end pads keep their space (caller, pdk)
        m.Add(t[sa] - t[sb] >= vmin)
    for na, nb, xa, dt in order:                       # t_b - t_a >= dt at that column (edge pins in a given order)
        for sa in touching(na, round(xa, 4)):
            for sb in touching(nb, round(xa, 4)):
                m.Add(t[sb] - t[sa] >= dt)
    for na, nb, xa, dt in apart:                       # |t_a - t_b| >= dt at that column (both orders allowed)
        for sa in touching(na, round(xa, 4)):
            for sb in touching(nb, round(xa, 4)):
                up = m.NewBoolVar('')
                m.Add(t[sa] - t[sb] >= dt).OnlyEnforceIf(up)
                m.Add(t[sb] - t[sa] >= dt).OnlyEnforceIf(up.Not())
    # objective: tracks, doglegs
    H = m.NewIntVar(0, K - 1, 'H')
    for s in sid:
        m.Add(H >= t[s])
    dl = []
    for n in segs:
        for k in range(len(segs[n]) - 1):
            d = m.NewBoolVar('')
            m.Add(t[(n, k)] == t[(n, k + 1)]).OnlyEnforceIf(d.Not())
            dl.append(d)
    # a segment with pins on both sides (top = P row, bot = N row) -> its track as near
    # the channel centre as possible (equal P / N stub lengths); one-sided segments toward their side.  Tracks first, then doglegs.
    sym = []
    if os.environ.get('ILP_CH_SYM', '1') == '1':
        for (n, k) in sid:
            a0, a1 = segs[n][k]
            sides = {p[2] for p in pins if p[0] == n and a0 - 1e-6 <= round(p[1], 4) <= a1 + 1e-6}
            if sides == {'top', 'bot'}:
                d = m.NewIntVar(0, 2 * K, '')
                m.AddAbsEquality(d, 2 * t[(n, k)] - H)
                sym.append(d)
            elif sides == {'top'}:
                d = m.NewIntVar(0, K, ''); m.Add(d == H - t[(n, k)]); sym.append(d)
            elif sides == {'bot'}:
                sym.append(t[(n, k)])
    m.Minimize(100000 * H + 1000 * sum(dl) + sum(sym))
    sol = cp_model.CpSolver()
    if os.environ.get('ILP_DET') == '1':               # reproducible runs (code-cleanup checks): one worker, fixed seed
        workers = 1; sol.parameters.random_seed = 7
    sol.parameters.max_time_in_seconds = time_limit
    sol.parameters.num_workers = workers
    st = sol.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return dict(status=sol.StatusName(st), K=None, lb=lb, cycle_pairs=len(pairs))
    tr = {s: sol.Value(t[s]) for s in sid}
    Kused = (max(tr.values()) + 1) if tr else 0           # no channel nets -> 0 tracks
    tracks = [[s for s in sid if tr[s] == k] for k in range(Kused)]
    return dict(status=sol.StatusName(st), K=Kused, lb=lb, segs=segs, track=tr, tracks=tracks,
                doglegs=sum(sol.Value(d) for d in dl), time=sol.WallTime())
