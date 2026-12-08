"""place.py -- placement of the cell (bottom device row + channel + top device row) with CP-SAT.
Ideas from CPCellUCSD (x / flip variables, pairwise diffusion-sharing selectors) and LibreCell; geometry from gen_cell.

Variables: x (left edge of the device column, 5 nm units), swap (S/D orientation, single-finger devices only), for every same-row pair:
  order (a left of b) and share (b abuts a on shared diffusion: x_b = x_a + nf_a * p, a's right S/D net == b's left S/D net, same
  finger width and L).  Not shared -> x_b >= x_a + wd_a + gap + pad_b (diff-to-diff gap, LV gate-contact pad).
Net spans in the channel: lo_n <= every pin x <= hi_n (left edge-pin nets reach the left edge, right edge-pin nets reach the
  right edge).  Channel tracks in the same model: one trunk track t_n per net; vertical constraint: a top pin of A closer
  than vdist to a bottom pin of B -> t_A > t_B; horizontal: spans closer than HSEP -> different tracks.  No initial solution.
Objective: cell area = W x (row heights + tracks x track pitch), then total span (wire) as tie-breaker.
place(...) -> dict(x={dev: xl}, swap={dev: bool}, W=um, K=tracks, tracks={net: t}, status)"""
import os
from ortools.sat.python import cp_model

U = 200              # 1 um = 200 units (5 nm grid)
HSEP = 0.75          # different nets on one track: x spans at least this far apart (as ilp/channel.py)


