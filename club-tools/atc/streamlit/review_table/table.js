// Step 3's review table (a Streamlit components-v2 component; app.py mounts it).
// data = {rows: [...], hl: bool, page: int, pages: int, total: int, first: int, sort: {key, dir} | null}
// Each row: {id, stealth, fixed, note, text, spans: [[start, end]], date, mile, wp, sub, csi, rule, rule_kind, unit, why,
// conf}
// Events back to Python: "toggle" = {id, value} when a box is ticked or unticked, "page" = the page asked for,
// "sort" = {key: 'mile' | 'date', dir: 'asc' | 'desc'} when a sort button is clicked. Python sorts and pages: the
// table only ever holds one page, so a sort done here would order 50 rows of thousands.
//
// Comments are other people's words, so every piece of text goes in with textContent, never innerHTML.

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function marked(text, spans, hl) {
  // the comment as text nodes, with <mark> around each place the rules matched. The spans are Python's
  // (classifier.highlight_spans), which count code points; a JS string counts UTF-16 units, where an emoji outside
  // the Basic Multilingual Plane takes two, so slicing the string would move every mark after one a unit left (3 of
  // the sample export's 628 highlighted comments, measured 2026-12-10). Array.from splits by code point, as Python
  // does.
  const cp = Array.from(text);
  const part = (a, b) => cp.slice(a, b).join('');
  const f = document.createDocumentFragment();
  let last = 0;
  for (const [a, b] of hl ? spans || [] : []) {
    if (a > last) f.appendChild(document.createTextNode(part(last, a)));
    f.appendChild(el('mark', null, part(a, b)));
    last = b;
  }
  f.appendChild(document.createTextNode(part(last)));
  return f;
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector('.rt');
  // A tick, a sort or a page change reruns the app, which draws this table again from nothing and would drop
  // keyboard focus to the top of the page. Every control that takes focus carries a data-k naming it, and the one
  // that had focus gets it back at the end. The root sits in the component's shadow root (Streamlit isolates its
  // styles there), so the focused element is the shadow root's activeElement, not the document's.
  const active = root.getRootNode().activeElement;
  const keep = active && root.contains(active) ? active.dataset.k : null;
  root.replaceChildren();
  const rows = (data && data.rows) || [];
  const hl = !data || data.hl !== false;

  const tip = el('div', 'tip');
  tip.hidden = true;
  const showTip = (q, r) => {
    tip.replaceChildren(marked(r.text, r.spans, hl));
    tip.hidden = false;
    const b = q.getBoundingClientRect();
    const below = b.bottom + 8 + tip.offsetHeight < window.innerHeight;
    tip.style.left = Math.max(8, Math.min(b.left, window.innerWidth - tip.offsetWidth - 8)) + 'px';
    tip.style.top = (below ? b.bottom + 8 : Math.max(8, b.top - tip.offsetHeight - 8)) + 'px';
  };
  const hideTip = () => { tip.hidden = true; };

  const card = el('div', 'card');
  if (!rows.length) {
    card.appendChild(el('div', 'empty', (data && data.empty) || 'Nothing here.'));
    root.appendChild(card);
    return;
  }
  const table = el('table');
  // 72px holds "MILE ▲" and "1528.5"; the comment takes what the fixed columns leave (about 258px at 1280 wide with
  // the 300px sidebar, measured 2026-12-10)
  const widths = ['88px', '72px', '', '204px', '148px', '110px'];
  const cg = el('colgroup');
  for (const w of widths) { const c = el('col'); if (w) c.style.width = w; cg.appendChild(c); }
  table.appendChild(cg);
  const head = el('tr');
  // Two sorts, one at a time: by trail mile (its own column) and by date (printed under each comment, so its button
  // sits at the right of the Comment header). ▲ low to high or oldest first, ▼ the reverse, ↕ not sorted by this.
  // A first click sorts miles low to high and dates newest first; a second click on the same button flips it.
  const sort = data.sort || null;
  const sortButton = (th, key, label, firstDir, title) => {
    const on = !!sort && sort.key === key;
    // aria-sort says a column is ordered by its own cells. That is true of Mile; the date's button sits in the
    // Comment header, and the comments are not in order of their text, so the date's state goes on its button.
    if (on && key === 'mile') th.setAttribute('aria-sort', sort.dir === 'asc' ? 'ascending' : 'descending');
    const btn = el('button', 'sort' + (on ? ' on' : ''), label + ' ');
    btn.dataset.k = 'sort:' + key;
    if (key === 'date') {
      btn.setAttribute('aria-label', on ? `Date, sorted ${sort.dir === 'asc' ? 'oldest' : 'newest'} first`
        : 'Sort by date');
    }
    btn.appendChild(el('span', 'arrow', on ? (sort.dir === 'asc' ? '▲' : '▼') : '↕'));
    btn.title = title;
    btn.addEventListener('click', () =>
      setTriggerValue('sort', { key, dir: on ? (sort.dir === 'asc' ? 'desc' : 'asc') : firstDir }));
    return btn;
  };
  for (const h of ['Stealth?', 'Mile', 'Comment', 'Waypoint and camping rule', 'Why flagged', 'Confidence']) {
    const th = el('th');
    if (h === 'Mile') {
      th.appendChild(sortButton(th, 'mile', 'Mile', 'asc', 'Sort the whole tab by trail mile'));
    } else if (h === 'Comment') {
      const split = el('div', 'split');
      split.append(el('span', null, h), sortButton(th, 'date', 'Date', 'desc', 'Sort the whole tab by the date written'));
      th.appendChild(split);
    } else {
      th.textContent = h;
    }
    head.appendChild(th);
  }
  table.appendChild(el('thead')).appendChild(head);
  const body = el('tbody');

  for (const r of rows) {
    const tr = el('tr', r.fixed ? 'fixed' : '');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = !!r.stealth;
    box.dataset.k = 'box:' + r.id;
    // which comment the box is for, so a screen reader moving down the column hears 50 different boxes
    box.setAttribute('aria-label', `Stealth site, ${r.mile ? 'mile ' + r.mile : 'no trail mile'}, ${r.wp}`);
    box.addEventListener('change', () => setTriggerValue('toggle', { id: r.id, value: box.checked }));
    tr.appendChild(el('td')).appendChild(box);
    // a comment with no trail mile shows a dash: the rule chip beside it says "No trail mile"
    tr.appendChild(el('td', r.mile ? 'mile' : 'mile none', r.mile || '–'));

    const c = el('td');
    const q = el('div', 'quote');
    q.tabIndex = 0;
    q.dataset.k = 'q:' + r.id;
    // opens in place on a click, or on Enter or Space from the keyboard, like the button it is announced as
    q.setAttribute('role', 'button');
    q.setAttribute('aria-expanded', 'false');
    q.appendChild(marked(r.text, r.spans, hl));
    q.addEventListener('mouseenter', () => { if (!q.classList.contains('open')) showTip(q, r); });
    q.addEventListener('mouseleave', hideTip);
    q.addEventListener('focus', () => showTip(q, r));
    q.addEventListener('blur', hideTip);
    const openClose = () => { q.setAttribute('aria-expanded', String(q.classList.toggle('open'))); hideTip(); };
    q.addEventListener('click', openClose);
    q.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openClose();
      }
    });
    c.appendChild(q);
    if (r.date) c.appendChild(el('div', 'sub', r.date));
    if (r.note) c.appendChild(el('div', 'note', r.note));
    tr.appendChild(c);

    // the waypoint, then the rule of the land the comment places itself on (the wireframe keeps it off the table;
    // it sits here, under the waypoint, rather than in a column of its own that would squeeze the comment)
    const w = el('td');
    w.appendChild(el('div', null, r.wp));
    if (r.sub) w.appendChild(el('div', 'sub', r.sub));
    if (r.csi) {
      // the nearest ATC Campsite Sustainability Index site: "near", never "is" (csi.py says why)
      const line = el('div', `csi csi-${r.csi.band}`);
      if (r.csi.score) line.appendChild(el('span', 'sc', r.csi.score));
      line.appendChild(document.createTextNode(r.csi.text));
      w.appendChild(line);
    }
    if (r.rule) w.appendChild(el('span', 'chip rule rule-' + (r.rule_kind || 'unknown'), r.rule));
    if (r.unit) w.appendChild(el('div', 'sub', r.unit));
    tr.appendChild(w);

    const why = el('td');
    if (r.why) why.appendChild(el('span', 'chip', r.why));
    tr.appendChild(why);
    tr.appendChild(el('td', 'conf-' + (r.conf || 'none'), r.conf || ''));
    body.appendChild(tr);
  }
  table.appendChild(body);
  card.appendChild(table);

  const foot = el('div', 'foot');
  const first = data.first || 1;
  foot.appendChild(el('span', null, `Showing ${first.toLocaleString()}–${(first + rows.length - 1).toLocaleString()} of ` +
    `${(data.total || rows.length).toLocaleString()}`));
  if ((data.pages || 1) > 1) {
    const pg = el('div', 'pager');
    const prev = el('button', null, '← Previous');
    const next = el('button', null, 'Next →');
    prev.dataset.k = 'prev';
    next.dataset.k = 'next';
    prev.disabled = data.page <= 1;
    next.disabled = data.page >= data.pages;
    prev.addEventListener('click', () => setTriggerValue('page', data.page - 1));
    next.addEventListener('click', () => setTriggerValue('page', data.page + 1));
    pg.append(prev, el('span', null, `Page ${data.page} of ${data.pages}`), next);
    foot.appendChild(pg);
  }
  foot.appendChild(el('span', null, hl ? 'Highlighted words are what the rules matched' : ''));
  card.appendChild(foot);
  root.append(card, tip);
  if (keep) {
    let again = root.querySelector(`[data-k="${CSS.escape(keep)}"]`);
    // Next is disabled on the last page and Previous on the first: the reader who paged there lands on the other
    if (again && again.disabled && (keep === 'prev' || keep === 'next')) {
      again = root.querySelector(`[data-k="${keep === 'next' ? 'prev' : 'next'}"]`);
    }
    if (again && !again.disabled) again.focus({ preventScroll: true });
  }
}
