// ensureTabs against SPEC.md's tab list, the manifest's web-app settings, and gen-ids.mjs keeping CHALLENGE_IDS,
// CHALLENGE_TRAILS and SEASON in Code.gs in step with content/challenges.json.

import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { BEGIN, CODE_PATH, compare, END, renderBlock, replaceBlock, TRAIL_CODES } from '../../apps-script/gen-ids.mjs';
import { loadCodeGs, plain } from './harness.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const SPEC = readFileSync(join(ROOT, 'SPEC.md'), 'utf8');
const CONTENT = JSON.parse(readFileSync(join(ROOT, 'content', 'challenges.json'), 'utf8'));

/** The column list SPEC.md gives a tab in its "Tabs:" paragraph, e.g. `Photos` (entry_id, n, file_id, received). */
function specColumns(tab) {
  const flat = SPEC.replace(/\s+/g, ' ');
  const found = flat.match(new RegExp(`\`${tab}\` \\(([^)]*)\\)`));
  assert.ok(found, `SPEC.md lists no columns for ${tab}`);
  return found[1].split(',').map((s) => s.trim());
}

test("ensureTabs creates SPEC.md's seven tabs, with the columns SPEC.md lists, header rows frozen", () => {
  const gs = loadCodeGs();
  const created = plain(gs.ctx.ensureTabs());
  assert.deepEqual(created, ['Volunteers', 'Entries', 'Photos', 'Summary', 'Drawing', 'Events', 'Demo']);
  for (const tab of ['Volunteers', 'Entries', 'Photos'])
    assert.deepEqual(gs.sheet(tab).header(), specColumns(tab), tab);
  assert.deepEqual(gs.sheet('Demo').header(), gs.sheet('Entries').header());
  assert.deepEqual(gs.sheet('Summary').header(), []);
  assert.deepEqual(gs.sheet('Drawing').header(), []);
  for (const tab of ['Volunteers', 'Entries', 'Photos', 'Events', 'Demo'])
    assert.equal(gs.sheet(tab).frozenRows, 1, tab);
  assert.ok(
    gs.book.log.every((l) => l.locked),
    'tabs are created holding the lock',
  );
});

test('ensureTabs run twice creates nothing the second time and writes no second header', () => {
  const gs = loadCodeGs();
  gs.ctx.ensureTabs();
  assert.deepEqual(plain(gs.ctx.ensureTabs()), []);
  assert.equal(gs.sheet('Entries').getLastRow(), 1);
});

test('ensureTabs gives a tab the organiser made by hand, still empty, its header row', () => {
  const gs = loadCodeGs();
  gs.book.insertSheet('Entries');
  assert.ok(!plain(gs.ctx.ensureTabs()).includes('Entries'));
  assert.deepEqual(gs.sheet('Entries').header(), specColumns('Entries'));
});

test('ensureTabs throws, rather than half-running, when the lock stays busy', () => {
  const gs = loadCodeGs();
  gs.lock.busy = true;
  assert.throws(() => gs.ctx.ensureTabs(), /held the lock/);
});

test('appsscript.json deploys on V8 as "Execute as me, Anyone", in New York time', () => {
  const manifest = JSON.parse(readFileSync(join(ROOT, 'apps-script', 'appsscript.json'), 'utf8'));
  assert.equal(manifest.runtimeVersion, 'V8');
  assert.equal(manifest.timeZone, 'America/New_York');
  assert.deepEqual(manifest.webapp, { executeAs: 'USER_DEPLOYING', access: 'ANYONE_ANONYMOUS' });
});

test("Code.gs's generated block is current with content/challenges.json (else: node apps-script/gen-ids.mjs)", () => {
  const { current, wanted } = compare();
  assert.ok(current === wanted, 'run node apps-script/gen-ids.mjs, then paste Code.gs into the editor again');
});

test("CHALLENGE_IDS holds every content id once, and SEASON is the content's season", () => {
  const gs = loadCodeGs();
  assert.deepEqual(plain(gs.run('CHALLENGE_IDS')), CONTENT.challenges.map((c) => c.id).sort());
  assert.deepEqual(plain(gs.run('SEASON')), CONTENT.season);
});

