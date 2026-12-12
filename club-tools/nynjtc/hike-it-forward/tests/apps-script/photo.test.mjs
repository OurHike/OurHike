// POST a=photo: the Drive write outside the lock, SPEC.md's file name rule, the Photos row, duplicates, and the
// refusals that keep the open endpoint from storing anything but a volunteer's JPEG.

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { entry, FOLDER_ID, JPEG_B64, loadCodeGs, OTHER_VID, sign, VID } from './harness.mjs';

const ENTRY_ID = '3f2a9c1e-7b4d-4e8a-9c0f-1a2b3c4d5e6f';

function logged(options) {
  const gs = loadCodeGs(options);
  const answer = gs.post({ a: 'log', vid: VID, sig: sign(VID), entry: entry({ challenge_id: 'H44', photo_count: 2 }) });
  assert.equal(answer.ok, true);
  gs.book.log.length = 0;
  return gs;
}

/** POST a=photo as `vid`, signed; with vid null the body carries no vid or sig, as in demo mode. */
function photo(gs, fields = {}, vid = VID) {
  return gs.post({
    a: 'photo',
    ...(vid === null ? {} : { vid, sig: sign(vid) }),
    entry_id: ENTRY_ID,
    n: 1,
    mime: 'image/jpeg',
    data_b64: JPEG_B64,
    ...fields,
  });
}

test('a photo is saved to the folder as <challenge_id>_<entry_id>_<n>.jpg, and Photos gets its Drive id', () => {
  const gs = logged({ now: '2027-05-03T10:00:00Z' });
  assert.deepEqual(photo(gs, { n: 2 }), { ok: true, duplicate: false, file_id: 'drive-file-1' });
  const [file] = gs.drive.folders[FOLDER_ID];
  assert.equal(file.name, `H44_${ENTRY_ID}_2.jpg`);
  assert.equal(file.mime, 'image/jpeg');
  assert.deepEqual(Buffer.from(file.bytes.map((b) => b & 0xff)), Buffer.from(JPEG_B64, 'base64'));
  const photos = gs.sheet('Photos');
  assert.deepEqual(photos.header(), ['entry_id', 'n', 'file_id', 'received']);
  const [row] = photos.body();
  assert.deepEqual(row.slice(0, 3), [ENTRY_ID, 2, 'drive-file-1']);
  assert.equal(row[3].toISOString(), '2027-05-03T10:00:00.000Z');
});

test('the Drive write happens outside the lock and the Photos row inside it', () => {
  const gs = logged();
  photo(gs);
  assert.deepEqual(gs.drive.writes, [{ name: `H44_${ENTRY_ID}_1.jpg`, locked: false }]);
  const appends = gs.book.log.filter((l) => l.op === 'appendRow');
  assert.ok(appends.length > 0 && appends.every((l) => l.locked), JSON.stringify(appends));
});

test('the same photo sent again answers with the first file id and writes nothing new', () => {
  const gs = logged();
  photo(gs);
  assert.deepEqual(photo(gs), { ok: true, duplicate: true, file_id: 'drive-file-1' });
  assert.equal(gs.drive.writes.length, 1);
  assert.equal(gs.sheet('Photos').body().length, 1);
});

test('a canvas data URL is accepted as well as bare base64', () => {
  const gs = logged();
  assert.equal(photo(gs, { data_b64: `data:image/jpeg;base64,${JPEG_B64}` }).ok, true);
});

test('a photo whose entry has not arrived yet is told to come back later, and nothing is saved', () => {
  const gs = loadCodeGs();
  assert.deepEqual(photo(gs), { ok: false, error: 'unknown_entry', retry: true });
  assert.equal(gs.drive.writes.length, 0);
});

test("a photo for another volunteer's entry gets the same answer and is not saved", () => {
  const gs = logged();
  assert.deepEqual(photo(gs, {}, OTHER_VID), { ok: false, error: 'unknown_entry', retry: true });
  assert.equal(gs.drive.writes.length, 0);
});

test("a demo photo is answered ok but never stored in the organiser's Drive", () => {
  const gs = loadCodeGs();
  gs.post({ a: 'log', entry: entry() });
  assert.deepEqual(photo(gs, {}, null), { ok: true, demo: true, file_id: '' });
  assert.equal(gs.drive.writes.length, 0);
  assert.equal(gs.sheet('Photos'), null);
});

