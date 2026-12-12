// Birdhouse HCM — signalized intersection capacity and level of service.
// Follows the Highway Capacity Manual signalized-intersection method (Chapter 19 core procedure):
// lane groups, adjusted saturation flow, capacity, v/c, control delay (uniform delay with progression
// adjustment + incremental delay), LOS, critical v/c and an approximate 95th-percentile queue.
// Planning/operational screening tool — verify against HCS or Synchro before using in a stamped study.
(function (root) {
  const DIRS = ['NB', 'EB', 'SB', 'WB'];
  const OPP = { NB: 'SB', SB: 'NB', EB: 'WB', WB: 'EB' };
  const LOS = d => d <= 10 ? 'A' : d <= 20 ? 'B' : d <= 35 ? 'C' : d <= 55 ? 'D' : d <= 80 ? 'E' : 'F';
  // Lane-utilization factor by number of lanes in the group (HCM defaults).
  const FLU = { through: [1, 1, 0.952, 0.908, 0.88], left: [1, 1, 0.971, 0.94, 0.92], right: [1, 1, 0.885, 0.86, 0.84] };
  // Actuated incremental-delay k minimum by passage time (s); k = 0.5 for pretimed.
  const KMIN = [[2.0, 0.04], [2.5, 0.08], [3.0, 0.11], [3.5, 0.13], [4.0, 0.15], [4.5, 0.19], [5.0, 0.23]];
  const kMinFor = pt => { if (!pt) return 0.11; let k = KMIN[0][1]; KMIN.forEach(([p, v]) => { if (pt >= p) k = v; }); return k; };

  const num = (x, d) => (x === '' || x == null || isNaN(+x)) ? d : +x;

  function defaults() {
    return { T: 0.25, area: 'other', s0: 1900, C: 90, l1: 2, e: 2, ctrl: 'actuated', phf: 0.92, hv: 2, approaches: {}, phases: {} };
  }

  // Split an approach into lane groups: exclusive left, exclusive right, and the through group
  // (which also carries left or right traffic when there is no exclusive lane for it).
  function laneGroups(a) {
    const L = num(a.L, 0), T = num(a.T, 0), R = num(a.R, 0), lanes = num(a.lanes, Math.max(1, L + T + R));
    let extra = Math.max(0, L + T + R - lanes);
    const shTR = R > 0 && T > 0 && extra > 0 ? Math.min(R, extra) : 0; extra -= shTR;
    const shLT = L > 0 && T > 0 && extra > 0 ? Math.min(L, extra) : 0;
    const exL = L - shLT, exR = R - shTR, thru = Math.max(T, exL || exR ? T : lanes - exL - exR);
    const g = [];
    if (exL > 0) g.push({ type: 'left', lanes: exL, movs: ['L'] });
    const tm = ['T']; if (exL <= 0) tm.unshift('L'); if (exR <= 0) tm.push('R');
    if (thru > 0) g.push({ type: 'through', lanes: thru, movs: tm });
    if (exR > 0) g.push({ type: 'right', lanes: exR, movs: ['R'] });
    if (!g.length) g.push({ type: 'through', lanes: 1, movs: ['L', 'T', 'R'] });
    return g;
  }

  // Permitted left-turn saturation flow (veh/h/ln) against an opposing flow vo (veh/h): gap acceptance,
  // critical headway 4.5 s, follow-up 2.5 s. Returns at least the sneaker-only value.
  function sPermitted(vo) {
    if (vo <= 0) return 1700;
    const tc = 4.5, tf = 2.5;
    return vo * Math.exp(-vo * tc / 3600) / (1 - Math.exp(-vo * tf / 3600));
  }

  function analyze(inp) {
    const P = Object.assign(defaults(), inp);
    const C = num(P.C, 90), T = num(P.T, 0.25), s0 = num(P.s0, 1900), l1 = num(P.l1, 2), e = num(P.e, 2);
    const ph = p => P.phases[p] || {};
    const green = p => { const x = ph(p); return Math.max(0, num(x.G, 0) + e - l1); };            // effective green
    const lost = p => { const x = ph(p); return num(x.Y, 4) + num(x.AR, 1) - e + l1; };              // lost time per phase
    const warn = [];
    const groups = [];

    DIRS.forEach(dir => {
      const a = P.approaches[dir]; if (!a) return;
      const V = a.V || {}, phf = num(a.phf, num(P.phf, 0.92)), hv = num(a.hv, num(P.hv, 2));
      const rtor = num(a.rtor, 0);
      const vol = { L: num(V.L, 0) / phf, T: num(V.T, 0) / phf, R: Math.max(0, num(V.R, 0) - rtor) / phf, U: num(V.U, 0) / phf };
      vol.L += vol.U;
      const fw = num(a.w, 12) < 10 ? 0.96 : num(a.w, 12) >= 13 ? 1.04 : 1.0;
      const fHV = 100 / (100 + hv);                // E_T = 2.0
      const fg = 1 - num(a.grade, 0) / 200;
      const fa = P.area === 'cbd' ? 0.9 : 1.0;
      const busF = N => Math.max(0.05, (N - 14.4 * num(a.bus, 0) / 3600) / N);
      const parkF = N => a.park ? Math.max(0.05, (N - 0.1 - 18 * num(a.Nm, 0) / 3600) / N) : 1;
      const mode = a.ltMode || 'perm';
      const pT = num(a.phaseT, 0), pL = num(a.phaseL, 0);
      laneGroups(a).forEach(gr => {
        const v = gr.movs.reduce((s, m) => s + (vol[m] || 0), 0);
        if (v <= 0 && gr.type !== 'through') return;
        const N = gr.lanes;
        const fLU = (FLU[gr.type] || FLU.through)[Math.min(4, N)];
        let base = s0 * N * fw * fHV * fg * fa * busF(N) * parkF(N) * fLU;
        const PL = v > 0 && gr.movs.includes('L') ? vol.L / v : 0;
        const PR = v > 0 && gr.movs.includes('R') ? vol.R / v : 0;
        const fRT = 1 / (1 + PR * (1.18 - 1));
        const o = P.approaches[OPP[dir]];
        const vo = o ? (num((o.V || {}).T, 0) + num((o.V || {}).R, 0)) / num(o.phf, num(P.phf, 0.92)) : 0;
        const oLanes = o ? Math.max(1, num(o.T, 1)) : 1;
        const gThru = pT ? green(pT) : 0;
        const oPh = o ? num(o.phaseT, 0) : 0;
        const gOpp = oPh ? green(oPh) : gThru;
        // Time the opposing queue takes to clear at the start of green (left turns can't filter until then).
        const qo = vo / oLanes / 3600, so = s0 * 0.95 / 3600;
        const gs = qo < so ? Math.min(gOpp, qo * (C - gOpp) / (so - qo)) : gOpp;
        const gu = Math.max(0, gThru - gs);
        let s, g, cap, phaseServed = pT, note = '';
        if (gr.type === 'left') {
          const sProt = base * 0.95;                      // E_L = 1.05 for protected lefts
          const sPerm = Math.min(base, sPermitted(vo) * N * fHV);
          const gProt = pL ? green(pL) : 0;
          const sneak = 2 * 3600 / C;
          if (mode === 'prot' || (mode === 'pp' && !pT)) {
            g = gProt; s = sProt; cap = s * g / C; phaseServed = pL; note = 'protected';
          } else if (mode === 'pp') {
            g = gProt + gu; s = sProt; cap = sProt * gProt / C + sPerm * gu / C + sneak; phaseServed = pL; note = 'protected + permitted';
          } else {
            g = gThru; s = sPerm; cap = sPerm * gu / C + sneak; note = 'permitted';
          }
          if (!pL && mode !== 'perm') warn.push(`${dir} left: no left-turn phase given, so it is analyzed as permitted.`);
        } else {
          let fLT = 1;
          if (PL > 0) {
            // Left turns in a shared lane: each left costs the through lane E_L through-car equivalents.
            const protShared = mode === 'prot' || mode === 'pp';
            const EL = protShared ? 1.05 : Math.min(15, (s0 * 0.95) / Math.max(1, sPermitted(vo)) * (gThru > 0 ? gThru / Math.max(1, gu) : 1));
            fLT = 1 / (1 + PL * (EL - 1));
            note = `shared left (E_L ${EL.toFixed(1)})`;
          }
          s = base * fRT * fLT; g = gThru; cap = s * g / C;
          if (gr.type === 'right') note = 'exclusive right';
        }
        if (!phaseServed) warn.push(`${dir} ${gr.type}: no phase number, so it has no green time.`);
        const X = cap > 0 ? v / cap : (v > 0 ? 9.99 : 0);
        const gC = g / C;
        const d1 = gC < 1 ? 0.5 * C * (1 - gC) ** 2 / (1 - Math.min(1, X) * gC) : 0;
        // Progression adjustment from the proportion of vehicles arriving on green (measured by the recorder when available).
        const Pg = a.P === '' || a.P == null ? gC : Math.min(1, Math.max(0, num(a.P, gC)));
        const PF = gC < 1 ? Math.min(1.0 + 0.6, (1 - Pg) / (1 - gC)) : 1;
        const pt = num(ph(phaseServed).pt, 3);
        const k = P.ctrl === 'pretimed' ? 0.5 : Math.min(0.5, (1 - 2 * kMinFor(pt)) * (Math.min(1, X) - 0.5) + kMinFor(pt));
        const kk = Math.max(kMinFor(pt), k);
        const d2 = cap > 0 ? 900 * T * ((X - 1) + Math.sqrt((X - 1) ** 2 + 8 * kk * 1 * X / (cap * T))) : 0;
        const d = d1 * PF + d2;
        // Average back of queue per lane, then an approximate 95th percentile.
        const vl = v / N, cl = cap / N;
        const Q1 = vl * C / 3600 * (1 - gC) / (1 - Math.min(1, X) * gC) * Math.min(1.6, PF);
        const Q2 = cl > 0 ? 0.25 * cl * T * ((X - 1) + Math.sqrt((X - 1) ** 2 + 8 * 0.5 * X / (cl * T))) : 0;
        const Q = Q1 + Q2, Q95 = Q + 1.645 * Math.sqrt(Math.max(Q, 0.1)) + 0.5;
        groups.push({
          dir, type: gr.type, movs: gr.movs.join(''), lanes: N, v: Math.round(v), s: Math.round(s), g: +g.toFixed(1), gC: +gC.toFixed(3),
          cap: Math.round(cap), X: +X.toFixed(2), d1: +d1.toFixed(1), PF: +PF.toFixed(2), d2: +d2.toFixed(1), delay: +d.toFixed(1),
          los: X > 1 ? 'F' : LOS(d), Q95: +Q95.toFixed(1), Q95ft: Math.round(Q95 * 25), y: s > 0 ? v / s : 0, phase: phaseServed, note
        });
      });
    });

    // Approach and intersection results (volume-weighted delay).
    const apps = {};
    groups.forEach(g => { const a = apps[g.dir] = apps[g.dir] || { v: 0, vd: 0 }; a.v += g.v; a.vd += g.v * g.delay; });
    Object.values(apps).forEach(a => { a.delay = a.v ? +(a.vd / a.v).toFixed(1) : 0; a.los = LOS(a.delay); });
    const tv = groups.reduce((s, g) => s + g.v, 0), td = groups.reduce((s, g) => s + g.v * g.delay, 0);
    const delay = tv ? +(td / tv).toFixed(1) : 0;

    // Critical flow ratios through the standard dual-ring, two-barrier structure.
    const yPh = {};
    groups.forEach(g => { if (g.phase) yPh[g.phase] = Math.max(yPh[g.phase] || 0, g.y); });
    const ringSum = (r) => r.reduce((s, p) => s + (yPh[p] || 0), 0);
    const ringLost = (r) => r.filter(p => P.phases[p] && num(P.phases[p].G, 0) > 0).reduce((s, p) => s + lost(p), 0);
    let Yc = 0, L = 0; const crit = [];
    [[[1, 2], [5, 6]], [[3, 4], [7, 8]]].forEach(([r1, r2]) => {
      const pick = ringSum(r1) >= ringSum(r2) ? r1 : r2;
      Yc += ringSum(pick); L += ringLost(pick); crit.push(...pick.filter(p => yPh[p]));
    });
    const Xc = C > L ? +(Yc * C / (C - L)).toFixed(2) : null;
    return { groups, apps, delay, los: LOS(delay), Yc: +Yc.toFixed(3), L: +L.toFixed(1), Xc, crit, C, warn: [...new Set(warn)] };
  }

  const api = { analyze, laneGroups, sPermitted, defaults, LOS, DIRS, OPP };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.HCM = api;
})(this);