test('CHALLENGE_TRAILS gives every content challenge its content trail, and nothing else', () => {
  const gs = loadCodeGs();
  assert.deepEqual(
    plain(gs.run('CHALLENGE_TRAILS')),
    Object.fromEntries(CONTENT.challenges.map((c) => [c.id, c.trail])),
  );
});

test("gen-ids.mjs checks trails against the same six codes as Code.gs's TRAIL_CODES", () => {
  assert.deepEqual(plain(loadCodeGs().run('TRAIL_CODES')), TRAIL_CODES);
});

test("--check fails when a challenge's trail changes in challenges.json and Code.gs is not regenerated", () => {
  // compare() is what `node apps-script/gen-ids.mjs --check` runs; here it reads a changed copy of the content.
  const atHike = CONTENT.challenges.find((c) => c.trail === 'AT' && c.kind === 'hike');
  const changed = {
    ...CONTENT,
    challenges: CONTENT.challenges.map((c) => (c === atHike ? { ...c, trail: 'HT' } : c)),
  };
  const dir = mkdtempSync(join(tmpdir(), 'hike-it-forward-gen-ids-'));
  try {
    const contentPath = join(dir, 'challenges.json');
    writeFileSync(contentPath, JSON.stringify(changed));
    const { current, wanted } = compare(CODE_PATH, contentPath);
    assert.notEqual(current, wanted, `changing ${atHike.id} from AT to HT went unnoticed`);
    assert.ok(wanted.includes(`${atHike.id}: 'HT'`), `the regenerated block gives ${atHike.id} HT`);
    assert.ok(current.includes(`${atHike.id}: 'AT'`), `Code.gs on disk still gives ${atHike.id} AT`);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('renderBlock refuses content that breaks what Code.gs assumes', () => {
  const ok = {
    season: { opens: '2027-03-01', closes: '2027-10-01' },
    challenges: [{ id: 'H01', kind: 'hike', trail: 'AT' }],
  };
  assert.match(renderBlock(ok), /const CHALLENGE_IDS = \[\n {2}'H01',\n\];/);
  assert.match(renderBlock(ok), /const CHALLENGE_TRAILS = \{\n {2}H01: 'AT',\n\};/);
  const broken = [
    [{ ...ok, challenges: [{ id: 'H01', kind: 'work', trail: 'AT' }] }, /its letter says hike/],
    [{ ...ok, challenges: [{ id: 'W1', kind: 'work', trail: 'TC' }] }, /not H01 or W01 shaped/],
    [{ ...ok, challenges: [{ id: 'H01', kind: 'hike' }] }, /H01 has trail undefined/],
    [{ ...ok, challenges: [{ id: 'H01', kind: 'hike', trail: 'at' }] }, /H01 has trail "at"/],
    [{ ...ok, challenges: [{ id: 'H01', kind: 'hike', trail: 'SRT' }] }, /not one of AT LP HT ANY ALL TC/],
    [{ ...ok, challenges: [ok.challenges[0], ok.challenges[0]] }, /appears twice/],
    [{ ...ok, challenges: [] }, /no challenges/],
    [{ ...ok, season: { opens: '2027-10-01', closes: '2027-03-01' } }, /opens 2027-10-01 after/],
    [{ ...ok, season: { opens: 'March 1', closes: '2027-10-01' } }, /not YYYY-MM-DD/],
  ];
  for (const [content, message] of broken) assert.throws(() => renderBlock(content), message);
});

test('replaceBlock swaps only what lies between the markers, and refuses a file without them', () => {
  const code = `a\n${BEGIN}\nold\n${END}\nb\n`;
  assert.equal(replaceBlock(code, `${BEGIN}\nnew\n${END}`), `a\n${BEGIN}\nnew\n${END}\nb\n`);
  assert.throws(() => replaceBlock('no markers here', 'x'), /lacks the/);
});
