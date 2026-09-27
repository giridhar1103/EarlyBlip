'use strict';
/* EarlyBlip views: radar front page, technology pages, words board, lookup, method. Uses the chart kit in app.js. */

const CATEGORY = {
  language: 'Languages', library: 'Frameworks & libraries', database: 'Databases', infrastructure: 'Infrastructure',
  devtool: 'Developer tools', ai_model: 'AI models', ai_tool: 'AI tools', platform: 'Platforms & OS', hardware: 'Hardware',
  security: 'Security', standard: 'Standards & protocols', practice: 'Practices & ideas', company: 'Companies',
};
const CATEGORY_ONE = {
  language: 'language', library: 'library', database: 'database', infrastructure: 'infrastructure', devtool: 'developer tool',
  ai_model: 'AI model', ai_tool: 'AI tool', platform: 'platform', hardware: 'hardware', security: 'security',
  standard: 'standard', practice: 'practice', company: 'company',
};
const STATUS_WORD = { new: 'New', surging: 'Surging', rising: 'Rising', cooling: 'Cooling', steady: 'Steady', quiet: 'Quiet' };
const techHref = key => `#/t/${encodeURIComponent(key)}`;
const stampEl = status => h('span', { class: `stamp ${status}` }, STATUS_WORD[status] || status);
const times = g => g == null ? '–' : g >= 100 ? `${Math.round(g)}×` : g >= 10 ? `${g.toFixed(0)}×` : `${g.toFixed(1)}×`;
const longDate = iso => new Date(iso + (iso.length === 10 ? 'T00:00:00Z' : '')).toLocaleDateString('en-GB', { day: 'numeric', month: 'long' });
const pressLag = n => n == null ? 'no press yet' : n > 0 ? `press followed ${n} day${n === 1 ? '' : 's'} later`
  : n < 0 ? `press used the name ${-n} day${n === -1 ? '' : 's'} earlier` : 'press picked it up the same day';
const daysAgo = iso => Math.max(0, Math.round((Date.now() - new Date(iso + 'T00:00:00Z')) / 864e5));

