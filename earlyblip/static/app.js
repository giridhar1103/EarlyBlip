'use strict';
/* EarlyBlip front end. No framework: small DOM helpers, hand-rolled SVG charts, hash routing. */

// ------------------------------------------------------------------ helpers
const $app = document.getElementById('app');
const SVGNS = 'http://www.w3.org/2000/svg';

function h(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'style') node.style.cssText = v;   // CSSOM, allowed by the CSP; style attributes are not
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'html') node.innerHTML = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) node.append(kid.nodeType ? kid : String(kid));
  return node;
}
function s(tag, attrs, ...kids) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null) continue;
    if (k === 'style') node.style.cssText = v; else node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return node;
}
const nf = new Intl.NumberFormat('en-US');
const fmt = n => n == null ? '–' : nf.format(Math.round(n));
const pct = (n, d = 0) => n == null ? '–' : (n * 100).toFixed(d) + '%';
const signed = (n, d = 2) => n == null ? '–' : (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(d);
const day = iso => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
const dayYear = iso => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
function ago(iso) {
  if (!iso) return 'never';
  const m = Math.round((Date.now() - new Date(iso)) / 60000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m} min ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}
function bytes(n) {
  if (n == null) return '–';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
}
async function api(path, options) {
  const res = await fetch('api/' + path, options);
  let body = null;
  try { body = await res.json(); } catch (_) { /* empty */ }
  if (!res.ok) throw new Error((body && body.detail) || `Request failed (${res.status})`);
  return body;
}
// ------------------------------------------------------------------ chart kit
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function tooltipFor(wrap) {
  let tip = wrap.querySelector('.tooltip');
  if (!tip) { tip = h('div', { class: 'tooltip', role: 'status' }); tip.hidden = true; wrap.append(tip); }
  return tip;
}
function showTip(wrap, x, y, head, rows) {
  const tip = tooltipFor(wrap);
  tip.replaceChildren(h('div', { class: 't-head' }, head),
    ...rows.map(r => h('div', { class: 't-row' }, r.color ? h('span', { class: 'dot', style: `background:${r.color}` }) : null,
      h('span', {}, r.label), h('b', { style: 'margin-left:auto;padding-left:10px' }, r.value))));
  const box = wrap.getBoundingClientRect();
  tip.style.left = Math.min(Math.max(x, 70), box.width - 70) + 'px';
  tip.style.top = y + 'px';
  tip.hidden = false;
}
const hideTip = wrap => { const t = wrap.querySelector('.tooltip'); if (t) t.hidden = true; };

function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function tableToggle(rows, columns) {
  const wrap = h('div');
  const btn = h('button', { class: 'table-toggle', type: 'button', 'aria-expanded': 'false' }, 'Show as table');
  const box = h('div', { class: 'data-table' }); box.hidden = true;
  btn.addEventListener('click', () => {
    const open = box.hidden; box.hidden = !open; btn.setAttribute('aria-expanded', String(open));
    btn.textContent = open ? 'Hide table' : 'Show as table';
    if (open && !box.firstChild) box.append(h('table', {},
      h('thead', {}, h('tr', {}, columns.map(c => h('th', { class: c.num ? 'num' : '' }, c.label)))),
      h('tbody', {}, rows.map(r => h('tr', {}, columns.map(c => h('td', { class: c.num ? 'num' : '' }, c.get(r))))))));
  });
  wrap.append(btn, box);
  return wrap;
}

/* Single-axis line chart. series: [{name, color, values:[number|null]}], labels: x labels (ISO dates). */
function lineChart({ labels, series, height = 180, yMin = 0, yMax, format = fmt, band, zero, xFormat = day, head = l => `Week of ${day(l)}` }) {
  const W = 640, H = height, L = 40, R = 12, T = 10, B = 24;
  const all = series.flatMap(x => x.values).filter(v => v != null);
  if (band) all.push(...band.flatMap(b => b ? [b[0], b[1]] : []));
  if (!all.length) return h('div', { class: 'empty' }, 'No data yet.');
  const lo = yMin != null ? yMin : Math.min(...all);
  const hi = yMax != null ? yMax : niceMax(Math.max(...all));
  const n = labels.length;
  const x = i => L + (n <= 1 ? (W - L - R) / 2 : i * (W - L - R) / (n - 1));
  const y = v => T + (H - T - B) * (1 - (v - lo) / ((hi - lo) || 1));
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': series.map(x => x.name).join(' and ') });
  const ticks = [lo, lo + (hi - lo) / 2, hi];
  for (const t of ticks) {
    svg.append(s('line', { class: 'gridline', x1: L, x2: W - R, y1: y(t), y2: y(t) }));
    svg.append(s('text', { class: 'tick', x: L - 6, y: y(t) + 4, 'text-anchor': 'end' }, format(t)));
  }
  if (zero && lo < 0 && hi > 0) svg.append(s('line', { class: 'axisline', x1: L, x2: W - R, y1: y(0), y2: y(0) }));
  const every = Math.max(1, Math.ceil(n / 6));
  labels.forEach((lab, i) => {
    if (i % every === 0 || i === n - 1) svg.append(s('text', { class: 'tick', x: x(i), y: H - 6, 'text-anchor': 'middle' }, xFormat(lab)));
  });
  if (band) {
    const pts = band.map((b, i) => b ? [x(i), y(b[1])] : null).filter(Boolean);
    const back = band.map((b, i) => b ? [x(i), y(b[0])] : null).filter(Boolean).reverse();
    if (pts.length > 1) svg.append(s('path', { d: 'M' + [...pts, ...back].map(p => p.join(',')).join('L') + 'Z', fill: css('--mid'), opacity: .9 }));
  }
  for (const ser of series) {
    let d = '', pen = false;
    ser.values.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      d += (pen ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1); pen = true;
    });
    svg.append(s('path', { d, fill: 'none', stroke: ser.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    const last = ser.values.map((v, i) => [v, i]).filter(p => p[0] != null).pop();
    if (last) svg.append(s('circle', { cx: x(last[1]), cy: y(last[0]), r: 4, fill: ser.color, stroke: css('--surface'), 'stroke-width': 2 }));
  }
  const cross = s('line', { class: 'axisline', y1: T, y2: H - B, visibility: 'hidden' });
  svg.append(cross);
  const wrap = h('div', { class: 'chart' }, svg);
  const hit = s('rect', { x: L, y: T, width: W - L - R, height: H - T - B, fill: 'transparent' });
  svg.append(hit);
  hit.addEventListener('mousemove', ev => {
    const r = svg.getBoundingClientRect();
    const px = (ev.clientX - r.left) * W / r.width;
    const i = Math.max(0, Math.min(n - 1, Math.round((px - L) / ((W - L - R) / Math.max(1, n - 1)))));
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    const rows = series.map(ser => ({ color: ser.color, label: ser.name, value: ser.values[i] == null ? '–' : format(ser.values[i]) }));
    if (band && band[i]) rows.push({ label: '95% interval', value: `${format(band[i][0])} to ${format(band[i][1])}` });
    showTip(wrap, x(i) * r.width / W, T * r.height / H + 8, head(labels[i]), rows);
  });
  hit.addEventListener('mouseleave', () => { cross.setAttribute('visibility', 'hidden'); hideTip(wrap); });
  return wrap;
}


/* Stacked bars on one axis. series: [{name, color, values}]; 2px surface gap between stacked segments. */
function barChart({ labels, series, height = 150, format = fmt, xFormat = day, head = l => l }) {
  const W = 640, H = height, L = 40, R = 8, T = 10, B = 22;
  const n = labels.length;
  if (!n) return h('div', { class: 'empty' }, 'No activity in this window.');
  const totals = labels.map((_, i) => series.reduce((a, ser) => a + (ser.values[i] || 0), 0));
  const hi = niceMax(Math.max(...totals, 1));
  const bw = (W - L - R) / n;
  const y = v => T + (H - T - B) * (1 - v / hi);
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': series.map(x => x.name).join(', ') });
  for (const t of [0, hi / 2, hi]) {
    svg.append(s('line', { class: t ? 'gridline' : 'axisline', x1: L, x2: W - R, y1: y(t), y2: y(t) }));
    svg.append(s('text', { class: 'tick', x: L - 6, y: y(t) + 4, 'text-anchor': 'end' }, format(t)));
  }
  const wrap = h('div', { class: 'chart' }, svg);
  const every = Math.max(1, Math.ceil(n / 6));
  labels.forEach((lab, i) => {
    let base = 0;
    const x = L + i * bw + Math.min(1, bw * 0.15);
    const w = Math.max(1, bw - Math.min(2, bw * 0.3));
    series.forEach((ser, k) => {
      const v = ser.values[i] || 0;
      if (!v) return;
      const top = y(base + v), bottom = y(base) - (base ? 2 : 0);
      svg.append(s('rect', { x, y: top, width: w, height: Math.max(1, bottom - top), rx: Math.min(2, w / 2), fill: ser.color }));
      base += v;
    });
    if (i % every === 0) svg.append(s('text', { class: 'tick', x: x + w / 2, y: H - 6, 'text-anchor': 'middle' }, xFormat(lab)));
    const hit = s('rect', { x: L + i * bw, y: T, width: bw, height: H - T - B, fill: 'transparent' });
    svg.append(hit);
    hit.addEventListener('mousemove', () => {
      const r = svg.getBoundingClientRect();
      showTip(wrap, (x + w / 2) * r.width / W, T * r.height / H + 6, head(lab),
        series.map(ser => ({ color: ser.color, label: ser.name, value: format(ser.values[i] || 0) })));
    });
    hit.addEventListener('mouseleave', () => hideTip(wrap));
  });
  return wrap;
}

function sparkline(values, color, w = 96, hgt = 26) {
  const vals = values.map(v => v == null ? null : v);
  const real = vals.filter(v => v != null);
  const svg = s('svg', { viewBox: `0 0 ${w} ${hgt}`, width: w, height: hgt, 'aria-hidden': 'true' });
  if (real.length < 2) return svg;
  const hi = Math.max(...real, 1), lo = Math.min(0, ...real);
  const x = i => 2 + i * (w - 4) / (vals.length - 1);
  const y = v => hgt - 3 - (hgt - 6) * (v - lo) / ((hi - lo) || 1);
  let d = '', pen = false;
  vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + x(i).toFixed(1) + ',' + y(v).toFixed(1); pen = true; });
  svg.append(s('path', { d, fill: 'none', stroke: color, 'stroke-width': 1.6, 'stroke-linejoin': 'round' }));
  const li = vals.length - 1;
  if (vals[li] != null) svg.append(s('circle', { cx: x(li), cy: y(vals[li]), r: 2.4, fill: color }));
  return svg;
}

