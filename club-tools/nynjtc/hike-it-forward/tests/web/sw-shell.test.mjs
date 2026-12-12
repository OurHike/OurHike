// sw.js precaches the app by name. A screen module missing from that list still gets cached when the page reports
// what it loaded (offline.js reportLoadedFiles), but only if the page lives long enough to report; this keeps the
// list and the files on disk in step so the precache alone is enough.
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';

const WEB = fileURLToPath(new URL('../../web/', import.meta.url));

function jsFiles(dir, prefix) {
  return readdirSync(`${WEB}${dir}`, { withFileTypes: true }).flatMap((d) =>
    d.isDirectory() ? jsFiles(`${dir}${d.name}/`, `${prefix}${d.name}/`) : d.name.endsWith('.js') ? [`${prefix}${d.name}`] : [],
  );
}

describe('sw.js shell list', () => {
  const sw = readFileSync(`${WEB}sw.js`, 'utf8');
  const shell = new Set([...sw.matchAll(/'\.\/([^']*)'/g)].map((m) => m[1]));

  it('names every module under web/js/, the stylesheet and the page', () => {
    const wanted = [...jsFiles('js/', 'js/'), 'styles.css', 'index.html', 'config.js'];
    assert.deepEqual(wanted.filter((f) => !shell.has(f)), []);
  });

  it('names no file that does not exist (data/ and content/ are made at deploy, so they are left out of this check)', () => {
    const onDisk = new Set([...jsFiles('js/', 'js/'), ...readdirSync(WEB)]);
    const missing = [...shell].filter((f) => f && !f.startsWith('data/') && !f.startsWith('content/') && !f.startsWith('icons/') && !onDisk.has(f));
    assert.deepEqual(missing, []);
  });
});

describe('sw.js icons', () => {
  const sw = readFileSync(`${WEB}sw.js`, 'utf8');

  it('precaches the UI icons at install, from the same list the screens use (review 2026-12-11: blank offline)', () => {
    assert.match(sw, /import \{ UI_ICONS \} from '\.\/js\/ui\/dom\.js';/);
    assert.match(sw, /\.\.\.UI_ICONS/);
  });

  it('can load ui/dom.js where there is no document, as a service worker does', async () => {
    const dom = await import('../../web/js/ui/dom.js');
    assert.ok(dom.UI_ICONS.length > 20);
  });
});