def place(rows, geo, pins_at, x_start, gap, pad, ext_left, ext_right, h_fix, track_pitch=0.80, w_max=None,
          time_limit=300.0, workers=32, vdist=0.39, sample=0.40, round_limit=30.0,
          finish_limit=120.0, share_ok=None, seq=None, match=None):
    """rows: {'bot': [dev], 'top': [dev]}; geo(dev) -> dict(nf, p, fw, l, wd); pins_at(dev, swap, side) -> [(net, x_offset)] channel pins
    of the device placed at xl = 0; pad(dev) -> left clearance (LV gate contact); ext_left / ext_right: nets that must reach the
    left / right edge; h_fix: cell height without the channel (um); share_ok(p, swap_p, q, swap_q) -> False forbids q abutting p
    on shared diffusion in that orientation (e.g. two LV gate pads on the shared stripe); seq: [[dev, ...]] lists whose devices must stand
    left -> right in that order"""
    m = cp_model.CpModel()
    devs = rows['bot'] + rows['top']
    side = {d: s for s in ('bot', 'top') for d in rows[s]}
    G = {d: geo(d) for d in devs}
    wsum = sum(G[d]['wd'] + gap + pad(d) for d in devs)
    WM = int(round((w_max or (x_start + wsum + 2.0)) * U))
    x = {d: m.NewIntVar(int(round((x_start + pad(d)) * U)), WM, f'x_{d}') for d in devs}
    sw = {d: (m.NewBoolVar(f'sw_{d}') if G[d]['nf'] == 1 else None) for d in devs}
    W = m.NewIntVar(0, WM, 'W')
    for d in devs:
        m.Add(W >= x[d] + int(round(G[d]['wd'] * U)))

    def ends(d, s):                                   # (left net, right net) of device d for swap value s
        g = G[d]
        if g['nf'] == 1:
            return (g['d'], g['s']) if s else (g['s'], g['d'])
        return (g['s'], g['s']) if g['nf'] % 2 == 0 else (g['s'], g['d'])

    def swaps(d):
        return (False, True) if sw[d] is not None else (False,)

    def lit(d, s):                                    # literal "swap(d) == s" (None = always true)
        if sw[d] is None:
            return None
        return sw[d] if s else sw[d].Not()
    shares, ordv = [], {}
    for rname, lst in rows.items():
        for i, a in enumerate(lst):
            for b in lst[i + 1:]:
                o = m.NewBoolVar(f'o_{a}_{b}')        # a left of b
                ordv[a, b] = o
                for (p, q, oq) in ((a, b, o), (b, a, o.Not())):
                    gp, gq = G[p], G[q]
                    ok_geo = abs(gp['fw'] - gq['fw']) < 1e-6 and abs(gp['l'] - gq['l']) < 1e-9 and pad(q) <= 0.15 + 1e-9
                    combos = [(s1, s2) for s1 in swaps(p) for s2 in swaps(q) if ends(p, s1)[1] == ends(q, s2)[0]
                              and (share_ok is None or share_ok(p, s1, q, s2))] if ok_geo else []
                    if combos:
                        sh = m.NewBoolVar(f'sh_{p}_{q}')
                        m.AddImplication(sh, oq)
                        m.Add(x[q] == x[p] + int(round(gp['nf'] * gp['p'] * U))).OnlyEnforceIf(sh)
                        for s1 in swaps(p):
                            for s2 in swaps(q):
                                if (s1, s2) not in combos:
                                    cl = [sh.Not()] + [l.Not() for l in (lit(p, s1), lit(q, s2)) if l is not None]
                                    m.AddBoolOr(cl)
                        shares.append((p, q, sh))
                        m.Add(x[q] >= x[p] + int(round((gp['wd'] + gap + pad(q)) * U))).OnlyEnforceIf([oq, sh.Not()])
                    else:
                        m.Add(x[q] >= x[p] + int(round((gp['wd'] + gap + pad(q)) * U))).OnlyEnforceIf(oq)
    for lst in (seq or []):                           # required left -> right order (same row)
        for a, b in zip(lst, lst[1:]):
            if (a, b) in ordv:
                m.Add(ordv[a, b] == 1)
            elif (b, a) in ordv:
                m.Add(ordv[b, a] == 0)
            m.Add(x[b] > x[a])
    # common-centroid groups ([A units], [B units], [units in pattern order, e.g. A0 B0 B1 A1 A2 B2 B3 A3], optional
    #   [left dummy, right dummy]) -- one row, equal unit
    #   size, the units left -> right in the pattern order, sum x_A == sum x_B (same centroid), the units at mirrored pattern
    #   positions with opposite S/D orientation
    for grp in (match or []):
        A, B, seq = grp[0], grp[1], grp[2]
        us = list(A) + list(B)
        if any(u not in x for u in us) or len({side[u] for u in us}) != 1:
            return dict(status='MATCH_SPLIT', rounds=0)
        if len({(round(G[u]['wd'], 4), G[u]['nf']) for u in us}) != 1 or len({pad(u) for u in us}) != 1:
            return dict(status='MATCH_SIZE', rounds=0)
        m.Add(sum(x[u] for u in A) == sum(x[u] for u in B))
        for p_, q_ in zip(seq, seq[1:]):
            m.Add(x[q_] > x[p_])
        for k_ in range(len(seq) // 2):
            a_, b_ = seq[k_], seq[len(seq) - 1 - k_]
            if sw[a_] is not None and sw[b_] is not None:
                m.Add(sw[a_] != sw[b_])
        # dummies (grp[3] = [left, right], *.DUMMY): left dummy, the units, right dummy stand together -- every other device
        #   of the row is left of the group's first device or right of its last one
        dl, dr = (grp[3] if len(grp) > 3 else (None, None))
        if dl or dr:
            whole = ([dl] if dl else []) + list(seq) + ([dr] if dr else [])
            if any(u not in x for u in whole) or len({side[u] for u in whole}) != 1:
                return dict(status='MATCH_SPLIT', rounds=0)
            if dl:
                m.Add(x[seq[0]] > x[dl])
            if dr:
                m.Add(x[dr] > x[seq[-1]])
            # ... and right next to the units: a dummy stands at most one unit step (the largest step between two units of
            #   the pattern) from its end unit, the left and right dummy at the same step (mirror-symmetric group)
            gmax = m.NewIntVar(0, WM, f'dgap_{seq[0]}')
            m.AddMaxEquality(gmax, [x[q_] - x[p_] for p_, q_ in zip(seq, seq[1:])])
            if dl:
                m.Add(x[seq[0]] - x[dl] <= gmax)
            if dr:
                m.Add(x[dr] - x[seq[-1]] <= gmax)
            if dl and dr:
                m.Add(x[seq[0]] - x[dl] == x[dr] - x[seq[-1]])
            first, last = whole[0], whole[-1]
            for z in rows[side[first]]:
                if z in whole:
                    continue
                left = ordv[z, first] if (z, first) in ordv else ordv[first, z].Not()
                right = ordv[last, z] if (last, z) in ordv else ordv[z, last].Not()
                m.AddBoolOr([left, right])
    for d in devs:                                    # at most one sharing neighbour per side
        m.Add(sum(sh for p, q, sh in shares if p == d) <= 1)
        m.Add(sum(sh for p, q, sh in shares if q == d) <= 1)
    # channel spans
    netpins = {}
    for d in devs:
        for s in swaps(d):
            for n, off in pins_at(d, s, side[d]):
                netpins.setdefault(n, []).append((d, s, off))
    nets = sorted(netpins)                            # every net with a channel pin gets a trunk (the engine draws one per net)
    lo, hi = {}, {}
    for n in nets:
        lo[n] = m.NewIntVar(0, WM, f'lo_{n}'); hi[n] = m.NewIntVar(0, WM, f'hi_{n}')
        m.Add(lo[n] <= hi[n])
        for d, s, off in netpins[n]:
            e = x[d] + int(round(off * U))
            l_ = lit(d, s)
            if l_ is None:
                m.Add(lo[n] <= e); m.Add(hi[n] >= e)
            else:
                m.Add(lo[n] <= e).OnlyEnforceIf(l_); m.Add(hi[n] >= e).OnlyEnforceIf(l_)
        if n in ext_left:
            m.Add(lo[n] == 0)
        if n in ext_right:
            m.Add(hi[n] >= W)
    # ---- channel tracks inside the placement model (vertical constraints included; no initial solution)
    #   one trunk track t_n per channel net; vertical: a top pin of A closer than vdist to a bottom pin of B -> t_A > t_B;
    #   horizontal: two nets whose spans come closer than HSEP -> different tracks.  Height = rows + tracks x pitch.
    K = max(1, len(nets))
    t = {n: m.NewIntVar(0, K - 1, f't_{n}') for n in nets}
    above = {}

    def ordv(a_, b_):                                 # literal: t_a > t_b
        if (a_, b_) not in above:
            v = m.NewBoolVar(f'ab_{a_}_{b_}')
            m.Add(t[a_] >= t[b_] + 1).OnlyEnforceIf(v)
            above[(a_, b_)] = v
        return above[(a_, b_)]
    VD = int(round(vdist * U))
    tops = [(n, d, s_, off) for n in nets for (d, s_, off) in netpins.get(n, []) if side[d] == 'top']
    bots = [(n, d, s_, off) for n in nets for (d, s_, off) in netpins.get(n, []) if side[d] == 'bot']
    vpairs = [(pa, pb) for pa in tops for pb in bots if pa[0] != pb[0]]
    added = set()

    def add_vertical(k):                              # exact vertical constraint of pin pair k (as in the full model)
        if k in added:
            return
        added.add(k)
        (na, da, sa, oa), (nb, db, sb, ob) = vpairs[k]
        ea = x[da] + int(round(oa * U)); eb = x[db] + int(round(ob * U))
        f1 = m.NewBoolVar(''); f2 = m.NewBoolVar('')
        m.Add(ea - eb >= VD).OnlyEnforceIf(f1); m.Add(eb - ea >= VD).OnlyEnforceIf(f2)
        m.AddBoolOr([f1, f2, ordv(na, nb)] + [l.Not() for l in (lit(da, sa), lit(db, sb)) if l is not None])
    nvc = len(vpairs)
    HS = int(round(HSEP * U))
    for i, a_ in enumerate(nets):
        for b_ in nets[i + 1:]:
            s1 = m.NewBoolVar(''); s2 = m.NewBoolVar('')
            m.Add(hi[a_] + HS <= lo[b_]).OnlyEnforceIf(s1); m.Add(hi[b_] + HS <= lo[a_]).OnlyEnforceIf(s2)
            m.AddBoolOr([s1, s2, ordv(a_, b_), ordv(b_, a_)])
    Kt = m.NewIntVar(1, K, 'K')
    for n in nets:
        m.Add(Kt >= t[n] + 1)
    # redundant lower bound (always valid): tracks >= nets whose spans cover a sample column (channel density)
    c = x_start
    while c * U < WM:
        cu = int(round(c * U)); cov = []
        for n in nets:
            b1 = m.NewBoolVar(''); b2 = m.NewBoolVar(''); cv = m.NewBoolVar('')
            m.Add(lo[n] <= cu).OnlyEnforceIf(b1); m.Add(lo[n] > cu).OnlyEnforceIf(b1.Not())
            m.Add(hi[n] >= cu).OnlyEnforceIf(b2); m.Add(hi[n] < cu).OnlyEnforceIf(b2.Not())
            m.AddBoolOr([b1.Not(), b2.Not(), cv]); cov.append(cv)
        m.Add(Kt >= sum(cov))
        c += sample
    # symmetry breaking: devices with identical nets, size and row keep their netlist order (left to right)
    sig = {}
    for d in devs:
        g_ = G[d]; dd = geo(d)
        key = (side[d], g_['nf'], round(g_['fw'], 4), round(g_['l'], 4), dd.get('s'), dd.get('d'), dd.get('g'), dd.get('b'))
        sig.setdefault(key, []).append(d)
    for grp in sig.values():
        for a_, b_ in zip(grp, grp[1:]):
            m.Add(x[a_] <= x[b_])
    Hu = m.NewIntVar(0, int((h_fix + track_pitch * K + 1) * U), 'H')
    m.Add(Hu == int(round(h_fix * U)) + int(round(track_pitch * U)) * Kt)
    area = m.NewIntVar(0, WM * int((h_fix + track_pitch * K + 1) * U), 'area')
    m.AddMultiplicationEquality(area, [W, Hu])
    span = sum(hi[n] - lo[n] for n in nets)
    m.Minimize(area * 4 + span)
    sol = cp_model.CpSolver()
    if os.environ.get('ILP_DET') == '1':               # reproducible runs (code-cleanup checks): one worker, fixed seed
        workers = 1; sol.parameters.random_seed = 7
    sol.parameters.num_workers = workers
    rounds, t_used, st, viol, final = 0, 0.0, None, [], False
    while True:
        rounds += 1
        # lazy rounds short, the round after the last violation gets the remaining time (optimality)
        sol.parameters.max_time_in_seconds = max(5.0, (time_limit - t_used) if final else min(round_limit, time_limit - t_used))
        st = sol.Solve(m)
        t_used += sol.WallTime()
        if st == cp_model.UNKNOWN and t_used < time_limit - 1.0:
            final = True                              # no solution within a short round (large cell):
            continue                                  # the next round gets all the remaining time instead of giving up
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return dict(status=sol.StatusName(st), rounds=rounds)
        X = {d: sol.Value(x[d]) for d in devs}
        SW = {d: (bool(sol.Value(sw[d])) if sw[d] is not None else False) for d in devs}
        T = {n: sol.Value(t[n]) for n in nets}
        # lazy constraints: exact vertical constraints where the solution violates them, plus every pin pair now within 2 x vdist
        viol, near = [], []
        for k, ((na, da, sa, oa), (nb, db, sb, ob)) in enumerate(vpairs):
            if k in added or SW[da] != sa or SW[db] != sb:
                continue
            dx = abs((X[da] + oa * U) - (X[db] + ob * U))
            if dx < VD and not T[na] > T[nb]:
                viol.append(k)
            elif dx < 2 * VD:
                near.append(k)
        _lf = os.environ.get('ILP_LOG')
        if _lf:
            import time as _t
            open(_lf, 'a').write(f'{_t.strftime("%H:%M:%S")}   round {rounds}: {sol.StatusName(st)}, {len(viol)} violated, '
                                  f'{len(added)} vertical constraints in, objective {sol.ObjectiveValue():.0f} bound '
                                  f'{sol.BestObjectiveBound():.0f}, {t_used:.0f} s\n')
        if not viol:
            if final or st == cp_model.OPTIMAL or t_used >= time_limit:
                break                                 # violation-free and (optimal or out of time)
            final = True                              # no violation left: spend the rest of the time on optimality
        else:
            final = False                             # the long solve moved somewhere new: back to short rounds
        for k in viol + near:
            add_vertical(k)
        m.ClearHints()                                # previous round's solution as the start of the next round
        for d in devs:
            m.AddHint(x[d], X[d])
            if sw[d] is not None:
                m.AddHint(sw[d], SW[d])
        for n in nets:
            m.AddHint(t[n], T[n])
        if t_used >= time_limit:
            break
    if viol:
        # time is up with violations left: finish with ALL remaining vertical constraints (the full model), started from
        # the last round's solution, extra time finish_limit -> a violation-free layout (or an honest failure)
        for k in range(len(vpairs)):
            add_vertical(k)
        sol.parameters.max_time_in_seconds = finish_limit
        st = sol.Solve(m)
        t_used += sol.WallTime(); rounds += 1
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return dict(status='FEASIBLE_VIOLATED', rounds=rounds)
        X = {d: sol.Value(x[d]) for d in devs}
        SW = {d: (bool(sol.Value(sw[d])) if sw[d] is not None else False) for d in devs}
        T = {n: sol.Value(t[n]) for n in nets}
        viol = []
    return dict(status=sol.StatusName(st) if not viol else 'FEASIBLE_VIOLATED', x={d: X[d] / U for d in devs}, swap=SW,
                W=sol.Value(W) / U, D=sol.Value(Kt), K=sol.Value(Kt), tracks=T, vconstraints=len(added), vpairs=nvc,
                rounds=rounds, bound=sol.BestObjectiveBound(), objective=sol.ObjectiveValue(),
                shares=[(p, q) for p, q, sh in shares if sol.Value(sh)], time=t_used)
