// Birdhouse Traffic Recorder — analysis (pure functions, no DOM). Works in the browser and in Node for tests.
(function (root) {
  const LEGS = ['N', 'E', 'S', 'W'];
  const DIRS = ['NB', 'EB', 'SB', 'WB'];
  const HEAVY = new Set(['truck', 'bus']);

  // Turn made by a vehicle travelling `appr` (NB/EB/SB/WB) that leaves heading `exitDir` (N/E/S/W or NB...).
  function turnOf(appr, exitDir) {
    const h = LEGS.indexOf(String(appr)[0]), d = LEGS.indexOf(String(exitDir)[0]);
    if (h < 0 || d < 0) return '?';
    return ['T', 'R', 'U', 'L'][(d - h + 4) % 4];
  }
  // The leg a vehicle travelling `appr` enters from (NB comes from the S leg).
  function legOf(appr) { return LEGS[(LEGS.indexOf(String(appr)[0]) + 2) % 4]; }

  function parseTs(s) {
    s = String(s).trim();
    if (/^\d+(\.\d+)?$/.test(s)) { const n = +s; return n > 1e12 ? n : n * 1000; }
    const t = Date.parse(s.replace(' ', 'T'));
    return isNaN(t) ? null : t;
  }

  // CSV rows: ts,unit,kind,a,b,c
  //   veh: ts,unit,veh,approach(NB/EB/SB/WB),movement(L/T/R/U/?),class(car/truck/bus/motorcycle/bicycle)
  //   ped: ts,unit,ped,crosswalk(N/E/S/W),,
  //   sig: ts,unit,sig,phase(1-8),state(G/Y/R/D/F),
  function parseCSV(text) {
    const out = { veh: [], sig: [], ped: [], bad: 0 };
    String(text).split(/\r?\n/).forEach(line => {
      line = line.trim();
      if (!line || line[0] === '#' || /^ts\s*,/i.test(line)) return;
      const f = line.split(',').map(x => x.trim());
      const t = parseTs(f[0]);
      if (t == null) { out.bad++; return; }
      const kind = (f[2] || '').toLowerCase();
      if (kind === 'veh') {
        const a = (f[3] || '').toUpperCase();
        if (!DIRS.includes(a)) { out.bad++; return; }
        const m = (f[4] || '?').toUpperCase()[0] || '?';
        out.veh.push({ t, u: f[1], a, m: 'LTRU'.includes(m) ? m : '?', c: (f[5] || 'car').toLowerCase() });
      } else if (kind === 'sig') {
        const p = parseInt(f[3], 10), s = (f[4] || '').toUpperCase()[0];
        if (!(p >= 1 && p <= 16) || !'GYRDF'.includes(s || '#')) { out.bad++; return; }
        out.sig.push({ t, u: f[1], p, s });
      } else if (kind === 'ped') {
        out.ped.push({ t, u: f[1], x: (f[3] || '').toUpperCase() });
      } else out.bad++;
    });
    out.veh.sort((a, b) => a.t - b.t); out.ped.sort((a, b) => a.t - b.t);
    // Several units can see the same signal head: keep one unit's record per phase (the one with the most changes).
    const per = {};
    out.sig.forEach(e => { const k = e.p + '|' + e.u; per[k] = (per[k] || 0) + 1; });
    const pick = {};
    Object.entries(per).forEach(([k, n]) => { const [p, u] = k.split('|'); if (!pick[p] || n > per[p + '|' + pick[p]]) pick[p] = u; });
    out.dupSig = Object.keys(per).length > Object.keys(pick).length;
    out.sig = out.sig.filter(e => pick[e.p] === e.u).sort((a, b) => a.t - b.t);
    out.units = [...new Set(out.veh.map(v => v.u).concat(out.sig.map(e => e.u)))];
    return out;
  }

  const BIN = 15 * 60000;
  // 15-minute bins covering the whole data span (empty bins included so peaks are honest).
  function bins(veh) {
    if (!veh.length) return [];
    const t0 = Math.floor(veh[0].t / BIN) * BIN, t1 = Math.floor(veh[veh.length - 1].t / BIN) * BIN;
    const arr = [];
    for (let t = t0; t <= t1; t += BIN) arr.push({ t, n: 0, heavy: 0, mov: {} });
    veh.forEach(v => {
      const b = arr[Math.floor((Math.floor(v.t / BIN) * BIN - t0) / BIN)];
      b.n++; if (HEAVY.has(v.c)) b.heavy++;
      const k = v.a + '-' + v.m; b.mov[k] = (b.mov[k] || 0) + 1;
    });
    return arr;
  }

  const hourOf = t => { const d = new Date(t); return d.getHours() + d.getMinutes() / 60; };

  // Peak hour = highest four consecutive 15-min bins whose start falls in [h0,h1).
  function peakHour(bs, h0 = 0, h1 = 24) {
    let best = null;
    for (let i = 0; i + 3 < bs.length; i++) {
      const s = hourOf(bs[i].t); if (s < h0 || s >= h1) continue;
      if (bs[i + 3].t - bs[i].t !== 3 * BIN) continue; // must be contiguous (same day)
      const four = bs.slice(i, i + 4), vol = four.reduce((a, b) => a + b.n, 0);
      if (!best || vol > best.vol) best = { i, vol, four };
    }
    if (!best || !best.vol) return null;
    const max15 = Math.max(...best.four.map(b => b.n)), heavy = best.four.reduce((a, b) => a + b.heavy, 0);
    const mov = {};
    best.four.forEach(b => Object.entries(b.mov).forEach(([k, n]) => { mov[k] = (mov[k] || 0) + n; }));
    return { start: best.four[0].t, end: best.four[0].t + 4 * BIN, vol: best.vol, max15, phf: +(best.vol / (4 * max15)).toFixed(2), heavyPct: +(100 * heavy / best.vol).toFixed(1), mov };
  }

  function peaks(bs) {
    return [
      ['AM peak (6–10)', 6, 10], ['Midday peak (10–15)', 10, 15], ['PM peak (15–19)', 15, 19], ['Highest hour (all day)', 0, 24]
    ].map(([label, a, b]) => ({ label, ph: peakHour(bs, a, b) }));
  }

  function totals(veh) {
    const byA = {}, byC = {}; veh.forEach(v => { byA[v.a] = (byA[v.a] || 0) + 1; byC[v.c] = (byC[v.c] || 0) + 1; });
    const days = new Set(veh.map(v => new Date(v.t).toDateString())).size;
    return { n: veh.length, byA, byC, days, start: veh.length ? veh[0].t : null, end: veh.length ? veh[veh.length - 1].t : null };
  }

  // ---------- Signal timing ----------
  const stat = a => {
    if (!a.length) return null;
    const s = [...a].sort((x, y) => x - y), mean = a.reduce((x, y) => x + y, 0) / a.length;
    const sd = Math.sqrt(a.reduce((x, y) => x + (y - mean) ** 2, 0) / a.length);
    const q = p => s[Math.min(s.length - 1, Math.floor(p * (s.length - 1) + 0.5))];
    return { n: a.length, mean, sd, min: s[0], max: s[s.length - 1], med: q(0.5), p95: q(0.95) };
  };

  function signal(sig) {
    if (!sig.length) return null;
    // Collapse each phase's events into intervals of one state.
    const byP = {};
    sig.forEach(e => { (byP[e.p] = byP[e.p] || []).push(e); });
    const phases = Object.keys(byP).map(Number).sort((a, b) => a - b);
    const iv = {};
    phases.forEach(p => {
      const ev = byP[p], out = [];
      ev.forEach(e => { if (!out.length || out[out.length - 1].s !== e.s) out.push({ s: e.s, t: e.t }); });
      for (let i = 0; i < out.length; i++) out[i].end = i + 1 < out.length ? out[i + 1].t : null;
      iv[p] = out;
    });
    const greens = p => iv[p].filter(x => x.s === 'G' && x.end != null);
    const span = [sig[0].t, sig[sig.length - 1].t];

    // Phases whose greens overlap run together (same barrier, different rings).
    const overlap = (a, b) => {
      let o = 0; const gb = greens(b);
      greens(a).forEach(x => gb.forEach(y => { o += Math.max(0, Math.min(x.end, y.end) - Math.max(x.t, y.t)); }));
      return o;
    };
    const tot = {}; phases.forEach(p => { tot[p] = greens(p).reduce((s, x) => s + x.end - x.t, 0); });
    const compat = {}; phases.forEach(a => { compat[a] = phases.filter(b => b !== a && tot[a] && overlap(a, b) / Math.min(tot[a], tot[b] || 1) > 0.05); });

    // Reference phase for cycle length: the one served most often with the steadiest spacing.
    let ref = phases[0], refN = -1;
    phases.forEach(p => { const n = greens(p).length; if (n > refN) { ref = p; refN = n; } });
    const gs = greens(ref).map(x => x.t), cyc = [];
    for (let i = 1; i < gs.length; i++) { const d = (gs[i] - gs[i - 1]) / 1000; if (d > 20 && d < 300) cyc.push(d); }
    const cycle = stat(cyc);

    // Phase order inside each cycle of the reference phase.
    const seqCount = {};
    for (let i = 0; i + 1 < gs.length; i++) {
      const a = gs[i], b = gs[i + 1]; if ((b - a) / 1000 >= 300) continue;
      const starts = [];
      phases.forEach(p => { const g = iv[p].find(x => x.s === 'G' && x.t >= a && x.t < b); if (g) starts.push([g.t, p]); });
      starts.sort((x, y) => x[0] - y[0]);
      const key = starts.map(x => x[1]).join('-'); seqCount[key] = (seqCount[key] || 0) + 1;
    }
    const seq = Object.entries(seqCount).sort((a, b) => b[1] - a[1]);

    const nCycles = cyc.length;
    const rows = phases.map(p => {
      const G = [], Y = [], AR = [];
      iv[p].forEach((x, i) => {
        if (x.end == null) return;
        const d = (x.end - x.t) / 1000;
        if (x.s === 'G') G.push(d);
        if (x.s === 'Y') {
          Y.push(d);
          // Red clearance: from end of yellow to the next green of a phase that never runs with this one.
          let nxt = null;
          phases.forEach(q => {
            if (q === p || compat[p].includes(q)) return;
            const g = iv[q].find(z => z.s === 'G' && z.t >= x.end); if (g && (nxt == null || g.t < nxt)) nxt = g.t;
          });
          if (nxt != null && (nxt - x.end) / 1000 < 8) AR.push((nxt - x.end) / 1000);
        }
      });
      const g = stat(G), y = stat(Y), ar = stat(AR);
      const split = g ? g.mean + (y ? y.mean : 0) + (ar ? ar.mean : 0) : null;
      const mode = !g ? '—' : (g.n < 3 ? 'too few' : (g.sd / g.mean < 0.08 ? 'fixed / max-out' : 'actuated'));
      const served = g ? g.n : 0;
      return {
        p, served, g, y, ar, split, mode, with: compat[p],
        pctCycle: split && cycle ? +(100 * split / cycle.med).toFixed(0) : null,
        skipPct: nCycles && p !== ref ? Math.max(0, +(100 * (1 - served / (nCycles + 1))).toFixed(0)) : 0
      };
    });
    const flash = sig.some(e => e.s === 'F');
    return { phases, ref, cycle, seq, rows, span, flash, iv };
  }

  // Rough volume-to-capacity per phase: v / (1800 veh/hr/lane x lanes x g/C). For screening only.
  function vc(ph, sigRes, approaches) {
    if (!ph || !sigRes || !sigRes.cycle) return [];
    const C = sigRes.cycle.med, out = [];
    (approaches || []).forEach(a => {
      [['T', a.phaseT, (a.T || 0) || 1, ['T', 'R']], ['L', a.phaseL, a.L || 0, ['L', 'U']]].forEach(([grp, p, lanes, movs]) => {
        p = +p; if (!p) return;
        const r = sigRes.rows.find(x => x.p === p); if (!r || !r.g) return;
        if (grp === 'L' && !lanes) lanes = 1;
        const v = movs.reduce((s, m) => s + (ph.mov[a.dir + '-' + m] || 0), 0);
        const cap = 1800 * lanes * (r.g.mean + (r.y ? r.y.mean : 0) - 2) / C;
        out.push({ dir: a.dir, grp, p, lanes, v, cap: Math.round(cap), vc: cap > 0 ? +(v / cap).toFixed(2) : null });
      });
    });
    return out;
  }

  // ---------- Demo data: a 4-leg 8-phase actuated signal, 6 am to 7 pm ----------
  function demo(dayStr) {
    let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const day = new Date((dayStr || '2026-12-03') + 'T00:00:00').getTime();
    const lines = ['ts,unit,kind,a,b,c'];
    const iso = t => { const d = new Date(t), z = n => String(n).padStart(2, '0'); return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}T${z(d.getHours())}:${z(d.getMinutes())}:${z(d.getSeconds())}.${String(d.getMilliseconds()).padStart(3, '0')}`; };
    const rate = h => 0.25 + 1.1 * Math.exp(-((h - 7.75) ** 2) / 0.5) + 0.55 * Math.exp(-((h - 12.25) ** 2) / 1.2) + 1.3 * Math.exp(-((h - 16.75) ** 2) / 0.8); // relative
    const share = { NB: [0.12, 0.76, 0.12], SB: [0.1, 0.78, 0.12], EB: [0.2, 0.6, 0.2], WB: [0.18, 0.64, 0.18] };
    const base = { NB: 420, SB: 380, EB: 190, WB: 170 }; // veh/hr at relative rate 1
    const t0 = day + 6 * 3600e3, t1 = day + 19 * 3600e3;
    const ev = [];
    Object.keys(base).forEach(a => {
      let t = t0;
      while (t < t1) {
        const lam = base[a] * rate(hourOf(t)) / 3600e3; t += -Math.log(1 - rnd()) / lam;
        if (t >= t1) break;
        const r = rnd(), s = share[a], m = r < s[0] ? 'L' : r < s[0] + s[1] ? 'T' : 'R';
        const c = rnd() < 0.05 ? 'truck' : rnd() < 0.01 ? 'bus' : 'car';
        ev.push([t, `${iso(t)},U1,veh,${a},${m},${c}`]);
      }
    });
    // Signal: barrier 1 = (1,5) then (2,6) main street N-S; barrier 2 = (3,7) then (4,8).
    let t = t0; const Y = 4, AR = 2;
    const push = (tt, p, s) => ev.push([tt, `${iso(tt)},U1,sig,${p},${s},`]);
    [1, 2, 3, 4, 5, 6, 7, 8].forEach(p => push(t - 1000, p, 'R'));
    while (t < t1) {
      const pk = rate(hourOf(t)) > 1;
      const gL = pk ? 12 + 4 * rnd() : 7 + 3 * rnd(), gM = pk ? 38 + 3 * rnd() : 22 + 10 * rnd(), gS3 = pk ? 9 + 3 * rnd() : 6 + 2 * rnd(), gS = pk ? 20 + 3 * rnd() : 10 + 8 * rnd();
      const run = (pa, pb, g) => {
        push(t, pa, 'G'); push(t, pb, 'G'); t += g * 1000;
        push(t, pa, 'Y'); push(t, pb, 'Y'); t += Y * 1000; push(t, pa, 'R'); push(t, pb, 'R');
      };
      run(1, 5, gL); run(2, 6, gM); t += AR * 1000; run(3, 7, gS3); run(4, 8, gS); t += AR * 1000;
    }
    ev.sort((a, b) => a[0] - b[0]);
    return lines.concat(ev.map(e => e[1])).join('\n');
  }



  // ---------- OpenStreetMap: find the intersection, its legs, lanes and signals ----------
  const RANK = { motorway: 9, trunk: 8, primary: 7, secondary: 6, tertiary: 5, unclassified: 3, residential: 3, motorway_link: 4, trunk_link: 4, primary_link: 4, secondary_link: 4, tertiary_link: 4, service: 1 };
  const dist = (a, b) => { const k = Math.cos(a[0] * Math.PI / 180); return Math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k); };
  const bearing = (a, b) => { const k = Math.cos(a[0] * Math.PI / 180); return (Math.atan2((b[1] - a[1]) * k, b[0] - a[0]) * 180 / Math.PI + 360) % 360; };
  const compass = b => LEGS[Math.round(b / 90) % 4];

  function parseTurns(s, n) {
    // "left|through|through;right" -> {L,T,R} lane counts (a shared lane counts toward each movement it serves)
    const r = { L: 0, T: 0, R: 0, lanes: n };
    if (!s) return null;
    const parts = s.split('|'); r.lanes = parts.length;
    parts.forEach(p => {
      if (/left/.test(p)) r.L++;
      if (/through|none|^$/.test(p)) r.T++;
      if (/right/.test(p)) r.R++;
    });
    return r;
  }

  function osmApproaches(osm, lat, lon) {
    const els = (osm && osm.elements) || [];
    const ways = els.filter(e => e.type === 'way' && e.tags && RANK[e.tags.highway] != null && e.geometry);
    const signals = els.filter(e => e.type === 'node' && e.tags && e.tags.highway === 'traffic_signals').map(e => ({ id: e.id, lat: e.lat, lon: e.lon, dir: e.tags['traffic_signals:direction'] || '' }));
    // Candidate intersection nodes: shared by 2+ ways, or a through-way with a node in its middle counted twice.
    const cnt = {}, pos = {};
    ways.forEach(w => w.nodes.forEach((id, i) => {
      const legs = (i > 0 ? 1 : 0) + (i < w.nodes.length - 1 ? 1 : 0);
      cnt[id] = (cnt[id] || 0) + legs; pos[id] = [w.geometry[i].lat, w.geometry[i].lon];
    }));
    let best = null;
    Object.keys(cnt).forEach(id => {
      if (cnt[id] < 3) return;
      const d = dist([lat, lon], pos[id]);
      const sigBonus = signals.some(s => dist([s.lat, s.lon], pos[id]) < 25) ? -15 : 0;
      const score = d + sigBonus - 3 * cnt[id];
      if (!best || score < best.score) best = { id: +id, score, at: pos[id], legs: cnt[id] };
    });
    if (!best) return { center: null, approaches: [], signals, note: 'No intersection found near this point. Move the pin onto the intersection and try again.' };
    const C = best.at, legs = [];
    ways.forEach(w => w.nodes.forEach((id, i) => {
      if (id !== best.id) return;
      const t = w.tags, oneway = t.oneway === 'yes' || t.oneway === '1' || t.junction === 'roundabout' ? 1 : t.oneway === '-1' ? -1 : 0;
      const total = parseInt(t.lanes, 10) || null;
      const fw = parseInt(t['lanes:forward'], 10), bw = parseInt(t['lanes:backward'], 10);
      [[-1, i > 0], [1, i < w.nodes.length - 1]].forEach(([dirn, ok]) => {
        if (!ok) return;
        // Walk ~40 m out along the leg for a stable bearing and a short line to draw.
        const pts = [C]; let j = i, d = 0;
        while (j + dirn >= 0 && j + dirn < w.geometry.length && d < 45) {
          const a = [w.geometry[j].lat, w.geometry[j].lon]; j += dirn; const b = [w.geometry[j].lat, w.geometry[j].lon];
          d += dist(a, b); pts.push(b);
        }
        const far = pts[pts.length - 1], legDir = compass(bearing(C, far));
        // Traffic approaching on this leg moves toward the node: along the way if the leg is behind it (dirn -1).
        const appForward = dirn === -1;
        let lanesIn;
        if (oneway === 1) lanesIn = appForward ? (total || 1) : 0;
        else if (oneway === -1) lanesIn = appForward ? 0 : (total || 1);
        else lanesIn = appForward ? (fw || (total ? Math.max(1, Math.floor(total / 2)) : 1)) : (bw || (total ? Math.max(1, Math.floor(total / 2)) : 1));
        const turns = parseTurns(t[appForward ? 'turn:lanes:forward' : 'turn:lanes:backward'] || (oneway ? t['turn:lanes'] : ''), lanesIn);
        legs.push({
          leg: legDir, bearing: Math.round(bearing(C, far)), name: t.name || t.ref || t.highway, ref: t.ref || '', rank: RANK[t.highway], highway: t.highway,
          lanesIn, maxspeed: t.maxspeed || '', pts,
          L: turns ? turns.L : 0, T: turns ? turns.T : lanesIn, R: turns ? turns.R : 0, turnTags: !!turns
        });
      });
    }));
    // One approach per compass leg (keep the more important road if two map to the same leg).
    const byLeg = {};
    legs.forEach(l => { if (!byLeg[l.leg] || l.rank > byLeg[l.leg].rank) byLeg[l.leg] = l; });
    const approaches = LEGS.filter(k => byLeg[k]).map(k => {
      const l = byLeg[k]; const dir = LEGS[(LEGS.indexOf(k) + 2) % 4] + 'B';
      return { dir, leg: k, name: l.name, highway: l.highway, rank: l.rank, lanes: l.lanesIn, L: l.L, T: l.T, R: l.R, turnTags: l.turnTags, maxspeed: l.maxspeed, bearing: l.bearing, pts: l.pts };
    });
    approaches.sort((a, b) => DIRS.indexOf(a.dir) - DIRS.indexOf(b.dir));
    assignPhases(approaches);
    const near = signals.filter(s => dist([s.lat, s.lon], C) < 60);
    return { center: C, nodeId: best.id, approaches, signals: near, signalized: near.length > 0, note: '' };
  }

  // Standard NEMA numbering: main street throughs 2/6, side street 4/8; each left runs opposite its through.
  function assignPhases(apps) {
    const score = ax => apps.filter(a => ax.includes(a.dir)).reduce((s, a) => s + a.rank * 10 + a.lanes, 0);
    const nsMain = score(['NB', 'SB']) >= score(['EB', 'WB']);
    const map = nsMain
      ? { NB: [2, 5], SB: [6, 1], EB: [4, 7], WB: [8, 3] }
      : { EB: [2, 5], WB: [6, 1], SB: [4, 7], NB: [8, 3] };
    apps.forEach(a => { a.phaseT = map[a.dir][0]; a.phaseL = map[a.dir][1]; a.main = nsMain ? /N|S/.test(a.dir[0]) : /E|W/.test(a.dir[0]); });
    return apps;
  }

  // Share of vehicles arriving while their through phase is green (for the HCM progression factor).
  function arrivalsOnGreen(veh, sig, approaches, t0, t1) {
    const r = signal(sig.filter(e => e.t >= t0 - 300000 && e.t < t1)); if (!r) return {};
    const at = (p, t) => {
      const iv = r.iv[p]; if (!iv || !iv.length) return null;
      let lo = 0, hi = iv.length - 1, k = -1;
      while (lo <= hi) { const m = (lo + hi) >> 1; if (iv[m].t <= t) { k = m; lo = m + 1; } else hi = m - 1; }
      return k < 0 ? null : iv[k].s;
    };
    const out = {};
    (approaches || []).forEach(a => {
      const p = +a.phaseT; if (!p || !r.iv[p]) return;
      let n = 0, g = 0;
      veh.forEach(v => { if (v.a !== a.dir || v.t < t0 || v.t >= t1 || !'TR'.includes(v.m)) return; const s = at(p, v.t); if (s == null) return; n++; if (s === 'G') g++; });
      if (n >= 20) out[a.dir] = +(g / n).toFixed(2);
    });
    return out;
  }

  const api = { LEGS, DIRS, turnOf, legOf, parseTs, parseCSV, bins, peakHour, peaks, totals, signal, vc, demo, stat, BIN, osmApproaches, assignPhases, parseTurns, arrivalsOnGreen };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.TA = api;
})(this);