/* A tide line: weekly rate as a filled ink line, the current week marked. */
function tideLine(weekly, w = 240, hgt = 42, color) {
  const vals = weekly.map(x => x.rate == null ? 0 : x.rate);
  const svg = s('svg', { viewBox: `0 0 ${w} ${hgt}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' });
  if (vals.length < 2) return svg;
  const hi = Math.max(...vals, 1e-6);
  const x = i => i * w / (vals.length - 1);
  const y = v => hgt - 2 - (hgt - 6) * v / hi;
  const line = vals.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const ink = color || css('--ink');
  svg.append(s('path', { d: `${line}L${w},${hgt}L0,${hgt}Z`, fill: ink, opacity: .08 }));
  svg.append(s('path', { d: line, fill: 'none', stroke: ink, 'stroke-width': 1.6, 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke' }));
  svg.append(s('circle', { cx: x(vals.length - 1) - 1.5, cy: y(vals[vals.length - 1]), r: 2.6, fill: ink }));
  return svg;
}

function secHead(no, title, aside) {
  return h('div', { class: 'sec-head' }, h('span', { class: 'no' }, `§${no}`), h('h2', {}, title), aside ? h('div', { class: 'aside' }, aside) : null);
}

function setDateline(issue) {
  const el = document.getElementById('dateline');
  if (!el) return;
  const today = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  el.replaceChildren(h('span', {}, `Vol. I · No. ${issue ? issue.number : '–'}`), h('span', {}, today),
    h('span', {}, issue && issue.updated ? `Figures updated ${ago(issue.updated)}` : 'Hacker News × GDELT'));
}

// ------------------------------------------------------------------ radar front page
async function radarView() {
  const d = await api('radar');
  issueCache = d.issue;
  setDateline(d.issue);
  const f = d.figures;
  const top = d.tide[0];
  const frag = [];
  frag.push(h('div', {},
    h('div', { class: 'kicker' }, 'The week in technology, as engineers talk about it'),
    h('h1', {}, top ? [top.key, h('span', { class: 'muted' }, ' leads the tide')] : 'The tide table'),
    h('p', { class: 'lede' },
      `Over the last seven days Hacker News carried `, h('b', {}, fmt(f.items_7d)), ` stories and comments. `,
      h('b', {}, fmt(f.new)), ` technologies appeared for the first time, `, h('b', {}, fmt(f.surging)), ` are surging and `,
      h('b', {}, fmt(f.rising)), ` rising, while `, h('b', {}, fmt(f.cooling)), ` are cooling off.`,
      top ? (top.base_rate ? [` The fastest mover, `, h('a', { href: techHref(top.key) }, h('mark', {}, top.key)), `, is running at `,
        h('b', {}, times(top.growth)), ` its usual rate.`]
        : [` The biggest arrival, `, h('a', { href: techHref(top.key) }, h('mark', {}, top.key)), `, went from no mentions at all to `,
        h('b', {}, fmt(top.mentions_7d)), ` this week.`]) : null)));
  frag.push(h('div', { class: 'strip section', style: 'margin-top:26px' },
    [['Technologies tracked', fmt(f.tracked), `from ${fmt(d.issue.days_observed)} days of discussion`],
     ['New this month', fmt(f.new), 'first mentioned after 30+ quiet days'],
     ['Surging', fmt(f.surging), 'sudden jump, 3× usual or more'],
     ['Rising', fmt(f.rising), 'steady climb above baseline'],
     ['Press headlines, 7 days', fmt(f.press_7d), 'technology news via GDELT']].map(([l, v, x]) =>
      h('div', {}, h('div', { class: 'l' }, l), h('div', { class: 'v' }, v), h('div', { class: 's' }, x)))));

  frag.push(h('div', { class: 'section' }, secHead(1, 'The tide table', 'Twelve biggest movers this week. The line is weekly mentions per 10,000 posts over the last three months.'),
    d.tide.length ? h('div', { class: 'tide' }, d.tide.map((t, i) => h('a', { class: 'cell', href: techHref(t.key) },
      h('div', { class: 'rank' }, String(i + 1).padStart(2, '0')), stampEl(t.status),
      h('div', { class: 'name' }, t.key), h('div', { class: 'cat' }, CATEGORY_ONE[t.category] || 'technology'),
      t.base_rate ? h('div', { class: 'fig' }, times(t.growth), h('small', {}, 'usual rate'))
        : h('div', { class: 'fig' }, fmt(t.mentions_7d), h('small', {}, 'mentions, no earlier ones')),
      tideLine(t.weekly, 240, 42, t.status === 'new' || t.status === 'surging' ? css('--stamp') : css('--ink')),
      h('div', { class: 'tiny', style: 'margin-top:6px' }, `${fmt(t.mentions_7d)} mentions · ${fmt(t.threads_7d)} threads`),
      t.headline ? h('div', { class: 'note', style: 'margin-top:8px;border:0;padding:0' }, t.headline) : null)))
      : h('div', { class: 'empty' }, 'The radar fills in once technologies are classified.')));

  const lex = d.words;
  const maxScore = Math.max(...lex.map(w => w.score), 1);
  frag.push(h('div', { class: 'section cols c2 ruled' },
    h('div', {}, secHead(2, 'New arrivals', 'Named for the first time after a month or more of silence.'),
      d.new.length ? d.new.map((t, i) => h('a', { class: 'entry', href: techHref(t.key) },
        h('span', { class: 'n' }, i + 1),
        h('div', {}, h('div', { class: 'nm' }, t.key, ' ', stampEl('new')),
          t.description ? h('div', { class: 'ds' }, t.description) : null,
          h('div', { class: 'meta' }, `first seen ${longDate(t.first_seen)} · ${fmt(t.mentions_28d)} mentions · `,
            t.press_first_seen ? pressLag(t.press_lag_days) : 'no press yet',
            t.press_name_collision ? ' · the name meant something else in older headlines' : '')),
        h('div', { class: 'right' }, h('div', { class: 'fig' }, `${daysAgo(t.first_seen)}d`), h('div', { class: 'tiny' }, 'old'))))
        : h('div', { class: 'empty' }, 'Nothing new this month.')),
    h('div', {}, secHead(3, 'Words of the week', 'Every phrase rising in Hacker News, sized by how far above its usual rate it is. Highlighted: never seen before this month.'),
      h('div', { class: 'lexicon' }, lex.map(w => {
        const size = 15 + 23 * Math.sqrt(w.score / maxScore);
        const word = w.status === 'new' ? h('mark', {}, w.key) : w.key;
        return h('a', { href: `#/lookup?q=${encodeURIComponent(w.key)}`, style: `font-size:${size.toFixed(1)}px;font-weight:${w.is_tech ? 600 : 400}`,
          title: `${times(w.growth)} usual rate · ${fmt(w.m7)} mentions this week` }, word, h('sup', {}, times(w.growth)));
      })),
      h('p', { class: 'note' }, 'Bold words are technologies; the rest are topics and phrases. Superscript: this week versus the word’s own usual rate.'))));

  frag.push(h('div', { class: 'section' }, secHead(4, 'The rising ledger', 'Everything moving up, ranked by the emerging score. Select a column to re-sort.'),
    risingLedger(d.rising)));

  frag.push(h('div', { class: 'section cols c2 ruled' },
    h('div', {}, secHead(5, 'Cooling off', 'Peaked in the last three months and now at half that level or less.'),
      d.cooling.length ? d.cooling.map((t, i) => h('a', { class: 'entry', href: techHref(t.key) },
        h('span', { class: 'n' }, i + 1),
        h('div', {}, h('div', { class: 'nm' }, t.key), t.description ? h('div', { class: 'ds' }, t.description) : null,
          h('div', { class: 'meta' }, `now ${pct((t.rate_7d || 0) / (t.peak_weekly_rate || 1))} of its recent peak`)),
        h('div', { class: 'right' }, sparkline(t.weekly.map(w => w.rate), css('--muted'), 90, 26)))) : h('div', { class: 'empty' }, 'Nothing is cooling right now.')),
    h('div', {}, secHead(6, 'Press crossover', 'Movers that mainstream technology news has also picked up.'),
      d.crossover.length ? d.crossover.map((t, i) => h('a', { class: 'entry', href: techHref(t.key) },
        h('span', { class: 'n' }, i + 1),
        h('div', {}, h('div', { class: 'nm' }, t.key),
          h('div', { class: 'meta' }, `${fmt(t.press_28d)} headlines in 28 days`, t.press_tone_28d != null ? ` · tone ${signed(t.press_tone_28d, 1)}` : '',
            t.press_lag_days != null ? ` · ${pressLag(t.press_lag_days)}` : '')),
        h('div', { class: 'right' }, h('div', { class: 'fig' }, fmt(t.mentions_7d)), h('div', { class: 'tiny' }, 'HN mentions')))) : h('div', { class: 'empty' }, 'No crossover yet.'))));

  const cats = Object.entries(d.categories).filter(([k]) => CATEGORY[k]).sort((a, b) => Object.keys(CATEGORY).indexOf(a[0]) - Object.keys(CATEGORY).indexOf(b[0]));
  frag.push(h('div', { class: 'section' }, secHead(7, 'By kind', 'The most discussed in each category over the last four weeks.'),
    h('div', { class: 'cols c3' }, cats.map(([cat, list]) => h('div', {},
      h('div', { class: 'kicker', style: 'border-bottom:1px solid var(--rule);padding-bottom:6px;margin-bottom:4px' }, CATEGORY[cat]),
      h('div', { class: 'pairs' }, list.map(t => h('a', { href: techHref(t.key) }, h('span', { class: 'nm' }, t.key, ' ',
        t.status === 'new' || t.status === 'surging' || t.status === 'rising' ? h('span', { class: 'tiny', style: 'color:var(--stamp)' }, '▲') : null),
        h('span', { class: 'v' }, `${fmt(t.mentions_28d)}`)))))))));
  $app.replaceChildren(...frag);
}

