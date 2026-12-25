// The Camping rules page's strip and table (a Streamlit components-v2 component; app.py mounts it).
// data = {strip: {segments: [[from, to, category]], ticks: [[label, mile]], hi: number, picked: [[from, to]]},
//         rows: [...], empty: string}
// Each row: {key, miles, miles_sub, sections: [[from, to]], state, area, where, rule, changed, words, picked}
//   rule: 'prohibited' | 'allowed_with_conditions' | 'unknown'; changed: ATC reworded the row since it was placed
// Events back to Python: "pick" = row key (show its stretches on the strip). Reviewing the rows is done outside the
// app, on the CSV the page downloads (the maintainer, 2026-12-10), so nothing here edits a rule.
//
// ATC's words and the area names are ATC's text, so every piece of text goes in with textContent, never innerHTML.

const LABEL = { prohibited: '🚫 No dispersed camping', allowed_with_conditions: '🟠 Allowed with conditions',
  unknown: '❔ Rule not confirmed' };
const COLOR = { prohibited: '#B4471C', allowed_with_conditions: '#2F7D57', unknown: '#8C958F' };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function strip(s) {
  // the whole trail as one bar, coloured by the rule that wins at each mile; the picked row's stretches outlined
  const box = el('div', 'stripbox');
  const bar = el('div', 'strip');
  const pct = (m) => (100 * m / s.hi).toFixed(3) + '%';
  for (const [a, b, cat] of s.segments || []) {
    const d = el('div', 'seg');
    d.style.left = pct(a);
    d.style.width = pct(Math.max(b - a, s.hi / 2000));
    d.style.background = COLOR[cat] || COLOR.unknown;
    bar.appendChild(d);
  }
  for (const [a, b] of s.picked || []) {
    const o = el('div', 'pick');
    o.style.left = pct(a);
    o.style.width = pct(Math.max(b - a, s.hi / 400));
    bar.appendChild(o);
  }
  box.appendChild(bar);
  const ticks = el('div', 'ticks');
  let last = -1e9, low = false;
  for (const [label, m] of s.ticks || []) {
    // a state that starts within 3% of the trail of the one before (MD and PA) drops to a second line
    low = (m - last) / s.hi < 0.03 ? !low : false;
    last = m;
    const t = el('span', low ? 'low' : null, label);
    t.style.left = pct(m);
    ticks.appendChild(t);
  }
  box.appendChild(ticks);
  const key = el('div', 'key');
  for (const cat of ['prohibited', 'allowed_with_conditions', 'unknown']) {
    const k = el('span', 'k');
    const sw = el('i');
    sw.style.background = COLOR[cat];
    k.append(sw, document.createTextNode(LABEL[cat].slice(2)));
    key.appendChild(k);
  }
  key.appendChild(el('span', 'k hint', 'Click a row to outline where it applies'));
  box.appendChild(key);
  return box;
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector('.rules');
  // Picking a row reruns the app, which draws this table again from nothing and would drop keyboard focus to the top
  // of the page; the row that had focus (named by its data-k) gets it back at the end. As in review_table/table.js,
  // the focused element is the shadow root's activeElement, not the document's.
  const active = root.getRootNode().activeElement;
  const keep = active && root.contains(active) ? active.dataset.k : null;
  root.replaceChildren();
  if (data && data.strip) root.appendChild(strip(data.strip));
  const rows = (data && data.rows) || [];
  const card = el('div', 'card');
  if (!rows.length) {
    card.appendChild(el('div', 'empty', (data && data.empty) || 'No rows.'));
    root.appendChild(card);
    return;
  }
  const table = el('table');
  // at 1280 wide with the 300px sidebar the table gets about 850px: the area and ATC's words share what the
  // fixed columns leave, the area a little more since it carries where the row applies
  const widths = ['104px', '64px', '32%', '204px', ''];
  const cg = el('colgroup');
  for (const w of widths) {
    const c = el('col');
    if (w) c.style.width = w;
    cg.appendChild(c);
  }
  table.appendChild(cg);
  const head = el('tr');
  for (const h of ['OurHike miles', 'State', 'Area · where it applies', 'Rule', "ATC's words"]) head.appendChild(el('th', null, h));
  const thead = el('thead');
  thead.appendChild(head);
  table.appendChild(thead);
  const body = el('tbody');

  for (const r of rows) {
    const tr = el('tr', r.picked ? 'picked' : '');
    tr.tabIndex = 0;
    tr.dataset.k = 'row:' + r.key;
    tr.addEventListener('click', (e) => {
      setTriggerValue('pick', r.key);
    });
    tr.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setTriggerValue('pick', r.key);
      }
    });

    const mi = el('td', 'mi' + (r.sections && r.sections.length ? '' : ' none'), r.miles);
    if (r.miles_sub) mi.appendChild(el('div', 'sub', r.miles_sub));
    tr.appendChild(mi);
    tr.appendChild(el('td', null, r.state));

    const area = el('td');
    area.appendChild(el('div', 'area', r.area));
    area.appendChild(el('div', 'sub where' + (r.picked ? ' open' : ''), r.where));
    if (r.picked && r.sections && r.sections.length > 1) {
      const list = el('div', 'sections');
      list.appendChild(el('div', 'sub', `${r.sections.length} separate stretches:`));
      const ul = el('ul');
      for (const [a, b] of r.sections) ul.appendChild(el('li', null, `${a.toFixed(1)} – ${b.toFixed(1)}`));
      list.appendChild(ul);
      area.appendChild(list);
    }
    tr.appendChild(area);

    const ruleTd = el('td');
    ruleTd.appendChild(el('span', `chip rule-${r.rule}`, LABEL[r.rule] || LABEL.unknown));
    if (r.changed) ruleTd.appendChild(el('div', 'st warn', "ATC reworded this row since it was placed, so it counts as 'Rule not confirmed'"));
    tr.appendChild(ruleTd);

    const words = el('td', 'words' + (r.picked ? ' open' : ''));
    words.appendChild(el('div', 'q', r.words || "ATC's words not loaded (the page could not be read)."));
    tr.appendChild(words);

    body.appendChild(tr);
  }
  table.appendChild(body);
  card.appendChild(table);
  root.appendChild(card);
  if (keep) {
    const again = root.querySelector(`[data-k="${CSS.escape(keep)}"]`);
    if (again) again.focus({ preventScroll: true });
  }
}
