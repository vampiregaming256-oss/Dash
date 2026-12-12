'use strict';
/* NIFTY 50 Options Desk: polls /api/snapshot every second and renders the active tab. */
const $ = id => document.getElementById(id);
const C = {ce:'#338ced', pe:'#e76624', up:'#18b26b', dn:'#eb5b5c', warn:'#f0a020', acc:'#9887ef', m:'#8b97a8', grid:'#1c2636', aqua:'#00a888'};
const S = {tab:'ov', exp:'', width:12, tf:'5', src:'fut', D:null, charts:{}, prev:{}, seenSig:null, seenTr:{}, busy:false, candleT:0};

/* ---------------- formatting ---------------- */
const f = (v, d=2) => v == null || isNaN(v) ? '–' : (+v).toLocaleString('en-IN', {minimumFractionDigits:d, maximumFractionDigits:d});
const sg = (v, d=2) => v == null || isNaN(v) ? '–' : (v > 0 ? '+' : '') + f(v, d);
const L = v => { if (v == null || isNaN(v)) return '–'; const a = Math.abs(v), s = v < 0 ? '-' : '';
  return a >= 1e7 ? s + (a/1e7).toFixed(2) + 'Cr' : a >= 1e5 ? s + (a/1e5).toFixed(2) + 'L' : a >= 1e3 ? s + (a/1e3).toFixed(1) + 'K' : s + Math.round(a); };
const sL = v => (v > 0 ? '+' : '') + L(v);
const cls = v => v > 0 ? 'up' : v < 0 ? 'dn' : '';
const hm = t => new Date((t + 19800) * 1000).toISOString().slice(11, 16);
const hms = t => new Date((t + 19800) * 1000).toISOString().slice(11, 19);
const rs = n => '₹' + f(n, 0);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

/* ---------------- Chart.js defaults ---------------- */
Chart.defaults.color = C.m; Chart.defaults.font.family = 'Inter,system-ui,sans-serif'; Chart.defaults.font.size = 11;
Chart.defaults.borderColor = C.grid; Chart.defaults.animation.duration = 550; Chart.defaults.animation.easing = 'easeOutCubic';
Chart.defaults.plugins.legend.display = false; Chart.defaults.maintainAspectRatio = false;
Chart.defaults.elements.line.borderWidth = 2; Chart.defaults.elements.point.radius = 0; Chart.defaults.elements.point.hoverRadius = 5;
Chart.defaults.elements.bar.borderRadius = 3;
Chart.defaults.plugins.tooltip.mode = 'index'; Chart.defaults.plugins.tooltip.intersect = false;
Chart.defaults.plugins.tooltip.backgroundColor = '#0f1622f0'; Chart.defaults.plugins.tooltip.borderColor = '#2a3850'; Chart.defaults.plugins.tooltip.borderWidth = 1;
Chart.defaults.plugins.tooltip.padding = 9;
const hline = {id:'hline', afterDraw(c, a, o) { (o.lines || []).forEach(l => { const y = c.scales.y.getPixelForValue(l.v); if (y < c.chartArea.top || y > c.chartArea.bottom) return;
  const x = c.ctx; x.save(); x.strokeStyle = l.c; x.setLineDash([5, 4]); x.lineWidth = 1; x.beginPath(); x.moveTo(c.chartArea.left, y); x.lineTo(c.chartArea.right, y); x.stroke();
  if (l.t) { x.fillStyle = l.c; x.font = '10px Inter,system-ui'; x.fillText(l.t, c.chartArea.left + 4, y - 4); } x.restore(); }); }};
const vline = {id:'vline', afterDatasetsDraw(c, a, o) { if (o.i == null || o.i < 0) return; const m = c.getDatasetMeta(0); const p = m.data[o.i]; if (!p) return;
  const x = c.ctx; x.save(); x.strokeStyle = o.c || C.warn; x.setLineDash([4, 4]); x.beginPath(); x.moveTo(p.x, c.chartArea.top); x.lineTo(p.x, c.chartArea.bottom); x.stroke();
  x.fillStyle = o.c || C.warn; x.font = '10px Inter'; x.fillText(o.t || '', p.x + 4, c.chartArea.top + 10); x.restore(); }};
Chart.register(hline, vline);

function chart(id, type, sets, opt = {}) {
  if (S.charts[id]) return S.charts[id];
  const el = $(id); if (!el) return null;
  const ds = sets.map(s => Object.assign({label: s.l, data: [], borderColor: s.c, backgroundColor: s.bg || s.c, fill: s.fill || false, tension: .25,
    borderDash: s.dash, type: s.type, yAxisID: 'y', order: s.order}, s.x || {}));
  S.charts[id] = new Chart(el, {type, data: {labels: [], datasets: ds}, options: Object.assign({
    interaction: {mode: 'index', intersect: false},
    scales: {x: {grid: {display: false}, ticks: {maxTicksLimit: 8, maxRotation: 0}, stacked: !!opt.stacked},
             y: {grid: {color: C.grid}, ticks: {maxTicksLimit: 6, callback: opt.yfmt || (v => L(v))}, stacked: !!opt.stacked, beginAtZero: !!opt.zero}},
    plugins: {legend: {display: sets.length > 1 && opt.legend !== false, position: 'top', align: 'end', labels: {boxWidth: 10, boxHeight: 10, usePointStyle: true}},
              tooltip: {callbacks: {label: c => ' ' + c.dataset.label + ': ' + (opt.tfmt || opt.yfmt || L)(c.parsed.y)}}}
  }, opt.o || {})});
  return S.charts[id];
}
function upd(id, labels, arrays, extra) {
  const c = S.charts[id]; if (!c) return;
  c.data.labels = labels; arrays.forEach((a, i) => { if (c.data.datasets[i]) c.data.datasets[i].data = a; });
  if (extra) extra(c);
  c.update();
}

/* ---------------- tabs and controls ---------------- */
$('nav').onclick = e => { const a = e.target.closest('a'); if (!a) return; S.tab = a.dataset.t;
  document.querySelectorAll('nav a').forEach(x => x.classList.toggle('on', x === a));
  document.querySelectorAll('.tab').forEach(x => x.classList.toggle('on', x.id === S.tab));
  location.hash = S.tab; render(); if (S.tab === 'ov') setTimeout(() => pc.resize(), 30); };
function seg(id, fn) { $(id).onclick = e => { const b = e.target.closest('button'); if (!b) return; $(id).querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); fn(b.dataset.v); }; }
seg('tfs', v => { S.tf = v; loadCandles(true); });
seg('src', v => { S.src = v; loadCandles(true); });
seg('wd', v => { S.width = +v; pull(); });
$('exp').onchange = e => { S.exp = e.target.value; pull(); };

function toast(html, color) { const d = document.createElement('div'); d.innerHTML = html; if (color) d.style.borderLeftColor = color; $('toast').prepend(d); setTimeout(() => d.remove(), 7000); }
function modal(html) { $('mbox').innerHTML = html; $('modal').classList.add('on'); }
$('modal').onclick = e => { if (e.target.id === 'modal') $('modal').classList.remove('on'); };
async function post(url, body) { const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}); return r.json(); }