function risingLedger(rows) {
  let key = 'score', asc = false;
  const body = h('tbody'), head = h('thead');
  const cols = [
    { k: 'key', label: 'Technology', get: r => r.key.toLowerCase() },
    { k: 'status', label: 'Status', get: r => r.status },
    { k: 'growth', label: 'vs usual', num: 1, get: r => r.growth },
    { k: 'mentions_7d', label: 'Mentions 7d', num: 1, get: r => r.mentions_7d },
    { k: 'threads_7d', label: 'Threads 7d', num: 1, get: r => r.threads_7d },
    { k: 'frontpage_28d', label: 'Front page 28d', num: 1, get: r => r.frontpage_28d },
    { k: 'press_28d', label: 'Press 28d', num: 1, get: r => r.press_28d },
    { k: 'trend', label: '12 weeks', get: () => 0, nosort: 1 },
    { k: 'score', label: 'Score', num: 1, get: r => r.score },
  ];
  function draw() {
    head.replaceChildren(h('tr', {}, cols.map(c => h('th', { class: c.num ? 'num' : '', 'aria-sort': c.k === key ? (asc ? 'ascending' : 'descending') : null },
      c.nosort ? c.label : h('button', { type: 'button', onclick: () => { asc = key === c.k ? !asc : c.k === 'key'; key = c.k; draw(); } }, c.label)))));
    const col = cols.find(c => c.k === key);
    const sorted = [...rows].sort((a, b) => { const x = col.get(a), y = col.get(b); return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1); });
    body.replaceChildren(...sorted.map(r => h('tr', { tabindex: 0, onclick: () => { location.hash = techHref(r.key); }, onkeydown: e => { if (e.key === 'Enter') location.hash = techHref(r.key); } },
      h('td', {}, h('span', { class: 'nm' }, r.key), r.description ? h('span', { class: 'ds' }, r.description) : null),
      h('td', {}, stampEl(r.status)),
      h('td', { class: 'num' }, r.base_rate ? times(r.growth) : 'new'), h('td', { class: 'num' }, fmt(r.mentions_7d)), h('td', { class: 'num' }, fmt(r.threads_7d)),
      h('td', { class: 'num' }, fmt(r.frontpage_28d)), h('td', { class: 'num' }, fmt(r.press_28d)),
      h('td', {}, sparkline(r.weekly.map(w => w.rate), css('--ink'), 100, 26)), h('td', { class: 'num' }, r.score.toFixed(1)))));
  }
  draw();
  return rows.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'ledger' }, head, body)) : h('div', { class: 'empty' }, 'Nothing rising yet.');
}

