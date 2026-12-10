// The "How it works" page (how_it_works/page.html is the page; app.py mounts it as a components-v2 component).
// data = {numbers: {cite, near, win, poor, good}: the code's own constants, so the page says what the code does;
//         funnel: null, or {file, total, camping, flagged, look, outcomes: [[label, group, count]]} for the export
//         loaded on step 1 (counts only)}
// Every value goes in with textContent, never innerHTML.

const COLOR = { Flagged: '#C8783A', 'Needs a look': '#6E95C4', 'Not flagged': '#8FA699' };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

export default function ({ parentElement, data }) {
  const root = parentElement;
  const n = (data && data.numbers) || {};
  const put = (sel, v) => { if (v !== undefined && v !== null) root.querySelectorAll(sel).forEach((e) => { e.textContent = String(v); }); };
  put('.v-cite', n.cite);
  put('.v-near', n.near);
  put('.v-win', n.win);
  put('.v-poor', n.poor);
  put('.v-good', n.good);
  if (n.win !== undefined) put('.v-csi', `user-created, within ${n.win} mi`);

  const f = data && data.funnel;
  const box = root.querySelector('.funnel');
  if (!box) return;
  const empty = root.querySelector('.fn-empty');
  if (empty) empty.hidden = !!f;
  if (!f) { box.hidden = true; return; }
  box.hidden = false;
  root.querySelector('.fn-file').textContent = f.file;
  const steps = root.querySelector('.fn-steps');
  steps.replaceChildren();
  const fmt = (x) => Number(x).toLocaleString('en-US');
  [[f.total, 'comments'], [f.camping, 'about camping'], [f.flagged, 'flagged'], [f.look, 'need a look']].forEach(([v, l], i) => {
    if (i) steps.appendChild(el('span', 'fn-arrow', i === 3 ? '·' : '→'));  // flagged and need a look are side by side
    steps.appendChild(el('span', 'fn-n', fmt(v)));
    steps.appendChild(el('span', 'fn-l', l));
  });
  const bars = root.querySelector('.fn-bars');
  bars.replaceChildren();
  const max = Math.max(1, ...f.outcomes.map((o) => o[2]));
  for (const [label, group, count] of f.outcomes) {
    const row = el('div', 'fn-row');
    row.appendChild(el('div', 'fn-name', label));
    const track = el('div', 'fn-track');
    const bar = el('div', 'fn-bar');
    bar.style.width = `${Math.max(1.5, 100 * count / max)}%`;
    bar.style.background = COLOR[group] || COLOR['Not flagged'];
    track.appendChild(bar);
    row.appendChild(track);
    row.appendChild(el('div', 'fn-count', fmt(count)));
    bars.appendChild(row);
  }
}