/* ---------------- price chart (lightweight-charts) ---------------- */
const pc = LightweightCharts.createChart($('pc'), {autoSize: true, layout: {background: {color: 'transparent'}, textColor: C.m, fontFamily: 'Inter,system-ui'},
  grid: {vertLines: {color: '#141c29'}, horzLines: {color: '#141c29'}}, rightPriceScale: {borderColor: '#1f2a3a'},
  timeScale: {borderColor: '#1f2a3a', timeVisible: true, secondsVisible: false, rightOffset: 4}, crosshair: {mode: 0}});
const cs = pc.addCandlestickSeries({upColor: C.up, downColor: C.dn, borderVisible: false, wickUpColor: C.up, wickDownColor: C.dn});
const vs = pc.addHistogramSeries({priceScaleId: 'v', priceFormat: {type: 'volume'}, lastValueVisible: false, priceLineVisible: false});
pc.priceScale('v').applyOptions({scaleMargins: {top: .82, bottom: 0}});
const lv = pc.addLineSeries({color: C.warn, lineWidth: 2, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false});
const l9 = pc.addLineSeries({color: C.ce, lineWidth: 1.5, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false});
const l21 = pc.addLineSeries({color: C.acc, lineWidth: 1.5, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false});
let wallLines = [];
function ema(a, n) { const k = 2 / (n + 1); let p = null; return a.map(v => p = p == null ? v : p + k * (v - p)); }
async function loadCandles(fit) {
  if (!S.D || !S.D.auth) return;
  S.candleT = Date.now();
  const r = await (await fetch(`/api/candles?src=${S.src}&tf=${S.tf}`)).json(); if (!r.length) return;
  const sh = 19800, d = r.map(c => ({time: c.time + sh, open: c.o, high: c.h, low: c.l, close: c.c}));
  cs.setData(d);
  vs.setData(S.src === 'fut' ? r.map(c => ({time: c.time + sh, value: c.v, color: c.c >= c.o ? '#18b26b44' : '#eb5b5c44'})) : []);
  const cl = r.map(c => c.c), e9 = ema(cl, 9), e21 = ema(cl, 21);
  l9.setData(d.map((x, i) => ({time: x.time, value: e9[i]}))); l21.setData(d.map((x, i) => ({time: x.time, value: e21[i]})));
  // session VWAP from candles (futures volume); spot has no volume so typical-price average is used
  const vw = []; let day = '', pv = 0, vv = 0;
  if (S.tf !== 'D') r.forEach(c => { const dd = new Date((c.time + sh) * 1000).toISOString().slice(0, 10); if (dd !== day) { day = dd; pv = 0; vv = 0; }
    const w = c.v || 1; pv += (c.h + c.l + c.c) / 3 * w; vv += w; vw.push({time: c.time + sh, value: pv / vv}); });
  lv.setData(vw);
  const tfs = S.tf === 'D' ? 86400 : +S.tf * 60, base = r[0].time;
  const mk = (S.D.signals || []).slice().reverse().map(s => { const t = S.tf === 'D' ? Math.floor((s.t + sh) / 86400) * 86400 + 9 * 3600 + 15 * 60 - sh : base + Math.floor((s.t - base) / tfs) * tfs;
    return {time: t + sh, position: s.side === 'CE' ? 'belowBar' : 'aboveBar', color: s.side === 'CE' ? C.ce : C.pe, shape: s.side === 'CE' ? 'arrowUp' : 'arrowDown', text: s.side + ' ' + s.K}; })
    .filter(m => m.time >= d[0].time).sort((a, b) => a.time - b.time);
  cs.setMarkers(mk);
  wallLines.forEach(l => cs.removePriceLine(l)); wallLines = [];
  const a = S.D.chain.agg || {};
  if (S.src === 'spot') [[a.res, 'Call OI wall', C.ce], [a.sup, 'Put OI wall', C.pe], [a.max_pain, 'Max pain', C.m]].forEach(([p, t, c]) => { if (p) wallLines.push(cs.createPriceLine({price: p, color: c, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: t})); });
  if (fit) pc.timeScale().fitContent();
}
/* ---------------- header ---------------- */
function tween(el, to, d = 2) { const from = +el.dataset.v || to; el.dataset.v = to; if (from === to) { el.textContent = f(to, d); return; }
  const t0 = performance.now(); const step = n => { const k = Math.min(1, (n - t0) / 450), e = 1 - Math.pow(1 - k, 3); el.textContent = f(from + (to - from) * e, d); if (k < 1) requestAnimationFrame(step); };
  requestAnimationFrame(step); el.classList.remove('fu', 'fd'); void el.offsetWidth; el.classList.add(to > from ? 'fu' : 'fd'); }
function header() {
  const D = S.D, fu = D.fut || {}, a = D.chain.agg || {}, b = D.breadth;
  const items = [['nifty', 'NIFTY 50', D.spot.ltp, `<span class="${cls(D.spot.chg)}">${sg(D.spot.chg)} (${sg(D.spot.pct)}%)</span>`],
    ['fut', 'Futures', fu.ltp, `<span class="${cls(fu.chg)}">${sg(fu.chg)}</span>`],
    ['basis', 'Basis', fu.basis, ''], ['vix', 'India VIX', D.vix.ltp, `<span class="${cls(D.vix.pct)}">${sg(D.vix.pct)}%</span>`],
    ['pcr', 'PCR', a.pcr, ''], ['mp', 'Max pain', a.max_pain, ''], ['ad', 'A/D', b.ratio, `<span class="m">${b.adv}/${b.dec}</span>`],
    ['iv', 'ATM IV', a.atm_iv, '']];
  if (!$('chips').dataset.ok) { $('chips').innerHTML = items.map(([k, n]) => `<div class="chip"><small>${n}</small><b class="num" id="h_${k}">–</b><span id="hs_${k}"></span></div>`).join(''); $('chips').dataset.ok = 1; }
  items.forEach(([k, n, v, s]) => { const el = $('h_' + k); if (v != null && !isNaN(v)) tween(el, +v, k === 'mp' ? 0 : 2); $('hs_' + k).innerHTML = s; });
  $('clock').textContent = D.clock + ' IST';
  const st = D.status || {}; $('dot').className = 'dot ' + (st.feed === 'live' ? 'live' : st.feed === 'error' || st.feed === 'down' ? 'err' : 'warn');
  $('dot').title = st.msg || '';
  $('mode').textContent = D.mode === 'KITE' ? 'KITE LIVE' : 'SIMULATOR'; $('mode').className = 'badge' + (D.mode === 'KITE' ? ' live' : '');
  const ns = (D.signals || []).length; $('nsig').hidden = !ns; $('nsig').textContent = ns;
  const no = (D.trades || []).filter(t => t.status === 'OPEN').length; $('ntr').hidden = !no; $('ntr').textContent = no;
  let bn = '';
  if (D.mode !== 'KITE') bn = `<b>Simulator mode.</b> Prices, OI and flow are simulated for practice and testing, not real market data. <span class="sp"></span> <button class="pri" onclick="location.href='/login'">Login with Kite</button>`;
  if (st.feed && st.feed !== 'live' && D.mode === 'KITE') bn = `<b>Feed: ${esc(st.feed)}</b> · ${esc(st.msg || '')}`;
  if (D.status && D.status.backfill && D.status.backfill !== 'done' && D.mode === 'KITE') bn += ` <span class="m">· loading history: ${esc(D.status.backfill)}</span>`;
  $('banner').innerHTML = `<div class="row">${bn}</div>`; $('banner').classList.toggle('on', !!bn);
}