// ------------------------------------------------------------------ technology page
let issueCache = null;
async function ensureDateline() {
  if (!issueCache) {
    try { issueCache = (await api('radar')).issue; } catch (_) { return; }
  }
  setDateline(issueCache);
}

async function techView(key) {
  ensureDateline();
  const t = await api('tech/' + encodeURIComponent(key));
  const tr = t.trend;
  const weekly = tr.weekly;
  const b = t.brief ? t.brief.brief : null;
  const evidence = t.brief ? t.brief.evidence : [];
  const jump = id => { const el = document.getElementById('ref-' + id); if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1600); } };
  const cite = id => h('button', { class: 'cite', type: 'button', onclick: () => jump(id) }, id);
  $app.replaceChildren(
    h('div', { class: 'tech-head' },
      h('div', {}, h('div', { class: 'kicker' }, h('a', { href: '#/' }, 'Radar'), ` / ${CATEGORY[t.category] || 'Technology'}`),
        h('h1', {}, t.key), t.description ? h('p', { class: 'desc' }, t.description) : null,
        t.aliases.length > 1 ? h('div', { class: 'aliases' }, 'Counted as: ', t.aliases.join(' · ')) : null),
      stampEl(t.status)),
    h('div', { class: 'strip', style: 'margin-top:22px;border-top:0' },
      [['Mentions, 7 days', fmt(tr.mentions_7d), `${fmt(tr.mentions_prev_7d)} the week before`],
       ['Versus usual', tr.base_rate ? times(tr.growth) : 'new', tr.base_rate ? `usual ${tr.base_rate} per 10k posts` : 'no earlier mentions to compare with'],
       ['Threads, 7 days', fmt(tr.threads_7d), `${fmt(tr.authors_7d)} distinct authors`],
       ['Front page, 28 days', fmt(tr.frontpage_28d), `${fmt(tr.points_28d)} points in total`],
       ['Press, 28 days', fmt(tr.press_28d), tr.press_tone_28d != null ? `average tone ${signed(tr.press_tone_28d, 1)}` : 'no headlines'],
       ['First seen', tr.first_seen ? longDate(tr.first_seen) : '–', tr.press_lag_days != null ? pressLag(tr.press_lag_days) : 'in six months observed']].map(([l, v, x]) =>
        h('div', {}, h('div', { class: 'l' }, l), h('div', { class: 'v', style: 'font-size:22px' }, v), h('div', { class: 's' }, x)))),
    h('div', { class: 'section cols c2-1' },
      h('div', {},
        b ? h('div', { class: 'brief-box' }, h('span', { class: 'tag' }, 'Why it moved'),
          h('h3', { style: 'margin-bottom:8px' }, b.headline), h('p', {}, b.answer),
          h('ul', { class: 'points' }, b.points.map(p => h('li', {}, p.text, ...p.cites.filter(c => c.startsWith('E')).map(cite),
            ...p.quotes.map(q => h('blockquote', { class: 'quote' }, `“${q.quote}”`))))),
          b.caveats && b.caveats.length ? h('p', { class: 'note' }, b.caveats.join(' ')) : null)
          : h('div', { class: 'notice' }, 'No written brief yet. Briefs are generated for the week’s top movers.'),
        h('div', { style: 'margin-top:28px' }, h('div', { class: 'legend' }, h('span', {}, h('span', { class: 'swatch', style: `background:${css('--dev')}` }), 'Hacker News mentions per 10,000 posts, weekly')),
          lineChart({ labels: weekly.map(w => w.week), series: [{ name: 'Per 10k posts', color: css('--dev'), values: weekly.map(w => w.rate) }], height: 190, format: v => v.toFixed(1) }),
          h('div', { class: 'legend', style: 'margin-top:14px' }, h('span', {}, h('span', { class: 'swatch box', style: `background:${css('--press')}` }), 'Press headlines per week (GDELT)')),
          barChart({ labels: weekly.map(w => w.week), series: [{ name: 'Headlines', color: css('--press'), values: weekly.map(w => w.press) }], height: 110 }),
          tableToggle(weekly, [{ label: 'Week of', get: r => dayYear(r.week) }, { label: 'Mentions', num: 1, get: r => fmt(r.mentions) },
            { label: 'Per 10k', num: 1, get: r => r.rate == null ? '–' : r.rate.toFixed(2) }, { label: 'Press', num: 1, get: r => fmt(r.press) }]))),
      h('div', {},
        h('div', { class: 'kicker', style: 'margin-bottom:6px' }, 'Talked about alongside'),
        t.related.length ? h('div', { class: 'pairs' }, t.related.map(r => h('a', { href: techHref(r.key) }, h('span', { class: 'nm' }, r.key),
          h('span', { class: 'v' }, `${fmt(r.items)} posts · ${r.lift.toFixed(1)}× chance`)))) : h('div', { class: 'empty' }, 'Not enough shared posts yet.'),
        t.first_story ? h('div', { style: 'margin-top:26px' }, h('div', { class: 'kicker', style: 'margin-bottom:6px' }, 'First sighting in the archive'),
          h('div', { class: 'thread' }, h('a', { href: `https://news.ycombinator.com/item?id=${t.first_story.id}`, target: '_blank', rel: 'noopener noreferrer' }, t.first_story.title),
            h('div', { class: 'meta' }, `${dayYear(t.first_story.created_at)} · ${fmt(t.first_story.points)} points`))) : null)),
    h('div', { class: 'section cols c2 ruled' },
      h('div', {}, secHead('a', 'On Hacker News', 'Top stories in the last 60 days.'),
        t.stories.length ? t.stories.map(st => h('div', { class: 'thread' },
          h('a', { href: `https://news.ycombinator.com/item?id=${st.id}`, target: '_blank', rel: 'noopener noreferrer' }, st.title),
          h('div', { class: 'meta' }, `${dayYear(st.created_at)} · ${fmt(st.points)} points · ${fmt(st.num_comments)} comments${st.domain ? ' · ' + st.domain : ''}`)))
          : h('div', { class: 'empty' }, 'No stories in the last 60 days; the talk is in comments.')),
      h('div', {}, secHead('b', 'In the press', 'Headlines from GDELT in the last 60 days.'),
        t.press.length ? t.press.map(p => h('div', { class: 'thread' },
          h('a', { href: p.url, target: '_blank', rel: 'noopener noreferrer' }, p.title),
          h('div', { class: 'meta' }, `${dayYear(p.published_at)} · ${p.domain || ''} · tone ${signed(p.tone, 1)}`)))
          : h('div', { class: 'empty' }, 'The press has not covered it.'))),
    evidence.length ? h('div', { class: 'section' }, secHead('c', 'Sources for the note above', 'Every quote was checked word for word against these.'),
      evidence.map(e => h('div', { class: 'ev', id: 'ref-' + e.id }, h('div', { class: 'meta' }, h('b', {}, e.id), e.source === 'hn' ? 'Hacker News' : e.domain || 'Press', ` · ${e.date}`,
        e.url ? h('a', { href: e.url, target: '_blank', rel: 'noopener noreferrer' }, 'open ↗') : null),
        e.thread ? h('div', { class: 'tiny' }, 'in: ', e.thread) : null, h('div', { class: 'body' }, e.text)))) : null);
}