test('a photo that is not a numbered JPEG of a sane size is refused, and nothing reaches Drive', () => {
  const gs = logged();
  const cases = [
    [{ mime: 'image/png' }, 'bad_mime'],
    [{ n: 0 }, 'bad_photo_number'],
    [{ n: 4 }, 'bad_photo_number'],
    [{ n: 1.5 }, 'bad_photo_number'],
    [{ entry_id: 'x/../y' }, 'bad_entry_id'],
    [{ data_b64: '' }, 'bad_photo_data'],
    [{ data_b64: 'not base64!' }, 'bad_photo_data'],
    [{ data_b64: Buffer.from('GIF89a, not a jpeg').toString('base64') }, 'bad_photo_data'],
    [{ data_b64: 'A'.repeat(2_000_004) }, 'photo_too_large'],
  ];
  for (const [fields, error] of cases) {
    assert.deepEqual(photo(gs, fields), { ok: false, error, retry: false }, JSON.stringify(fields).slice(0, 80));
  }
  assert.equal(gs.drive.writes.length, 0);
});

test('a photo with a bad signature is refused before anything is read or written', () => {
  const gs = logged();
  const answer = gs.post({ a: 'photo', vid: VID, sig: sign(OTHER_VID), entry_id: ENTRY_ID, n: 1, mime: 'image/jpeg' });
  assert.deepEqual(answer, { ok: false, error: 'bad_signature', retry: false });
  assert.equal(gs.drive.writes.length, 0);
});

test('without PHOTO_FOLDER_ID the photo waits on the phone: not_configured, retry', () => {
  const gs = logged({ props: { PHOTO_FOLDER_ID: undefined } });
  assert.deepEqual(photo(gs), { ok: false, error: 'not_configured', retry: true });
});

test('when the lock is busy after the Drive write, the file is thrown away so a retry leaves no orphan', () => {
  const gs = logged();
  gs.lock.busy = true;
  assert.deepEqual(photo(gs), { ok: false, error: 'busy', retry: true });
  assert.equal(gs.drive.folders[FOLDER_ID][0].trashed, true);
});

test('of two copies of one photo racing, the second to the lock answers the first file id and trashes its own', () => {
  const gs = logged();
  const realGetFolder = gs.ctx.DriveApp.getFolderById;
  // The first copy's Drive write is slow: while it uploads, the second copy runs start to finish.
  gs.ctx.DriveApp.getFolderById = (id) => ({
    createFile(blob) {
      const file = realGetFolder(id).createFile(blob);
      gs.ctx.DriveApp.getFolderById = realGetFolder;
      assert.deepEqual(photo(gs), { ok: true, duplicate: false, file_id: 'drive-file-2' });
      return file;
    },
  });
  assert.deepEqual(photo(gs), { ok: true, duplicate: true, file_id: 'drive-file-2' });
  const files = gs.drive.folders[FOLDER_ID].map((f) => [f.id, f.trashed]);
  assert.deepEqual(files, [
    ['drive-file-1', true],
    ['drive-file-2', false],
  ]);
  assert.deepEqual(
    gs
      .sheet('Photos')
      .body()
      .map((r) => r[2]),
    ['drive-file-2'],
  );
});

test('a Sheets failure before the Photos row is written trashes the file, so the retry leaves no orphan', () => {
  const gs = logged();
  gs.ctx.ensureTabs();
  const photos = gs.sheet('Photos');
  const realAppend = photos.appendRow;
  photos.appendRow = () => {
    throw new Error('Service Spreadsheets failed while accessing document');
  };
  assert.deepEqual(photo(gs), { ok: false, error: 'server_error', retry: true });
  assert.equal(gs.drive.folders[FOLDER_ID][0].trashed, true);
  assert.equal(gs.lock.held, false);

  photos.appendRow = realAppend;
  assert.deepEqual(photo(gs), { ok: true, duplicate: false, file_id: 'drive-file-2' });
  assert.deepEqual(
    gs.drive.folders[FOLDER_ID].filter((f) => !f.trashed).map((f) => f.id),
    ['drive-file-2'],
  );
});

test('a Sheets failure after the Photos row is written keeps the file it names; the retry is a duplicate', () => {
  const gs = logged();
  gs.ctx.SpreadsheetApp.flush = () => {
    throw new Error('Service Spreadsheets timed out');
  };
  assert.deepEqual(photo(gs), { ok: false, error: 'server_error', retry: true });
  assert.equal(gs.drive.folders[FOLDER_ID][0].trashed, false);
  gs.ctx.SpreadsheetApp.flush = () => {};
  assert.deepEqual(photo(gs), { ok: true, duplicate: true, file_id: 'drive-file-1' });
  assert.equal(gs.drive.writes.length, 1);
});

test("photoFileName follows SPEC.md's rule", () => {
  assert.equal(loadCodeGs().ctx.photoFileName('W31', 'abcd-1234', 3), 'W31_abcd-1234_3.jpg');
});