/* ---------------- overview ---------------- */
(function ticks() { let h = ''; for (let i = 0; i <= 10; i++) { const a = Math.PI * (1 - i / 10), x1 = 150 + 96 * Math.cos(a), y1 = 150 - 96 * Math.sin(a), x2 = 150 + 88 * Math.cos(a), y2 = 150 - 88 * Math.sin(a);
  h += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#3a4a62" stroke-width="2"/>`; } $('ticks').innerHTML = h; })();
function verdictBox(el, sig) { const v = sig.verdict || 'WAIT'; el.textContent = v === 'WAIT' ? 'WAIT · no trade' : v + ' · ' + (sig[v === 'BUY CALL' ? 'CE' : 'PE'].K || '');
  el.className = 'verdict ' + (v === 'BUY CALL' ? 'CE' : v === 'BUY PUT' ? 'PE' : ''); }
function ring(id, p) { const r = $(id); r.style.setProperty('--p', p); r.querySelector('i').textContent = p + '%'; }
function overview() {
  const D = S.D, sig = D.signal || {}, a = D.chain.agg || {}, fu = D.fut || {}, b = D.breadth, ser = D.series;
  if (sig.comps) {
    $('needle').style.transform = `rotate(${Math.max(-90, Math.min(90, sig.score * 0.9))}deg)`;
    tween($('gscore'), sig.score, 0); $('gscore').className = 'num ' + (sig.score > 0 ? 'ce' : sig.score < 0 ? 'pe' : '');
    verdictBox($('verdict'), sig); ring('rce', sig.CE.readiness); ring('rpe', sig.PE.readiness);
    $('ovbias').innerHTML = `<b class="${sig.score > 0 ? 'ce' : sig.score < 0 ? 'pe' : ''}">${sig.bias}</b> · ATR ${f(sig.atr, 1)}`;
  }
  const k = [['Futures build-up', bu(fu.bu), `OI ${sL(fu.coi)}`], ['Futures CVD', sL((fu.cvd || 0) / D.lot) + ' lots', 'aggressive buy − sell'],
    ['OI walls', `${a.sup || '–'} / ${a.res || '–'}`, 'put support / call resistance'], ['ATM straddle', f(a.straddle), `expected move ±${f(a.straddle * .85, 0)}`],
    ['Weighted breadth', sg(b.wb, 0) + '%', `${b.adv} up · ${b.dec} down`], ['Today P&L (paper)', `<span class="${cls(D.stats.net)}">${rs(D.stats.net)}</span>`, `${D.stats.count} trades · ${D.stats.win_rate}% win`]];
  $('ovk').innerHTML = k.map(([t, v, s]) => `<div class="card kpi"><small>${t}</small><b>${v}</b><em>${s}</em></div>`).join('');
  const lab = ser.map(r => hm(r.t));
  chart('c_ovcvd', 'line', [{l: 'CVD', c: C.ce, fill: true, bg: '#338ced22'}]); upd('c_ovcvd', lab, [ser.map(r => r.cvd / D.lot)]);
  chart('c_ovpcr', 'line', [{l: 'PCR', c: C.acc, fill: true, bg: '#9887ef1c'}], {yfmt: v => f(v, 2)}); upd('c_ovpcr', lab, [ser.map(r => r.pcr)]);
  chart('c_ovad', 'line', [{l: 'Advancing', c: C.up}, {l: 'Declining', c: C.dn}], {yfmt: v => v, legend: false});
  upd('c_ovad', D.ad.map(r => hm(r[0])), [D.ad.map(r => r[1]), D.ad.map(r => r[2])]);
  chart('c_oviv', 'line', [{l: 'ATM IV', c: C.warn}, {l: 'VIX', c: C.m, dash: [4, 3]}], {yfmt: v => f(v, 1), legend: false});
  upd('c_oviv', lab, [ser.map(r => r.atm_iv || null), ser.map(r => r.vix || null)]);
  const last = ser.at(-1) || {};
  $('ovcvd').textContent = sL((last.cvd || 0) / D.lot) + ' lots'; $('ovpcr').textContent = f(a.pcr, 2); $('ovad').textContent = `${b.adv} / ${b.dec} = ${f(b.ratio, 2)}`; $('oviv').textContent = f(a.atm_iv, 1) + ' vs ' + f(D.vix.ltp, 1);
  if (Date.now() - S.candleT > 5000) loadCandles(false);
}
const BU = {LB: 'Long build-up', SB: 'Short build-up', SC: 'Short covering', LU: 'Long unwinding'};
const bu = x => x ? `<span class="tag ${x}">${x}</span> <span style="font-size:13px">${BU[x]}</span>` : '–';

/* ---------------- option chain ---------------- */
function flash(key, v) { const p = S.prev[key]; S.prev[key] = v; return p == null || p === v ? '' : v > p ? 'fu' : 'fd'; }
function chainTab() {
  const D = S.D, ch = D.chain, R = ch.rows || [], a = ch.agg || {};
  if ($('exp').dataset.s !== D.expiries.join()) { $('exp').dataset.s = D.expiries.join(); $('exp').innerHTML = D.expiries.map(e => `<option value="${e}">${new Date(e + 'T00:00:00').toLocaleDateString('en-IN', {day: '2-digit', month: 'short', year: '2-digit'})}</option>`).join(''); }
  $('exp').value = D.expiry; $('ocinfo').textContent = `Spot ${f(ch.spot)} · ATM ${ch.atm} · ${f(ch.dte, 1)} days to expiry · lot ${D.lot}`;
  const k = [['PCR (OI)', f(a.pcr, 2)], ['PCR (change in OI)', f(a.pcr_coi, 2)], ['Max pain', a.max_pain], ['Put OI support', a.sup], ['Call OI resistance', a.res], ['ATM straddle', f(a.straddle)]];
  $('ock').innerHTML = k.map(([t, v]) => `<div class="card kpi"><small>${t}</small><b>${v ?? '–'}</b></div>`).join('');
  if (!R.length) { $('chain').innerHTML = '<tr><td class="empty">Loading chain…</td></tr>'; return; }
  const mo = Math.max(...R.flatMap(r => [r.CE?.oi || 0, r.PE?.oi || 0])) || 1;
  const H = `<thead><tr><th>Build-up</th><th>OI</th><th>Chg OI</th><th>Volume</th><th>IV</th><th>Delta</th><th>Bid qty</th><th>Ask qty</th><th>LTP</th>
    <th style="text-align:center">Strike</th><th>LTP</th><th>Ask qty</th><th>Bid qty</th><th>Delta</th><th>IV</th><th>Volume</th><th>Chg OI</th><th>OI</th><th>Build-up</th></tr></thead>`;
  const cell = (o, s, K) => { if (!o) return '<td colspan=9></td>'; const x = s === 'CE' ? 'c' : 'p', fl = flash(o.tok, o.ltp);
    const parts = [`<td class="${x}">${o.bu ? `<span class="tag ${o.bu}">${o.bu}</span>` : ''}</td>`,
      `<td class="${x} bar"><i style="width:${o.oi / mo * 100}%"></i><span>${L(o.oi)}</span></td>`, `<td class="${x} ${cls(o.coi)}">${sL(o.coi)}</td>`,
      `<td class="${x}">${L(o.vol)}</td>`, `<td class="${x}">${f(o.iv, 1)}</td>`, `<td class="${x}">${f(o.delta, 2)}</td>`,
      `<td class="${x} up">${L(o.tbq)}</td>`, `<td class="${x} dn">${L(o.tsq)}</td>`,
      `<td class="${x} ${fl}"><b class="buy" data-tok="${o.tok}" data-s="${esc(o.tsym)}" data-p="${o.ltp}">${f(o.ltp)}</b> <small class="${cls(o.chg)}">${sg(o.chg)}</small></td>`];
    return (s === 'CE' ? parts : parts.reverse()).join(''); };
  let spotDone = false;
  const body = R.map((r, i) => { const nx = R[i + 1]; const isSpot = !spotDone && nx && r.K <= ch.spot && nx.K > ch.spot; if (isSpot) spotDone = true;
    return `<tr class="${r.K === ch.atm ? 'atm' : ''} ${isSpot ? 'spot' : ''} ${r.K < ch.spot ? 'itm-ce' : 'itm-pe'}">${cell(r.CE, 'CE', r.K)}<td class="k">${r.K}</td>${cell(r.PE, 'PE', r.K)}</tr>`; }).join('');
  const sc = $('chain').parentElement.scrollTop; $('chain').innerHTML = H + '<tbody>' + body + '</tbody>'; $('chain').parentElement.scrollTop = sc;
  if (!S.chainCentered) { S.chainCentered = 1; const row = $('chain').querySelector('tr.atm'); if (row) row.scrollIntoView({block: 'center'}); window.scrollTo(0, 0); }
  const lab = R.map(r => r.K), ai = R.findIndex(r => r.K === ch.atm);
  chart('c_oi', 'bar', [{l: 'Call OI', c: C.ce}, {l: 'Put OI', c: C.pe}], {legend: false}); upd('c_oi', lab, [R.map(r => r.CE?.oi || 0), R.map(r => r.PE?.oi || 0)], c => c.options.plugins.vline = {i: ai, t: 'ATM'});
  chart('c_coi', 'bar', [{l: 'Call COI', c: C.ce}, {l: 'Put COI', c: C.pe}], {legend: false}); upd('c_coi', lab, [R.map(r => r.CE?.coi || 0), R.map(r => r.PE?.coi || 0)], c => c.options.plugins.vline = {i: ai, t: 'ATM'});
  chart('c_vol', 'bar', [{l: 'Call volume', c: C.ce}, {l: 'Put volume', c: C.pe}], {legend: false}); upd('c_vol', lab, [R.map(r => r.CE?.vol || 0), R.map(r => r.PE?.vol || 0)], c => c.options.plugins.vline = {i: ai, t: 'ATM'});
  const ser = D.series; chart('c_oit', 'line', [{l: 'Call OI', c: C.ce}, {l: 'Put OI', c: C.pe}], {legend: false}); upd('c_oit', ser.map(r => hm(r.t)), [ser.map(r => r.ce_oi), ser.map(r => r.pe_oi)]);
}
$('chain').onclick = e => { const b = e.target.closest('.buy'); if (!b) return; const D = S.D;
  modal(`<h3 style="margin-top:0">Paper BUY ${esc(b.dataset.s)}</h3><p>Entry near the ask ≈ <b>₹${f(+b.dataset.p)}</b>, ${D.settings.lots} lot(s) × ${D.lot}.<br><span class="m">Stop 20 % below entry, target 1 at ${D.settings.t1_r}R, target 2 at ${D.settings.t2_r}R. Tracked in Live Trades. No real order is sent.</span></p>
  <div class="row"><span class="sp"></span><button onclick="$('modal').classList.remove('on')">Cancel</button><button class="ok" id="cfm">Open paper trade</button></div>`);
  $('cfm').onclick = async () => { const r = await post('/api/trade/open', {tok: +b.dataset.tok}); $('modal').classList.remove('on'); toast(r.ok ? `Paper trade opened: <b>${esc(r.trade.tsym)}</b> @ ${f(r.trade.entry)}` : esc(r.msg), r.ok ? C.up : C.dn); pull(); }; };

/* ---------------- greeks & IV ---------------- */
function greeksTab() {
  const D = S.D, ch = D.chain, R = ch.rows || [], a = ch.agg || {}, ser = D.series;
  const lastI = ser.at(-1) || {}, first = ser.find(r => r.atm_iv) || {};
  const k = [['ATM IV', f(a.atm_iv, 2) + '%'], ['Call ATM IV', f(a.ce_iv, 2)], ['Put ATM IV', f(a.pe_iv, 2)], ['India VIX', f(D.vix.ltp, 2)], ['Skew (put − call, ±2 strikes)', sg(a.skew)], ['IV change since first sample', sg((lastI.atm_iv || 0) - (first.atm_iv || 0))]];
  $('gkk').innerHTML = k.map(([t, v]) => `<div class="card kpi"><small>${t}</small><b>${v}</b></div>`).join('');
  if (!R.length) return;
  const ai = R.findIndex(r => r.K === ch.atm), g = R.slice(Math.max(0, ai - 5), ai + 6);
  const gc = o => { if (!o || !o.delta) return '<td colspan=7 class="m">–</td>'; const burn = Math.abs(o.theta) / o.ltp * 100, d = Math.abs(o.delta);
    return `<td>${f(o.ltp)}</td><td class="${d >= .4 && d <= .65 ? 'up' : ''}">${f(o.delta, 3)}</td><td>${f(o.gamma, 5)}</td><td class="${burn > 20 ? 'dn' : burn <= 12 ? 'up' : ''}">${f(o.theta, 2)} <small>(${f(burn, 0)}%)</small></td><td>${f(o.vega, 2)}</td><td>${f(o.iv, 2)}</td><td class="${o.spr > 3 ? 'dn' : o.spr <= 2 ? 'up' : ''}">${o.spr == null ? '–' : f(o.spr, 2) + '%'}</td>`; };
  const h = ['LTP', 'Delta', 'Gamma', 'Theta/day', 'Vega', 'IV', 'Spread'].map(x => `<th>${x}</th>`).join('');
  $('gtab').innerHTML = `<thead><tr><th colspan=7 style="text-align:center" class="ce">CALLS</th><th></th><th colspan=7 style="text-align:center" class="pe">PUTS</th></tr><tr>${h}<th style="text-align:center">Strike</th>${h}</tr></thead><tbody>` +
    g.map(r => `<tr class="${r.K === ch.atm ? 'atm' : ''}">${gc(r.CE)}<td class="k">${r.K}</td>${gc(r.PE)}</tr>`).join('') + '</tbody>';
  const lab = R.map(r => r.K);
  chart('c_smile', 'line', [{l: 'Call IV', c: C.ce, x: {pointRadius: 2}}, {l: 'Put IV', c: C.pe, x: {pointRadius: 2}}], {yfmt: v => f(v, 1), legend: false});
  upd('c_smile', lab, [R.map(r => r.CE?.iv || null), R.map(r => r.PE?.iv || null)], c => c.options.plugins.vline = {i: ai, t: 'ATM'});
  const tl = ser.map(r => hm(r.t));
  chart('c_ivt', 'line', [{l: 'ATM IV', c: C.warn}, {l: 'Call IV', c: C.ce}, {l: 'Put IV', c: C.pe}, {l: 'VIX', c: C.m, dash: [4, 3]}], {yfmt: v => f(v, 1)});
  upd('c_ivt', tl, [ser.map(r => r.atm_iv || null), ser.map(r => r.ce_iv || null), ser.map(r => r.pe_iv || null), ser.map(r => r.vix || null)]);
  const sp = ch.spot, gex = R.map(r => ((r.CE?.gamma || 0) * (r.CE?.oi || 0) - (r.PE?.gamma || 0) * (r.PE?.oi || 0)) * sp * sp * 0.01 / 1e7);
  chart('c_gex', 'bar', [{l: 'Net GEX', c: C.ce}], {yfmt: v => f(v, 1)});
  upd('c_gex', lab, [gex], c => { c.data.datasets[0].backgroundColor = gex.map(v => v >= 0 ? C.ce : C.pe); c.options.plugins.vline = {i: ai, t: 'ATM'}; });
  chart('c_str', 'line', [{l: 'Straddle', c: C.acc, fill: true, bg: '#9887ef22'}], {yfmt: v => f(v, 0)}); upd('c_str', tl, [ser.map(r => r.straddle || null)]);
}

/* ---------------- order flow ---------------- */
function split(id, b, s, nid, unit) { const t = b + s || 1, pb = Math.round(b / t * 100);
  $(id).innerHTML = `<i style="flex-grow:${b || .001};background:${C.up};color:#04140b">${pb}% buy</i><i style="flex-grow:${s || .001};background:${C.dn};color:#2a0708">${100 - pb}% sell</i>`;
  $(nid).textContent = `Aggressive buy ${L(b / unit)} · sell ${L(s / unit)} ${unit > 1 ? 'lots' : 'contracts'} · net ${sL((b - s) / unit)}`; }
function flowTab() {
  const D = S.D, fu = D.fut || {}, a = D.chain.agg || {}, ser = D.series, lot = D.lot;
  split('sp_f', fu.bv || 0, fu.sv || 0, 'sp_fn', lot); split('sp_c', a.ce_bv || 0, a.ce_sv || 0, 'sp_cn', 1); split('sp_p', a.pe_bv || 0, a.pe_sv || 0, 'sp_pn', 1);
  const tl = ser.map(r => hm(r.t));
  chart('c_cvd', 'line', [{l: 'CVD', c: C.ce, fill: true, bg: '#338ced22'}]); upd('c_cvd', tl, [ser.map(r => r.cvd / lot)]);
  const dl = ser.map((r, i) => i ? (r.cvd - ser[i - 1].cvd) / lot : 0);
  chart('c_dlt', 'bar', [{l: 'Delta', c: C.up}]); upd('c_dlt', tl, [dl], c => c.data.datasets[0].backgroundColor = dl.map(v => v >= 0 ? C.up : C.dn));
  chart('c_onet', 'line', [{l: 'Calls net', c: C.ce}, {l: 'Puts net', c: C.pe}], {legend: false});
  upd('c_onet', tl, [ser.map(r => r.ce_bv - r.ce_sv), ser.map(r => r.pe_bv - r.pe_sv)]);
  chart('c_bar', 'line', [{l: 'Calls', c: C.ce}, {l: 'Puts', c: C.pe}, {l: 'Futures', c: C.warn}], {yfmt: v => f(v, 2), legend: false, o: {plugins: {hline: {lines: [{v: 1, c: '#55606f', t: '1.0 balanced'}]}}}});
  upd('c_bar', tl, [ser.map(r => r.ce_tsq ? r.ce_tbq / r.ce_tsq : null), ser.map(r => r.pe_tsq ? r.pe_tbq / r.pe_tsq : null), ser.map(r => r.fut_tsq ? r.fut_tbq / r.fut_tsq : null)]);
  depth('depth', fu);
  const tp = D.tape || []; const sig = tp.map(x => x.t + x.sym).join();
  if ($('tape').dataset.s !== sig) { $('tape').dataset.s = sig;
    $('tape').innerHTML = tp.length ? tp.map(x => `<div><span class="m">${hms(x.t)}</span><b class="${x.opt === 'CE' ? 'ce' : x.opt === 'PE' ? 'pe' : ''}">${esc(x.sym)}</b><b class="${x.side === 'BUY' ? 'up' : 'dn'}">${x.side}</b><span>${x.lots} lots</span><span>@ ${f(x.px)}</span></div>`).join('') : '<p class="empty">No large trades yet</p>'; }
}
function depth(id, fu) {
  const d = fu.depth || {buy: [], sell: []}; if (!d.buy.length) { $(id).innerHTML = '<p class="empty">No depth yet</p>'; return; }
  const mx = Math.max(...d.buy.map(x => x[1]), ...d.sell.map(x => x[1])) || 1, avg = (d.buy.concat(d.sell).reduce((s, x) => s + x[1], 0) / (d.buy.length + d.sell.length)) || 1;
  const row = (p, q, o, c) => `<div class="lad"><span>${f(p)}</span><div class="bw"><i style="width:${q / mx * 100}%;background:${c};opacity:${q > avg * 1.8 ? 1 : .55}"></i></div><span>${f(q, 0)} <small class="m">(${o})</small></span></div>`;
  let h = ''; for (let i = d.sell.length - 1; i >= 0; i--) h += row(d.sell[i][0], d.sell[i][1], d.sell[i][2], C.dn);
  h += `<div class="lad mid"><span>${f(fu.ltp)}</span><span>LTP · spread ${f(d.sell[0][0] - d.buy[0][0])}</span><span></span></div>`;
  d.buy.forEach(x => h += row(x[0], x[1], x[2], C.up)); $(id).innerHTML = h;
  const tb = fu.tbq, ts = fu.tsq; $('dimb').innerHTML = `Total bid ${L(tb / fu.lot)} vs ask ${L(ts / fu.lot)} lots · <b class="${tb > ts ? 'up' : 'dn'}">${f(tb / (ts || 1), 2)}×</b>`;
}

/* ---------------- futures ---------------- */
function futTab() {
  const D = S.D, fu = D.fut || {}, ser = D.series, lot = D.lot;
  const k = [['LTP', f(fu.ltp), `<span class="${cls(fu.chg)}">${sg(fu.chg)} (${sg(fu.chg_pct)}%)</span>`], ['VWAP', f(fu.vwap), `price ${fu.ltp > fu.vwap ? 'above' : 'below'} VWAP`],
    ['Open interest', L(fu.oi), `<span class="${cls(fu.coi)}">${sL(fu.coi)} today</span>`], ['Basis', f(fu.basis), `${f(fu.basis / (D.spot.ltp || 1) * 100, 3)}% premium`],
    ['Volume', L(fu.vol / lot) + ' lots', `H ${f(fu.h)} · L ${f(fu.l)}`], ['Build-up', bu(fu.bu), esc(fu.tsym || '')]];
  $('fuk').innerHTML = k.map(([t, v, s]) => `<div class="card kpi"><small>${t}</small><b>${v}</b><em>${s}</em></div>`).join('');
  const tl = ser.map(r => hm(r.t));
  chart('c_fp', 'line', [{l: 'Futures', c: C.ce, fill: true, bg: '#338ced18'}], {yfmt: v => f(v, 0)});
  upd('c_fp', tl, [ser.map(r => r.fut)], c => c.options.plugins.hline = {lines: fu.vwap ? [{v: fu.vwap, c: C.warn, t: 'VWAP ' + f(fu.vwap, 1)}] : []});
  chart('c_foi', 'line', [{l: 'OI', c: C.acc, fill: true, bg: '#9887ef1c'}]); upd('c_foi', tl, [ser.map(r => r.fut_oi)]);
  chart('c_bas', 'line', [{l: 'Basis', c: C.aqua}], {yfmt: v => f(v, 1)}); upd('c_bas', tl, [ser.map(r => r.fut && r.spot ? r.fut - r.spot : null)]);
  const fv = ser.map((r, i) => i ? Math.max(0, r.fut_vol - ser[i - 1].fut_vol) / lot : 0);
  chart('c_fv', 'bar', [{l: 'Volume', c: C.ce}]); upd('c_fv', tl, [fv], c => c.data.datasets[0].backgroundColor = ser.map((r, i) => i && r.fut < ser[i - 1].fut ? C.dn : C.up));
}

/* ---------------- breadth ---------------- */
function heatColor(p) { const k = Math.min(1, Math.abs(p) / 2.5); return p > 0 ? `rgba(24,178,107,${.18 + .7 * k})` : p < 0 ? `rgba(235,91,92,${.18 + .7 * k})` : '#2a3344'; }
function breadthTab() {
  const D = S.D, b = D.breadth, ad = D.ad;
  const k = [['Advancing', `<span class="up">${b.adv}</span>`], ['Declining', `<span class="dn">${b.dec}</span>`], ['Unchanged', b.unch], ['A/D ratio', f(b.ratio, 2)], ['Weighted breadth', sg(b.wb, 0) + '%'], ['Stocks tracked', b.heat.length]];
  $('brk').innerHTML = k.map(([t, v]) => `<div class="card kpi"><small>${t}</small><b>${v}</b></div>`).join('');
  const tl = ad.map(r => hm(r[0]));
  chart('c_adl', 'line', [{l: 'Advancing', c: C.up, fill: true, bg: '#18b26b1a'}, {l: 'Declining', c: C.dn, fill: true, bg: '#eb5b5c1a'}], {yfmt: v => v, legend: false});
  upd('c_adl', tl, [ad.map(r => r[1]), ad.map(r => r[2])]);
  chart('c_adr', 'line', [{l: 'A/D ratio', c: C.acc}], {yfmt: v => f(v, 2), o: {plugins: {hline: {lines: [{v: 1.5, c: C.up, t: '1.5 bullish'}, {v: 1, c: '#55606f'}, {v: 0.67, c: C.dn, t: '0.67 bearish'}]}}}});
  upd('c_adr', tl, [ad.map(r => r[2] ? r[1] / r[2] : r[1])]);
  const sig = b.heat.map(x => x.s + x.p).join();
  if ($('heat').dataset.s !== sig) { $('heat').dataset.s = sig;
    if (!$('heat').children.length) $('heat').innerHTML = b.heat.map(x => `<div id="hx_${x.s.replace(/[^A-Z0-9]/g, '')}" style="flex-basis:${x.w * 34}px"><b></b><span></span></div>`).join('');
    b.heat.forEach(x => { const el = $('hx_' + x.s.replace(/[^A-Z0-9]/g, '')); if (!el) return; el.style.background = heatColor(x.p); el.title = `${x.s} ${f(x.ltp)} (${sg(x.p)}%) weight ${x.w}%`;
      el.children[0].textContent = x.s; el.children[1].textContent = sg(x.p) + '%'; }); }
  const srt = b.heat.slice().sort((p, q) => q.p - p.p), li = (x) => `<div class="lad" style="grid-template-columns:110px 1fr 70px"><b>${esc(x.s)}</b><div class="bw"><i style="width:${Math.min(100, Math.abs(x.p) / 4 * 100)}%;background:${x.p >= 0 ? C.up : C.dn}"></i></div><span class="${cls(x.p)}">${sg(x.p)}%</span></div>`;
  $('gain').innerHTML = srt.slice(0, 8).map(li).join(''); $('lose').innerHTML = srt.slice(-8).reverse().map(li).join('');
}

/* ---------------- signals ---------------- */
function signalsTab() {
  const D = S.D, sig = D.signal || {}, ser = D.series, st = D.settings;
  if (!sig.comps) { $('comps').innerHTML = '<p class="empty">Waiting for the first evaluation…</p>'; return; }
  verdictBox($('verdict2'), sig);
  $('sgthr').textContent = `entry ±${st.entry_score} · strong ±${st.strong_score}`;
  chart('c_score', 'line', [{l: 'Score', c: '#e8edf4', x: {segment: {borderColor: c => c.p1.parsed.y >= 0 ? C.ce : C.pe}}}], {yfmt: v => v,
    o: {scales: {y: {min: -100, max: 100, grid: {color: C.grid}, ticks: {stepSize: 25}}, x: {grid: {display: false}, ticks: {maxTicksLimit: 10, maxRotation: 0}}},
        plugins: {hline: {lines: [{v: st.entry_score, c: C.ce, t: 'BUY CALL zone'}, {v: -st.entry_score, c: C.pe, t: 'BUY PUT zone'}, {v: 0, c: '#3a4a62'}]}}}});
  upd('c_score', ser.map(r => hm(r.t)), [ser.map(r => r.score ?? null)]);
  $('comps').innerHTML = sig.comps.map(c => { const w = Math.abs(c.score) * 50, col = c.score >= 0 ? C.ce : C.pe;
    return `<div class="comp"><div><b>${esc(c.name)}</b> <span class="m">(${c.w})</span><small>${esc(c.detail)}</small></div>
      <div class="dv"><i style="${c.score >= 0 ? 'left:50%' : 'right:50%'};width:${w}%;background:${col}"></i></div><b class="num ${c.score > 0 ? 'ce' : c.score < 0 ? 'pe' : ''}" style="text-align:right">${sg(c.score)}</b></div>`; }).join('');
  ['CE', 'PE'].forEach(s => { const r = sig[s], id = s === 'CE' ? 'gce' : 'gpe';
    $(id + '_s').innerHTML = `<b class="${s === 'CE' ? 'ce' : 'pe'}">${r.readiness}% ready</b>${r.strength ? ' · ' + r.strength : ''}`;
    const p = r.plan; $(id).innerHTML = r.gates.map(g => `<div class="gate"><span class="ic ${g[1] ? 'y' : 'n'}">${g[1] ? '✓' : '✕'}</span><div>${esc(g[0])}<br><small>${esc(g[2])}</small></div></div>`).join('') +
      (p ? `<div class="card" style="margin-top:8px;background:var(--bg2)"><b>${esc(r.opt.tsym)}</b> · Δ ${f(r.opt.delta, 2)} · IV ${f(r.opt.iv, 1)}<div class="row num" style="margin-top:6px;gap:16px">
        <span>Entry <b>${f(p.entry)}</b></span><span class="dn">SL <b>${f(p.sl)}</b></span><span class="up">T1 <b>${f(p.t1)}</b></span><span class="up">T2 <b>${f(p.t2)}</b></span><span class="m">risk ${f(p.risk)} /unit</span></div></div>` : ''); });
  $('sgnow').innerHTML = `<div class="row" style="justify-content:space-around"><div style="text-align:center"><b style="font-size:30px" class="${sig.score > 0 ? 'ce' : sig.score < 0 ? 'pe' : ''}">${sg(sig.score, 0)}</b><div class="m">score</div></div>
    <div style="text-align:center"><b style="font-size:30px">${sig.bias}</b><div class="m">bias</div></div><div style="text-align:center"><b style="font-size:30px">${f(sig.atr, 1)}</b><div class="m">ATR ${sig.tf}m</div></div></div>
    <div class="note">Evaluated every 5 seconds on the ${sig.tf}-minute frame at ${hms(sig.t)}. Auto paper trading is <b>${st.auto_paper ? 'ON' : 'OFF'}</b>.</div>`;
  const L2 = D.signals || [];
  $('slog').innerHTML = '<thead><tr><th style="text-align:left">Time</th><th style="text-align:left">Signal</th><th style="text-align:left">Contract</th><th>Strength</th><th>Score</th><th>Spot</th><th>Entry</th><th>SL</th><th>T1</th><th>T2</th><th style="text-align:left">Why</th></tr></thead><tbody>' +
    (L2.length ? L2.map(s => `<tr><td style="text-align:left">${s.time}</td><td style="text-align:left"><b class="${s.side === 'CE' ? 'ce' : 'pe'}">BUY ${s.side === 'CE' ? 'CALL' : 'PUT'}</b></td><td style="text-align:left">${esc(s.tsym)}</td><td>${s.strength}</td><td>${sg(s.score, 0)}</td><td>${f(s.spot)}</td><td>${f(s.entry)}</td><td class="dn">${f(s.sl)}</td><td class="up">${f(s.t1)}</td><td class="up">${f(s.t2)}</td><td style="text-align:left;white-space:normal;min-width:260px" class="m">${esc((s.reasons || []).slice(0, 3).join(' · '))}</td></tr>`).join('')
      : '<tr><td colspan=11 class="empty">No signals yet today</td></tr>') + '</tbody>';
  if (!$('form').dataset.ok) buildForm(st);
}
const FIELDS = [['auto_paper', 'Auto paper-trade signals', 'bool'], ['lots', 'Lots per trade'], ['tf', 'Trend time frame (min)'], ['entry_score', 'Entry score (0-100)'], ['strong_score', 'Strong score'],
  ['confirm_evals', 'Confirmations (5 s each)'], ['start', 'First entry (HH:MM)', 'text'], ['last_entry', 'Last entry (HH:MM)', 'text'], ['square_off', 'Square off (HH:MM)', 'text'],
  ['iv_cap', 'Max ATM IV'], ['delta_lo', 'Min delta'], ['delta_hi', 'Max delta'], ['max_spread', 'Max spread %'], ['sl_atr', 'Stop: ATR multiple'], ['t1_r', 'Target 1 (R)'], ['t2_r', 'Target 2 (R)'],
  ['time_stop_min', 'Time stop (min)'], ['reverse_score', 'Exit on opposite score'], ['max_trades', 'Max trades / day'], ['cooldown_min', 'Cool-down after exit (min)'], ['daily_loss_limit', 'Daily loss limit (₹, negative)']];
function buildForm(st) { $('form').dataset.ok = 1;
  $('form').innerHTML = FIELDS.map(([k, n, t]) => t === 'bool' ? `<label>${n}<select data-k="${k}"><option value="true">On</option><option value="false">Off</option></select></label>` : `<label>${n}<input data-k="${k}" type="${t || 'number'}" step="any"></label>`).join('');
  $('form').querySelectorAll('[data-k]').forEach(el => el.value = String(st[el.dataset.k])); }
$('save').onclick = async () => { const d = {}; $('form').querySelectorAll('[data-k]').forEach(el => d[el.dataset.k] = el.value); const r = await post('/api/settings', d);
  toast(r.ok ? 'Settings saved' : 'Could not save settings', r.ok ? C.up : C.dn); };

/* ---------------- live trades ---------------- */
function tradesTab() {
  const D = S.D, st = D.stats, T = D.trades || [];
  const k = [['Net P&L (after charges)', `<span class="${cls(st.net)}">${rs(st.net)}</span>`, `realized ${rs(st.realized)} · open ${rs(st.unrealized)}`], ['Win rate', st.win_rate + '%', `${st.wins} won · ${st.losses} lost`],
    ['Trades today', st.count, `${st.open} open`], ['Average R', sg(st.avg_r), `avg win ${rs(st.avg_win)} · loss ${rs(st.avg_loss)}`], ['Max drawdown', rs(st.max_dd), 'on closed trades'], ['Charges (est.)', rs(st.charges), 'brokerage, STT, fees, GST']];
  $('tmk').innerHTML = k.map(([t, v, s]) => `<div class="card kpi"><small>${t}</small><b>${v}</b><em>${s}</em></div>`).join('');
  const op = T.filter(t => t.status === 'OPEN'); $('tmo').textContent = op.length + ' open';
  $('open').innerHTML = op.length ? op.map(t => { const lo = Math.min(t.sl, t.sl0, t.ltp), hi = Math.max(t.t2, t.ltp), pos = v => ((v - lo) / (hi - lo || 1) * 100).toFixed(1) + '%', age = Math.round((D.now - t.opened) / 60);
    return `<div class="trade ${t.side}"><div class="row"><b style="font-size:15px" class="${t.side === 'CE' ? 'ce' : 'pe'}">${esc(t.tsym)}</b><span class="m">${t.lots} lot × ${t.lot} · ${t.source} · ${age} min</span><span class="sp"></span>
      <span class="pnl num ${cls(t.pnl)}">${rs(t.pnl)}</span><span class="${cls(t.r)}">${sg(t.r)}R</span><button class="bad" data-close="${t.id}">Exit</button></div>
      <div class="track"><div class="ln"></div>
       <div class="mk" style="left:${pos(t.sl)}">SL ${f(t.sl)}</div><div class="mk" style="left:${pos(t.entry)}">Entry ${f(t.entry)}</div><div class="mk" style="left:${pos(t.t1)}">${t.t1_hit ? '✓ ' : ''}T1 ${f(t.t1)}</div><div class="mk" style="left:${pos(t.t2)}">T2 ${f(t.t2)}</div>
       <div class="px" style="left:${pos(t.ltp)};border-color:${t.ltp >= t.entry ? C.up : C.dn}" title="LTP ${f(t.ltp)}"></div></div>
      <div class="row num m" style="gap:16px"><span>LTP <b style="color:var(--t)">${f(t.ltp)}</b></span><span>MFE <span class="up">${sg(t.mfe)}</span></span><span>MAE <span class="dn">${sg(t.mae)}</span></span><span>Open qty ${t.open_qty}</span><span>Booked ${rs(t.realized)}</span></div>
      <div style="margin-top:8px">${t.events.slice(-4).map(e => `<div class="ev">${hms(e[0])} · ${esc(e[1])}</div>`).join('')}</div></div>`; }).join('') : '<p class="empty">No open trades. Signals open paper trades automatically when auto paper trading is on, or click any LTP in the option chain.</p>';
  const eq = D.equity || [];
  chart('c_eq', 'line', [{l: 'Equity', c: C.up, fill: true, bg: '#18b26b1f', x: {pointRadius: 3, stepped: true}}], {yfmt: v => '₹' + L(v)});
  upd('c_eq', ['Start'].concat(eq.map(e => hm(e[0]))), [[0].concat(eq.map(e => e[1]))], c => { const last = eq.length ? eq.at(-1)[1] : 0; c.data.datasets[0].borderColor = last >= 0 ? C.up : C.dn; c.data.datasets[0].backgroundColor = last >= 0 ? '#18b26b1f' : '#eb5b5c1f'; });
  const cl = T.filter(t => t.status === 'CLOSED');
  $('closed').innerHTML = '<thead><tr><th style="text-align:left">Contract</th><th>In</th><th>Out</th><th>Qty</th><th>Entry</th><th>Exit</th><th>MFE</th><th>MAE</th><th>R</th><th>Gross</th><th>Charges</th><th>Net</th><th style="text-align:left">Exit reason</th></tr></thead><tbody>' +
    (cl.length ? cl.map(t => `<tr><td style="text-align:left"><b class="${t.side === 'CE' ? 'ce' : 'pe'}">${esc(t.tsym)}</b></td><td>${hm(t.opened)}</td><td>${hm(t.closed)}</td><td>${t.qty}</td><td>${f(t.entry)}</td><td>${f(t.exit)}</td><td class="up">${sg(t.mfe)}</td><td class="dn">${sg(t.mae)}</td><td class="${cls(t.r)}">${sg(t.r)}</td><td class="${cls(t.pnl)}">${rs(t.pnl)}</td><td class="m">${rs(t.charges)}</td><td class="${cls(t.net)}"><b>${rs(t.net)}</b></td><td style="text-align:left">${esc(t.reason)}</td></tr>`).join('')
      : '<tr><td colspan=13 class="empty">No closed trades yet</td></tr>') + '</tbody>';
  T.forEach(t => { const p = S.seenTr[t.id]; if (p && p !== t.status && t.status === 'CLOSED') toast(`Trade closed: <b>${esc(t.tsym)}</b> ${esc(t.reason)} · <span class="${cls(t.net)}">${rs(t.net)}</span>`, t.net >= 0 ? C.up : C.dn); S.seenTr[t.id] = t.status; });
  const P = D.positions || {}; $('kpn').textContent = P.note || '';
  $('kpos').innerHTML = '<thead><tr><th style="text-align:left">Position</th><th>Product</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&L</th></tr></thead><tbody>' +
    ((P.net || []).length ? P.net.map(p => `<tr><td style="text-align:left">${esc(p.tsym)}</td><td>${p.product}</td><td>${p.qty}</td><td>${f(p.avg)}</td><td>${f(p.ltp)}</td><td class="${cls(p.pnl)}">${rs(p.pnl)}</td></tr>`).join('') : `<tr><td colspan=6 class="empty">${D.mode === 'KITE' ? 'No positions in your Kite account' : 'Available after logging in with Kite'}</td></tr>`) + '</tbody>';
  $('kord').innerHTML = '<thead><tr><th style="text-align:left">Order</th><th>Time</th><th>Side</th><th>Qty</th><th>Price</th><th>Status</th></tr></thead><tbody>' +
    ((P.orders || []).length ? P.orders.map(o => `<tr><td style="text-align:left">${esc(o.tsym)}</td><td>${o.t}</td><td class="${o.side === 'BUY' ? 'up' : 'dn'}">${o.side}</td><td>${o.qty}</td><td>${f(o.px)}</td><td>${esc(o.status)}</td></tr>`).join('') : '<tr><td colspan=6 class="empty">No orders today</td></tr>') + '</tbody>';
}
$('open').onclick = async e => { const b = e.target.closest('[data-close]'); if (!b) return; b.disabled = true; const r = await post('/api/trade/close', {id: b.dataset.close}); if (r.ok) toast(`Exited <b>${esc(r.trade.tsym)}</b> · ${rs(r.trade.net)}`, C.warn); pull(); };

/* ---------------- main loop ---------------- */
const TABS = {ov: overview, oc: chainTab, gk: greeksTab, of: flowTab, fu: futTab, br: breadthTab, sg: signalsTab, tm: tradesTab};
function render() { if (!S.D || !S.D.auth || !S.D.chain) return; try { header(); } catch (e) { console.error(e); } try { TABS[S.tab](); } catch (e) { console.error(S.tab, e); }
  if (S.tab !== 'tm') (S.D.trades || []).forEach(t => { const p = S.seenTr[t.id]; if (p && p !== t.status && t.status === 'CLOSED') toast(`Trade closed: <b>${esc(t.tsym)}</b> ${esc(t.reason)} · ${rs(t.net)}`, t.net >= 0 ? C.up : C.dn); S.seenTr[t.id] = t.status; }); }
function loginBanner(d) {
  $('banner').classList.add('on');
  $('banner').innerHTML = d.busy ? '<div class="row"><b>Starting…</b><div class="skel" style="flex:1"></div></div>' :
    `<h2 style="margin:0 0 6px">Connect your Zerodha account</h2><p class="m" style="margin:0 0 12px">${esc(d.msg || '')}. ${d.has_keys ? 'Log in with Kite to stream live NIFTY options data.' : 'First save your Kite Connect API key and secret.'}</p>
     <div class="row"><button class="pri" onclick="location.href='${d.has_keys ? '/login' : '/setup'}'">${d.has_keys ? 'Login with Kite' : 'Set up API keys'}</button>
     <button onclick="post('/api/sim').then(()=>setTimeout(pull,800))">Try the simulator</button><a href="/setup" class="m" style="margin-left:8px">Settings</a></div>`;
}
async function pull() {
  if (S.busy) return; S.busy = true;
  try {
    const d = await (await fetch(`/api/snapshot?expiry=${S.exp}&width=${S.width}`)).json();
    if (!d.auth) { S.D = null; loginBanner(d); $('clock').textContent = 'not connected'; $('dot').className = 'dot err'; return; }
    if (d.error || !d.chain) return;
    const first = !S.D; S.D = d; if (!S.exp) S.exp = '';
    if (d.signals && d.signals.length) { const top = d.signals[0].id; if (S.seenSig && S.seenSig !== top) { const s = d.signals[0];
      toast(`<b class="${s.side === 'CE' ? 'ce' : 'pe'}">BUY ${s.side === 'CE' ? 'CALL' : 'PUT'}</b> ${esc(s.tsym)} @ ${f(s.entry)} · ${s.strength}<br><span class="m">SL ${f(s.sl)} · T1 ${f(s.t1)} · T2 ${f(s.t2)}</span>`, s.side === 'CE' ? C.ce : C.pe);
      loadCandles(false); } S.seenSig = top; } else S.seenSig = S.seenSig || 'none';
    render(); if (first) { loadCandles(true); }
  } catch (e) { $('clock').textContent = 'server not reachable'; $('dot').className = 'dot err'; }
  finally { S.busy = false; }
}
if (location.hash && TABS[location.hash.slice(1)]) document.querySelector(`nav a[data-t="${location.hash.slice(1)}"]`).click();
pull(); setInterval(pull, 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) pull(); });