// ------------------------------------------------------------------ words board
async function wordsView() {
  ensureDateline();
  const rows = await api('words');
  let filter = 'all';
  const box = h('div');
  const draw = () => {
    const list = rows.filter(r => filter === 'all' || (filter === 'tech' ? r.is_tech : filter === 'new' ? r.status === 'new' : r.is_tech !== true));
    const max = Math.max(...list.map(r => r.score), 1);
    box.replaceChildren(list.length ? h('div', { class: 'lexicon', style: 'margin-top:18px' }, list.map(w =>
      h('a', { href: `#/lookup?q=${encodeURIComponent(w.key)}`, style: `font-size:${(14 + 26 * Math.sqrt(w.score / max)).toFixed(1)}px;font-weight:${w.is_tech ? 600 : 400}`,
        title: `${times(w.growth)} usual · ${fmt(w.m7)} this week · first seen ${w.first_seen}` }, w.status === 'new' ? h('mark', {}, w.key) : w.key, h('sup', {}, times(w.growth)))))
      : h('div', { class: 'empty' }, 'Nothing in this view.'));
  };
  const seg = h('div', { class: 'seg' }, [['all', 'All words'], ['tech', 'Technologies'], ['other', 'Topics & phrases'], ['new', 'Brand new']].map(([k, l]) =>
    h('button', { type: 'button', 'aria-pressed': String(k === filter), onclick: e => { filter = k; seg.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === e.currentTarget))); draw(); } }, l)));
  draw();
  $app.replaceChildren(h('div', {}, h('div', { class: 'kicker' }, 'The lexicon'), h('h1', {}, 'Words engineers started using'),
    h('p', { class: 'lede' }, `${fmt(rows.length)} words and phrases whose use on Hacker News this week is well above their own usual rate. Size is the emerging score; highlighted words were never used before this month.`)),
    h('div', { class: 'section', style: 'margin-top:26px' }, h('div', { class: 'filters' }, seg), box));
}