/* Net sentiment on [-1, 1]: a gray track, a mark at the value and a whisker for the interval. */
// ------------------------------------------------------------------ shared blocks
function stat(label, value, delta, title) {
  return h('div', { class: 'card stat', title }, h('div', { class: 'label' }, label), h('div', { class: 'value' }, value),
    delta ? h('div', { class: 'delta' }, delta) : null);
}
// ------------------------------------------------------------------ pipeline
async function pipelineView() {
  if (typeof ensureDateline === 'function') ensureDateline();
  const d = await api('pipeline');
  const fresh = Object.fromEntries(d.freshness.map(f => [f.source, f]));
  const deleted = Object.fromEntries(d.bronze_deleted.map(b => [b.source, b]));
  const attempts = src => d.attempts_24h.filter(a => a.source === src);
  const heat = src => {
    const rows = d.days.filter(r => r.source === src);
    if (!rows.length) return h('div', { class: 'empty' }, 'No windows yet.');
    const pad = (new Date(rows[0].day + 'T00:00:00Z').getUTCDay() + 6) % 7;
    const color = r => !r ? 'transparent' : r.failed ? css('--critical') : r.done >= r.total ? css('--good')
      : r.done ? `color-mix(in srgb, ${css('--good')} ${Math.round(25 + r.done / r.total * 60)}%, ${css('--grid')})` : css('--grid');
    return h('div', { class: 'heat' }, h('div', { class: 'cells' }, [...Array(pad).fill(null), ...rows].map(r => h('div', { class: 'cell', style: `background:${color(r)}`,
      title: r ? `${r.day}: ${r.done}/${r.total} windows loaded${r.missing ? `, ${r.missing} never published` : ''}${r.failed ? `, ${r.failed} retrying` : ''}, ${fmt(r.rows)} rows kept` : '' }))),
      h('div', { class: 'legend small' }, h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--good')}` }), 'loaded'),
        h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--grid')}` }), 'waiting'),
        h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--critical')}` }), 'retrying')));
  };
  const card = (src, title, unit) => {
    const f = fresh[src] || {}, b = deleted[src] || {};
    return h('div', { class: 'card' }, h('h3', {}, title),
      h('p', { class: 'sub' }, `One window per ${unit}: fetched, written to a raw file, loaded in one transaction, then the raw file is deleted.`),
      h('dl', { class: 'kv' },
        h('dt', {}, 'Loaded'), h('dd', {}, `${fmt(f.done)} of ${fmt(f.total)} windows (${pct(f.total ? f.done / f.total : null)})`),
        h('dt', {}, 'Fresh through'), h('dd', {}, f.loaded_through ? `${dayYear(f.loaded_through)} ${new Date(f.loaded_through).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })} UTC (${ago(f.loaded_through)})` : '–'),
        src === 'hn' ? [h('dt', {}, 'Awaiting settle'), h('dd', {}, `${fmt(f.awaiting_settle)} recent hours are fetched again after 48 h, once points settle`)] : null,
        h('dt', {}, 'Raw deleted'), h('dd', {}, `${fmt(b.files_deleted)} files, ${bytes(b.bytes_deleted)}`),
        h('dt', {}, 'Last 24 h'), h('dd', {}, attempts(src).map(a => `${fmt(a.n)} ${a.outcome} (avg ${a.avg_seconds}s)`).join(' · ') || '–')),
      h('div', { style: 'margin-top:14px' }, heat(src)));
  };
  $app.replaceChildren(
    h('div', {}, h('div', { class: 'kicker' }, 'Pipeline'), h('h1', {}, 'How the data gets here'),
      h('p', { class: 'lede' }, 'Six months were backfilled and new data arrives continuously. Every source window is a row in a ledger with retries, backoff and leases, so an outage or a crash delays data but never loses or duplicates it.')),
    h('div', { class: 'pipe section' },
      [['Ledger', 'Hacker News hours and GDELT 15-minute files, newest first, live windows before backfill'],
       ['Raw', 'Each payload is written to disk, loaded, then deleted; a failed load reuses the file'],
       ['Clean', 'Every HN story and comment; GDELT headlines about technology, with tone'],
       ['Terms', 'About 84,000 phrases counted per day: mentions, threads, authors, front page, press'],
       ['Radar', 'Trends against each phrase’s own history, classification, notes, co-mentions']].map(([t, x]) =>
        h('div', { class: 'stage' }, h('b', {}, t), h('span', { class: 'muted' }, x)))),
    h('div', { class: 'grid g2 section' }, card('hn', 'Hacker News', 'hour'), card('gdelt', 'GDELT news', '15-minute file')),
    h('div', { class: 'grid g4 section' },
      stat('HN stories and comments', fmt(d.sizes.hn_items), 'kept in full, six months'),
      stat('Technology headlines', fmt(d.sizes.press_articles), 'filtered from the global news graph'),
      stat('Phrases counted', fmt(d.sizes.vocabulary), `${fmt(d.sizes.term_days)} term-days`),
      stat('Warehouse', bytes(d.sizes.database_bytes), `raw files held right now: ${bytes(d.raw_held.bytes || 0)}`)),
    h('div', { class: 'section card' }, h('h3', {}, 'Retrying or failed windows'),
      d.failures.length ? h('div', { class: 'table-wrap', style: 'margin-top:8px' }, h('table', {},
        h('thead', {}, h('tr', {}, ['Source', 'Window', 'Attempts', 'Status', 'Last error'].map(x => h('th', {}, x)))),
        h('tbody', {}, d.failures.map(f => h('tr', {}, h('td', {}, f.source), h('td', {}, new Date(f.window_start).toISOString().slice(0, 16).replace('T', ' ')),
          h('td', {}, f.attempts), h('td', {}, f.status), h('td', { class: 'mono', style: 'white-space:normal' }, f.error))))))
        : h('p', { class: 'muted' }, 'None. Every attempted window has loaded.')));
}

// ------------------------------------------------------------------ evaluation
function simpleTable(headers, rows, numFrom = 1) {
  return h('div', { class: 'table-wrap' }, h('table', {},
    h('thead', {}, h('tr', {}, headers.map((x, i) => h('th', { class: i >= numFrom ? 'num' : '' }, x)))),
    h('tbody', {}, rows.map(r => h('tr', { style: 'cursor:default' }, r.map((c, i) => h('td', { class: i >= numFrom ? 'num' : '' }, c)))))));
}
const pending = what => h('div', { class: 'notice' }, `${what}: results pending. This section fills in when the experiment finishes.`);

async function evaluationView() {
  if (typeof ensureDateline === 'function') ensureDateline();
  const d = await api('evaluation');
  const det = d.detector && d.detector.metrics;
  const tech = det && det.tech;
  const term = det && det.term;
  const canon = d.canon && d.canon.metrics;
  const bev = d.briefs && d.briefs.metrics;
  const sen = d.sentiment;
  const es = tech && tech.summary['emerging score'];
  const colors = [css('--dev'), css('--press'), css('--muted')];
  const detTable = k => simpleTable(['Ranking', 'Precision@10', '@25', '@50', 'Breakouts in top 50', 'Median days to peak'],
    Object.entries(k.summary).map(([n, v]) => [n, pct(v['p@10']), pct(v['p@25']), pct(v['p@50']), pct(v['recall@50']), v.median_lead_days ?? '–']));
  $app.replaceChildren(
    h('div', {}, h('div', { class: 'kicker' }, 'Evaluation'), h('h1', {}, 'Is any of this accurate?'),
      h('p', { class: 'lede' }, 'Every number here is produced by a script in the repository and read from the warehouse, with 95% bootstrap intervals where sampling matters.')),
    h('div', { class: 'grid g4 section' },
      stat('Top-10 flags that became big', es ? pct(es['p@10']) : '–', es ? `raw volume ranking: ${pct(tech.summary['raw volume (7 days)']['p@10'])}` : 'pending'),
      stat('Breakouts caught early', es ? pct(es['recall@50']) : '–', es ? `a median ${es.median_lead_days} days before their peak` : 'pending'),
      stat('Classifier precision', canon ? pct(canon.precision_vs_strong) : '–', canon ? `κ ${canon.is_tech_kappa.toFixed(2)} against a stronger model` : 'pending'),
      stat('Unsupported claims in notes', bev ? pct(bev.summary.unsupported_share) : '–', bev ? `${fmt(bev.summary.points)} points judged` : 'pending')),
    tech ? h('div', { class: 'section card' }, h('h3', {}, 'D1 · Does the radar spot what becomes big?'),
      h('p', { class: 'sub' }, `For each of ${tech.as_of_dates} weeks, the radar was rebuilt from data up to that day only, then checked against the next ${det.horizon_days} days. Sustained means ${det.definitions.sustained}.`),
      h('div', { class: 'kicker', style: 'margin:6px 0' }, 'Technologies'), detTable(tech),
      term ? [h('div', { class: 'kicker', style: 'margin:16px 0 6px' }, 'All counted phrases'), detTable(term)] : null,
      h('div', { style: 'margin-top:16px' }, h('div', { class: 'legend' }, ...Object.keys(tech.summary).map((k, i) => h('span', {}, h('span', { class: 'swatch', style: `background:${colors[i]}` }), k))),
        lineChart({ labels: tech.per_date.map(r => r.as_of), yMin: 0, yMax: 1, format: v => pct(v), height: 170, head: l => `As of ${dayYear(l)}`,
          series: Object.keys(tech.summary).map((k, i) => ({ name: `${k}, precision@10`, color: colors[i], values: tech.per_date.map(r => r[k] ? r[k]['p@10'] : null) })) })),
      h('p', { class: 'note' }, 'On technologies the emerging score and plain growth are tied; on raw phrases it is clearly better, because weighting by distinct threads stops one long argument or a pasted log from topping the list.'))
      : pending('Radar backtest'),
    canon ? h('div', { class: 'section card' }, h('h3', {}, 'C1 · Is the classifier right about what is a technology?'),
      h('p', { class: 'sub' }, `${fmt(canon.sample)} classified phrases (half accepted, half rejected) were classified again, independently, by a stronger model with the same instructions and examples.`),
      h('div', { class: 'grid g4', style: 'margin-bottom:12px' },
        stat('Agreement', pct(canon.is_tech_agreement), `κ ${canon.is_tech_kappa.toFixed(2)} (${canon.is_tech_kappa_ci[0]} to ${canon.is_tech_kappa_ci[1]})`),
        stat('Precision', pct(canon.precision_vs_strong), 'accepted phrases the stronger model also accepts'),
        stat('Recall', pct(canon.recall_vs_strong_estimated), 'reweighted to the real accept rate'),
        stat('Same category', pct(canon.category_agreement), 'where both accept')),
      canon.disagreements.length ? h('details', {}, h('summary', { class: 'tiny', style: 'cursor:pointer' }, `The ${canon.disagreements.length} disagreements`),
        simpleTable(['Phrase', 'Fast model', 'Stronger model'], canon.disagreements.map(x => [x.term, x.fast ? `technology (${x.fast_cat})` : 'not a technology',
          x.strong ? `technology (${x.strong_cat})` : 'not a technology']), 9)) : null) : pending('Classifier check'),
    bev ? h('div', { class: 'section card' }, h('h3', {}, 'B1 · Are the notes faithful to their sources?'),
      h('p', { class: 'sub' }, `${bev.summary.briefs} published notes, each point judged by a stronger model against the exact posts, headlines and figures it was written from. Quotes that are not verbatim are removed before publishing; that guard removed ${pct(bev.summary.quote_guard_fired)} of the quotes the model proposed.`),
      h('div', { class: 'grid g4', style: 'margin-bottom:12px' },
        stat('Supported', pct(bev.summary.supported_share)), stat('Partly supported', pct(bev.summary.partial_share), 'backed in part, or overstated'),
        stat('Unsupported', pct(bev.summary.unsupported_share)), stat('Relevance', `${bev.summary.mean_relevance} / 5`)),
      h('details', {}, h('summary', { class: 'tiny', style: 'cursor:pointer' }, 'Every note and the judge’s comment'),
        simpleTable(['Technology', 'Supported', 'Partial', 'Unsupported', 'Judge'], bev.runs.map(r =>
          [h('a', { href: `#/t/${encodeURIComponent(r.tech)}` }, r.tech), r.point_verdicts.supported, r.point_verdicts.partial, r.point_verdicts.unsupported,
           h('span', { class: 'small' }, r.notes.slice(0, 180))]), 9))) : pending('Note faithfulness'),
    sen ? h('div', { class: 'section card' }, h('h3', {}, 'Side investigation · can a small model read developer sentiment?'),
      h('p', { class: 'sub' }, 'Before the radar, the project tried to label the stance of every AI coding comment: a large model labels a sample, a small local model learns from it. It was not shipped, and the reasons are the result.'),
      h('div', { class: 'grid g4', style: 'margin-bottom:12px' },
        stat('Label reliability', `κ ${sen.kappa}`, `large model vs a stronger one (${sen.kappa_ci[0]} to ${sen.kappa_ci[1]})`),
        stat('Best frozen embedding', sen.best_frozen.macro_f1.toFixed(2), `macro-F1, ${sen.best_frozen.model}; ${sen.embeddings_tried} models tried, intervals overlap`),
        stat('Fine-tuned', sen.finetuned ? sen.finetuned.macro_f1.toFixed(2) : '–', 'macro-F1, no better than frozen'),
        stat('Three classes', sen.three_class.toFixed(2), 'dropping “mixed” helps more than any model')),
      h('p', { class: 'note' }, `The labels themselves disagree a quarter of the time, so no student can do much better; per-comment sentiment at this accuracy would mislead. Counting predicted labels estimated shares within ${sen.quantification.classify_and_count} points on average, better than the confusion-corrected count (${sen.quantification.adjusted_count}). Details in docs/EVALUATION.md.`))
      : null);
}

// ------------------------------------------------------------------ live observability
const WORKERS = {
  ingest: ['Ingest', 'fetches windows, loads them, deletes raw files', 180],
  counter: ['Counter', 'term counts and trends, hourly', 180],
  operator: ['Model worker', 'classifies new movers, writes notes', 180],
};
const hhmm = iso => new Date(iso).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
let liveTimer = null;

async function liveView() {
  if (typeof ensureDateline === 'function') ensureDateline();
  const root = h('div', {}, h('div', { class: 'loading' }, 'Reading live telemetry…'));
  $app.replaceChildren(
    h('div', {}, h('div', { class: 'kicker' }, h('span', { class: 'pulse', 'aria-hidden': 'true' }), 'Live'),
      h('h1', {}, 'System health, right now'),
      h('p', { class: 'lede' }, 'Worker heartbeats, automated data checks, throughput and every model call. Refreshes every 15 seconds.')),
    root);
  const draw = async () => {
    if (!document.body.contains(root)) { clearInterval(liveTimer); return; }
    let d;
    try { d = await api('live'); } catch (err) { root.replaceChildren(h('p', { class: 'error' }, err.message)); return; }
    const beats = Object.fromEntries(d.heartbeats.map(b => [b.worker, b]));
    const now = new Date(d.now);
    const buckets = [...new Set(d.throughput.map(t => t.bucket))].sort();
    const series = (src, field) => buckets.map(b => { const r = d.throughput.find(t => t.source === src && t.bucket === b); return r ? r[field] : 0; });
    const w = d.work;
    root.replaceChildren(
      h('div', { class: 'grid g3 section' }, Object.entries(WORKERS).map(([key, [name, what, limit]]) => {
        const b = beats[key];
        const age = b ? (now - new Date(b.at)) / 1000 : null;
        const ok = age != null && age < limit && !(b.detail && b.detail.stopped);
        return h('div', { class: 'card stat' }, h('div', { class: 'label' }, h('span', { class: 'status ' + (ok ? 'good' : 'bad') }, ok ? '●' : '▲'), ' ', name),
          h('div', { class: 'value', style: 'font-size:20px' }, ok ? 'Running' : b ? 'Silent' : 'No signal'),
          h('div', { class: 'delta' }, b ? `last beat ${Math.round(age)}s ago · ${what}` : what));
      })),
      h('div', { class: 'section card' }, h('h3', {}, 'Automated checks'), h('p', { class: 'sub' }, 'Run against the warehouse itself on every refresh.'),
        h('div', { class: 'checks' }, d.checks.map(c => h('div', { class: 'check' },
          h('span', { class: 'status ' + (c.ok ? 'good' : 'bad') }, c.ok ? '✓ pass' : '✕ fail'), h('span', {}, c.label),
          h('span', { class: 'muted small mono' }, c.detail == null ? '' : String(c.detail).replace('T', ' ').slice(0, 19)))))),
      h('div', { class: 'grid g2 section' },
        h('div', { class: 'card' }, h('h3', {}, 'Windows loaded per 30 minutes'), h('p', { class: 'sub' }, 'Last 24 hours. Failed attempts are retried with backoff.'),
          h('div', { class: 'legend' }, h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--dev')}` }), 'HN hours'),
            h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--press')}` }), 'GDELT files'),
            h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--critical')}` }), 'failed')),
          barChart({ labels: buckets, xFormat: hhmm, head: b => `${hhmm(b)} to ${hhmm(new Date(new Date(b).getTime() + 1800e3))}`,
            series: [{ name: 'HN hours', color: css('--dev'), values: series('hn', 'done') }, { name: 'GDELT files', color: css('--press'), values: series('gdelt', 'done') },
                     { name: 'Failed', color: css('--critical'), values: buckets.map((b, i) => series('hn', 'failed')[i] + series('gdelt', 'failed')[i]) }] })),
        h('div', { class: 'card' }, h('h3', {}, 'What the models did'), h('p', { class: 'sub' }, 'Last 24 hours.'),
          h('dl', { class: 'kv' }, h('dt', {}, 'Phrases classified'), h('dd', {}, `${fmt(w.classified_24h)} (${fmt(w.accepted_24h)} were technologies)`),
            h('dt', {}, 'Notes written'), h('dd', {}, fmt(w.notes_24h)), h('dt', {}, 'Technologies tracked'), h('dd', {}, fmt(w.technologies)),
            h('dt', {}, 'Phrases classified, ever'), h('dd', {}, fmt(w.classified_total))),
          h('div', { class: 'legend', style: 'margin-top:14px' }, h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--dev')}` }), 'calls succeeded'),
            h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--critical')}` }), 'failed')),
          barChart({ labels: d.llm_hourly.map(r => r.hour), xFormat: hhmm, height: 120, head: b => new Date(b).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }),
            series: [{ name: 'Succeeded', color: css('--dev'), values: d.llm_hourly.map(r => r.ok) }, { name: 'Failed', color: css('--critical'), values: d.llm_hourly.map(r => r.failed) }] }))),
      h('div', { class: 'section card' }, h('h3', {}, 'Model calls by purpose, last 7 days'),
        h('p', { class: 'sub' }, 'Latency percentiles, success rate, fallbacks to a second provider and tokens. Cost is the list price reported for each call.'),
        h('div', { class: 'table-wrap' }, h('table', {},
          h('thead', {}, h('tr', {}, ['Purpose', 'Tier', 'Calls', 'Success', 'p50 s', 'p95 s', 'Fallbacks', 'Tokens in', 'Tokens out', 'Cost'].map((x, i) => h('th', { class: i > 1 ? 'num' : '' }, x)))),
          h('tbody', {}, d.llm.map(r => h('tr', {}, h('td', {}, r.purpose.replace(/_/g, ' ')), h('td', {}, r.tier),
            h('td', { class: 'num' }, fmt(r.calls)), h('td', { class: 'num' }, pct(r.success, 1)), h('td', { class: 'num' }, r.p50), h('td', { class: 'num' }, r.p95),
            h('td', { class: 'num' }, fmt(r.fallbacks)), h('td', { class: 'num' }, fmt(r.input_tokens)), h('td', { class: 'num' }, fmt(r.output_tokens)),
            h('td', { class: 'num' }, r.cost_usd == null ? '–' : '$' + r.cost_usd)))))),
        d.llm_errors.length ? h('p', { class: 'small muted', style: 'margin-top:10px' }, 'Failures by kind: ', d.llm_errors.map(e => `${e.error_kind} ${e.n}`).join(' · ')) : null),
      h('div', { class: 'section card' }, h('h3', {}, 'Event log'),
        h('div', { class: 'events' }, d.events.map(e => h('div', { class: 'event' + (e.bad ? ' bad' : '') },
          h('span', { class: 'mono muted' }, hhmm(e.at)), h('span', { class: 'badge' }, e.kind), h('span', {}, e.text))))));
  };
  await draw();
  clearInterval(liveTimer);
  liveTimer = setInterval(draw, 15000);
}

// ------------------------------------------------------------------ router
const ROUTES = [
  [/^#?\/?$/, () => radarView()],
  [/^#\/t\/(.+)$/, m => techView(decodeURIComponent(m[1]))],
  [/^#\/words$/, () => wordsView()],
  [/^#\/lookup(?:\?(.*))?$/, m => lookupView(new URLSearchParams(m[1] || ''))],
  [/^#\/live$/, () => liveView()],
  [/^#\/pipeline$/, () => pipelineView()],
  [/^#\/evaluation$/, () => evaluationView()],
  [/^#\/method$/, () => methodView()],
];
let renderToken = 0;
async function route() {
  const hash = location.hash || '#/';
  const token = ++renderToken;
  document.querySelectorAll('nav.tabs a').forEach(a => {
    const target = a.getAttribute('href');
    const active = target === '#/' ? (hash === '#/' || hash.startsWith('#/t/')) : hash.startsWith(target);
    if (active) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  for (const [re, view] of ROUTES) {
    const m = hash.match(re);
    if (!m) continue;
    $app.replaceChildren(h('div', { class: 'loading' }, 'Loading…'));
    try { await view(m); } catch (err) {
      if (token === renderToken) $app.replaceChildren(h('div', { class: 'notice' }, h('b', {}, 'Could not load this page. '), err.message));
    }
    if (token === renderToken) window.scrollTo(0, 0);
    return;
  }
  $app.replaceChildren(h('div', { class: 'notice' }, 'Page not found. ', h('a', { href: '#/' }, 'Go to the overview.')));
}
window.addEventListener('hashchange', route);

// theme toggle: follows the OS until the reader picks one
const themeBtn = document.getElementById('theme');
function applyTheme(t) {
  if (t) document.documentElement.setAttribute('data-theme', t); else document.documentElement.removeAttribute('data-theme');
  const dark = t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  themeBtn.textContent = dark ? 'Day edition' : 'Night edition';
}
let savedTheme = null;
try { savedTheme = localStorage.getItem('cs-theme'); } catch (_) { /* storage unavailable */ }
applyTheme(savedTheme);
themeBtn.addEventListener('click', () => {
  const dark = document.documentElement.getAttribute('data-theme') ? document.documentElement.getAttribute('data-theme') === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  const next = dark ? 'light' : 'dark';
  try { localStorage.setItem('cs-theme', next); } catch (_) { /* ignore */ }
  applyTheme(next);
  route();   // charts read colors at draw time
});
window.addEventListener('DOMContentLoaded', route);   // radar.js loads after this file
