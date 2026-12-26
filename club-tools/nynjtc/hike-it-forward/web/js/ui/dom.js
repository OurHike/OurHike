// A small element builder, so screens read as markup without a framework (SPEC.md: no framework, no build step).
//
//   h('a', {href: '#/map', class: 'btn'}, 'Back to the map')
//
// Attributes: `class`, `style` (string or object), `on<event>` handlers (onclick), `dataset`, booleans (true sets
// the attribute, false/null/undefined leaves it out), anything else as an attribute. Children: strings (always
// text, never parsed as HTML), nodes, arrays, and null/false (skipped).

import { iconUrl } from '../content.js';

/**
 * Every Phosphor icon the screens draw, beyond the trail-work icons challenges.json names. sw.js precaches these
 * when it installs (and app.js fetches them again once the worker controls the page), so an icon first needed with
 * no signal (the "No signal" bar's own icon, for one) is already on the phone. sw.js imports this list, so this
 * module must not touch `document` when it loads. tests/web/ui-words-icons.test.mjs checks the list against the code
 * and against web/icons/.
 */
export const UI_ICONS = [
  // tab bar (router.js TABS)
  'mountains', 'map-trifold', 'list-checks', 'axe', 'gift',
  // trail-work section headings (tiles.js SECTION_ICONS)
  'signpost', 'hard-hat', 'house-line', 'plant', 'users-three', 'book-open',
  // everything else the screens use
  'arrow-up-right', 'boot', 'calendar-dots', 'camera-plus', 'caret-left', 'check-fat', 'clipboard-text', 'clock',
  'crosshair', 'crown', 'device-mobile', 'dots-three-vertical', 'download-simple', 'export', 'file-arrow-down', 'flag',
  'fork-knife', 'headphones', 'info', 'map-pin', 'minus-circle', 'pause', 'play', 'plus-circle', 'sparkle', 'warning',
  'wifi-slash', 'x-circle',
];

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs ?? {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = Array.isArray(v) ? v.filter(Boolean).join(' ') : v;
    else if (k === 'style' && typeof v === 'object') {
      for (const [p, val] of Object.entries(v)) {
        if (val !== null && val !== undefined) el.style.setProperty(p, String(val));
      }
    } else if (k === 'dataset') Object.assign(el.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'value' && 'value' in el) el.value = v;
    else if (k === 'checked' || k === 'disabled' || k === 'selected') el[k] = Boolean(v);
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/**
 * A Phosphor fill icon from web/icons/, painted in the text colour with a CSS mask (so one SVG file serves every
 * colour). Decorative: hidden from screen readers; the text beside it says what it means.
 */
export function icon(name, { size = null, cls = '' } = {}) {
  const url = `url("${iconUrl(name)}")`;
  return h('span', {
    class: ['ic', cls],
    'aria-hidden': 'true',
    style: { '-webkit-mask-image': url, 'mask-image': url, ...(size ? { width: `${size}px`, height: `${size}px` } : {}) },
  });
}

/** Text only a screen reader reads. */
export function srOnly(text) {
  return h('span', { class: 'sr-only' }, text);
}

/** A link that leaves the app: a new tab, never framed, and it says so to a screen reader. */
export function outLink(hrefValue, text, attrs = {}) {
  return h(
    'a',
    { href: hrefValue, target: '_blank', rel: 'noopener', ...attrs, class: ['out', attrs.class] },
    text,
    ' ',
    icon('arrow-up-right', { cls: 'ic-out' }),
    srOnly(' (opens in a new tab)'),
  );
}