// ------------------------------------------------------------------ lookup
async function lookupView(params) {
  ensureDateline();
  const input = h('input', { type: 'search', placeholder: 'Any word or technology, e.g. zig, htmx, gpt-6', value: params.get('q') || '', 'aria-label': 'Look up a term' });
  const out = h('div', { class: 'section' });
  async function run() {
    const q = input.value.trim();
    if (q.length < 2) return;
    history.replaceState(null, '', '#/lookup?q=' + encodeURIComponent(q));
    out.replaceChildren(h('div', { class: 'loading' }, 'Looking…'));
    const r = await api('lookup?q=' + encodeURIComponent(q));
    out.replaceChildren(
      r.techs.length ? h('div', {}, h('div', { class: 'kicker', style: 'margin-bottom:6px' }, 'Technologies'),
        r.techs.map(t => h('a', { class: 'entry', href: techHref(t.key) }, h('span', { class: 'n' }, '→'),
          h('div', {}, h('div', { class: 'nm' }, t.key, ' ', stampEl(t.status)), h('div', { class: 'meta' }, `${CATEGORY_ONE[t.category] || ''} · ${fmt(t.m28)} mentions in 28 days`)),
          h('span', {})))) : null,
      h('div', { style: 'margin-top:24px' }, h('div', { class: 'kicker', style: 'margin-bottom:6px' }, 'Words and phrases'),
        r.terms.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'ledger' }, h('thead', {}, h('tr', {}, ['Phrase', 'Status', 'Mentions 28d', 'vs usual', '26 weeks'].map((x, i) => h('th', { class: i > 1 && i < 4 ? 'num' : '' }, x)))),
          h('tbody', {}, r.terms.map(t => h('tr', { style: 'cursor:default' }, h('td', {}, h('span', { class: 'nm' }, t.key)), h('td', {}, stampEl(t.status)),
            h('td', { class: 'num' }, fmt(t.m28)), h('td', { class: 'num' }, times(t.growth)), h('td', {}, sparkline((t.weekly || []).map(w => w.rate), css('--ink'), 120, 26)))))))
          : h('div', { class: 'empty' }, 'Not in the vocabulary. Terms are counted once they recur in story titles or look like a technology name.')));
  }
  $app.replaceChildren(h('div', {}, h('div', { class: 'kicker' }, 'Lookup'), h('h1', {}, 'Is anyone talking about it?'),
    h('p', { class: 'lede' }, 'Search the vocabulary of about 84,000 phrases built from six months of Hacker News, with weekly counts back to March.')),
    h('form', { class: 'section search-bar', style: 'margin-top:24px', onsubmit: e => { e.preventDefault(); run(); } }, input, h('button', { class: 'btn', type: 'submit' }, 'Look up')),
    out);
  if (input.value) run();
}

// ------------------------------------------------------------------ method
async function methodView() {
  ensureDateline();
  let det = null;
  try { const ev = await api('evaluation'); det = ev.detector; } catch (_) { /* optional */ }
  const s = det && det.metrics && (det.metrics.tech || det.metrics.term);
  const para = (...x) => h('p', { style: 'max-width:760px' }, ...x);
  $app.replaceChildren(
    h('div', {}, h('div', { class: 'kicker' }, 'Method'), h('h1', {}, 'How the radar is made'),
      h('p', { class: 'lede' }, 'Nobody curates this list. Every technology on it earned its place by how often engineers started mentioning it, measured against its own history.')),
    h('div', { class: 'section cols c2 ruled' },
      h('div', {}, secHead(1, 'Collection'),
        para('Every Hacker News story and comment is collected hour by hour through the Algolia API, and every 15-minute file of GDELT’s global news graph is filtered to technology headlines. Six months were backfilled; new windows arrive continuously. Each window is a partition in a ledger with retries, backoff and leases. Raw files are deleted the moment their rows are committed.')),
      h('div', {}, secHead(2, 'Finding words nobody listed'),
        para('There is no hand-made list of technologies. Candidates are phrases that recur in story titles, names from Show HN posts, GitHub repository names, and tokens shaped like software (', h('code', {}, 'llama.cpp'), ', ', h('code', {}, 'gpt-6'), ', ', h('code', {}, 'DuckDB'), '). About 84,000 phrases are counted every day: stories, comments, distinct threads and authors, points, front-page appearances and press headlines.'))),
    h('div', { class: 'section cols c2 ruled' },
      h('div', {}, secHead(3, 'Measuring a rise'),
        para('Counts are divided by all posts that week, so a busy Monday is not a trend. Each phrase is compared with its own earlier rate: growth is this week against the rate before the last four weeks, with smoothing so tiny counts cannot explode; a Poisson z-score says how surprising the week is; breadth counts distinct threads so one long argument cannot carry a term.'),
        h('ul', { class: 'points', style: 'max-width:760px' },
          h('li', {}, h('b', {}, 'New'), ': first mentioned in the last 45 days after at least 30 days of observed silence.'),
          h('li', {}, h('b', {}, 'Surging'), ': at least 3× usual, z above 6, 15+ mentions this week.'),
          h('li', {}, h('b', {}, 'Rising'), ': at least 1.8× usual, z above 3, not decelerating.'),
          h('li', {}, h('b', {}, 'Cooling'), ': peaked in the last 12 weeks at 2× baseline or more, now at half the peak or less.'))),
      h('div', {}, secHead(4, 'Where the language models come in'),
        para('A phrase being popular does not make it a technology. The rising and high-volume phrases are sent in batches, with real example titles, to a small language model that decides whether each names a specific technology, gives it a category, its proper spelling and a one-line description. A second, larger model sees every name at once and merges aliases (Postgres and PostgreSQL). For the week’s movers, a model writes the “why it moved” note from the top stories, comments and headlines, and every quote in it is checked word for word against its source before it is published.'))),
    h('div', { class: 'section' }, secHead(5, 'Does it work?', 'Backtest on six months of history.'),
      s ? h('div', {}, para('For every week in the archive, the radar was rebuilt using only what was known that day, then checked against the following four weeks: did the flagged technology become a bigger, sustained topic? The table compares the emerging score with two naive rankings.'),
        h('div', { class: 'table-wrap' }, h('table', { class: 'ledger' }, h('thead', {}, h('tr', {}, ['Ranking', 'Precision @10', '@25', '@50', 'Breakouts caught (top 50)', 'Median days to peak'].map((x, i) => h('th', { class: i ? 'num' : '' }, x)))),
          h('tbody', {}, Object.entries(s.summary).map(([k, v]) => h('tr', { style: 'cursor:default' }, h('td', {}, h('span', { class: 'nm' }, k)),
            h('td', { class: 'num' }, pct(v['p@10'])), h('td', { class: 'num' }, pct(v['p@25'])), h('td', { class: 'num' }, pct(v['p@50'])),
            h('td', { class: 'num' }, pct(v['recall@50'])), h('td', { class: 'num' }, v.median_lead_days ?? '–')))))),
        h('p', { class: 'note' }, h('a', { href: '#/evaluation' }, 'Full evaluation'), ': the classifier check, the faithfulness of the notes, and a side investigation into sentiment.'))
        : h('div', { class: 'notice' }, 'The backtest runs after the technology list is built.')),
    h('div', { class: 'section' }, secHead(6, 'What it cannot tell you'),
      h('ul', { class: 'points', style: 'max-width:760px' },
        h('li', {}, 'Hacker News is a particular crowd. A rise here says engineers there are talking, not that the world is adopting.'),
        h('li', {}, '“New” means new in six months of observed data, not necessarily new to the world.'),
        h('li', {}, 'Names that are also ordinary words can be over-counted; the classifier and aliases reduce this but cannot remove it.'),
        h('li', {}, 'GDELT tone is a word-list score of the article text, not how readers felt.'))));
}
