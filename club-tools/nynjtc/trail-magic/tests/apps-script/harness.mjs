// Loads apps-script/Code.gs into a node:vm context with fake Google services, so the tests can call its doGet,
// doPost, syncEvents, ensureTabs and pure helpers without a Google account or a network. Not a test file itself:
// node --test picks up only *.test.mjs.
//
// Each fake models only what Code.gs uses, and where the real service behaves in a way Code.gs has to defend
// against, the fake behaves that way too (signed bytes from Utilities, Sheets turning "=..." into a formula and
// "00123" into a number). Those behaviours are taken from Google's documentation, not observed in a live
// Sheet from here; README.md's pre-launch checks are where they get confirmed.

import { createHmac } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

const HERE = dirname(fileURLToPath(import.meta.url));
export const CODE_GS = join(HERE, '..', '..', 'apps-script', 'Code.gs');
const CODE_TEXT = readFileSync(CODE_GS, 'utf8');

// Lengthened 2026-12-11 from 'test-secret-not-a-real-one' (26 characters) when Code.gs began refusing a SECRET
// shorter than SECRET_MIN_CHARS (32). No test hard-codes a signature made with it: sign() below computes each one
// with Node's crypto, so nothing needed recomputing.
export const SECRET = 'test-secret-not-a-real-one-long-enough-for-the-minimum';
export const FOLDER_ID = 'folder-photos-1';
export const VID = '0035e00000AbCdEAAZ'; // invented, in the shape of an 18-character Salesforce Contact id
export const OTHER_VID = '0035e00000ZzYyXAAZ';

/** The signature SPEC.md defines, computed with Node's crypto rather than the code under test. */
export function sign(vid, secret = SECRET) {
  return createHmac('sha256', secret).update(vid, 'utf8').digest('hex');
}

/** Objects made inside the vm context have that context's prototypes; this copies them into plain test-side ones. */
export function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

/** Java bytes are signed: Apps Script hands Byte[] to V8 as numbers from -128 to 127. */
function signedBytes(buf) {
  return Array.from(buf, (b) => (b > 127 ? b - 256 : b));
}

/** The UTC instant at which the wall clock in `tz` reads `ymd` 00:00, which is where Sheets puts a typed date. */
function midnightIn(tz, ymd) {
  const guess = Date.parse(`${ymd}T00:00:00Z`);
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
      .formatToParts(new Date(guess))
      .map((p) => [p.type, p.value]),
  );
  const wall = Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute);
  return new Date(guess - (wall - guess));
}

/**
 * What Sheets does with a value written by appendRow or setValues, reduced to the cases Code.gs defends against:
 * a leading apostrophe marks text and is not stored; "=..." becomes a formula; a string that reads as a number
 * or as a YYYY-MM-DD date is converted to one. Anything else is stored as given.
 */
function entered(value, tz) {
  if (typeof value !== 'string') return value;
  if (value.startsWith("'")) return value.slice(1);
  if (value.startsWith('=')) return { formula: value };
  if (/^[-+]?\d+(\.\d+)?(e[-+]?\d+)?$/i.test(value.trim())) return Number(value);
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return midnightIn(tz, value);
  return value;
}

class FakeRange {
  constructor(sheet, row, col, numRows, numCols) {
    Object.assign(this, { sheet, row, col, numRows, numCols });
  }

  getValues() {
    const out = [];
    for (let r = 0; r < this.numRows; r++) {
      const line = [];
      for (let c = 0; c < this.numCols; c++) line.push(this.sheet.cell(this.row - 1 + r, this.col - 1 + c));
      out.push(line);
    }
    return out;
  }

  setValues(values) {
    if (values.length !== this.numRows || values.some((line) => line.length !== this.numCols)) {
      throw new Error(`setValues: data is ${values.length} rows but the range is ${this.numRows}x${this.numCols}`);
    }
    values.forEach((line, r) => line.forEach((v, c) => this.sheet.put(this.row - 1 + r, this.col - 1 + c, v)));
    this.sheet.book.log.push({ op: 'setValues', sheet: this.sheet.name, locked: this.sheet.book.lock.held });
    return this;
  }

  clearContent() {
    for (let r = 0; r < this.numRows; r++) {
      for (let c = 0; c < this.numCols; c++) this.sheet.put(this.row - 1 + r, this.col - 1 + c, '', true);
    }
    return this;
  }
}

export class FakeSheet {
  constructor(name, book) {
    this.name = name;
    this.book = book;
    this.rows = [];
    this.frozenRows = 0;
  }

  getName() {
    return this.name;
  }

  cell(r, c) {
    const v = this.rows[r]?.[c];
    return v === undefined ? '' : v;
  }

  put(r, c, value, raw = false) {
    while (this.rows.length <= r) this.rows.push([]);
    this.rows[r][c] = raw ? value : entered(value, this.book.tz);
  }

  getLastRow() {
    for (let i = this.rows.length; i > 0; i--) if (this.rows[i - 1].some((v) => v !== '' && v !== undefined)) return i;
    return 0;
  }

  getLastColumn() {
    let width = 0;
    for (const line of this.rows) {
      let n = line.length;
      while (n > 0 && (line[n - 1] === '' || line[n - 1] === undefined)) n--;
      width = Math.max(width, n);
    }
    return width;
  }

  /** Like the real one: writes on the row after the last row with content. */
  appendRow(values) {
    const at = this.getLastRow();
    this.rows[at] = [];
    values.forEach((v, c) => this.put(at, c, v));
    this.book.log.push({ op: 'appendRow', sheet: this.name, locked: this.book.lock.held });
    return this;
  }

  getRange(row, col, numRows = 1, numCols = 1) {
    if (row < 1 || col < 1 || numRows < 1 || numCols < 1) throw new Error('getRange: rows and columns start at 1');
    return new FakeRange(this, row, col, numRows, numCols);
  }

  setFrozenRows(n) {
    this.frozenRows = n;
  }

  /** Test-side view: the header row. */
  header() {
    return this.rows[0] ? [...this.rows[0]] : [];
  }

  /** Test-side view: every row under the header that has any content. */
  body() {
    return this.rows.slice(1).filter((line) => line.some((v) => v !== '' && v !== undefined));
  }
}

class FakeSpreadsheet {
  constructor(tz, lock) {
    this.tz = tz;
    this.lock = lock;
    this.sheets = new Map();
    this.log = [];
    this.flushes = 0;
  }

  getSheetByName(name) {
    return this.sheets.get(name) ?? null;
  }

  insertSheet(name) {
    if (this.sheets.has(name)) throw new Error(`A sheet with the name "${name}" already exists.`);
    const sheet = new FakeSheet(name, this);
    this.sheets.set(name, sheet);
    this.log.push({ op: 'insertSheet', sheet: name, locked: this.lock.held });
    return sheet;
  }

  getSheets() {
    return [...this.sheets.values()];
  }

  getSpreadsheetTimeZone() {
    return this.tz;
  }
}

/**
 * Code.gs in a fresh context. Options: props (Script Properties; SECRET and PHOTO_FOLDER_ID set by default),
 * fetch (the events site's answer: {code, body}, or a function of the url), now (ISO time the script's clock reads),
 * timeZone (the spreadsheet's).
 */
export function loadCodeGs(options = {}) {
  const lock = { held: false, busy: false, waits: [], releases: 0 };
  const book = new FakeSpreadsheet(options.timeZone ?? 'America/New_York', lock);
  const props = { SECRET, PHOTO_FOLDER_ID: FOLDER_ID, ...(options.props ?? {}) };
  for (const [k, v] of Object.entries(props)) if (v === undefined) delete props[k];
  const drive = { folders: { [FOLDER_ID]: [] }, writes: [] };
  const fetches = [];
  const logs = [];

  const fakes = {
    SpreadsheetApp: {
      getActiveSpreadsheet: () => book,
      flush: () => {
        book.flushes += 1;
      },
    },
    LockService: {
      getScriptLock: () => ({
        tryLock(ms) {
          lock.waits.push(ms);
          if (lock.busy) return false;
          lock.held = true;
          return true;
        },
        releaseLock() {
          lock.held = false;
          lock.releases += 1;
        },
        hasLock: () => lock.held,
      }),
    },
    DriveApp: {
      getFolderById(id) {
        const files = drive.folders[id];
        if (!files) throw new Error('No item with the given ID could be found, or you do not have permission.');
        return {
          createFile(blob) {
            const file = {
              id: `drive-file-${drive.writes.length + 1}`,
              name: blob.getName(),
              mime: blob.getContentType(),
              bytes: blob.getBytes(),
              trashed: false,
            };
            files.push(file);
            drive.writes.push({ name: file.name, locked: lock.held });
            return {
              getId: () => file.id,
              getName: () => file.name,
              setTrashed(t) {
                file.trashed = t;
                return this;
              },
            };
          },
        };
      },
    },
    Utilities: {
      Charset: { UTF_8: 'UTF-8', US_ASCII: 'US-ASCII' },
      computeHmacSha256Signature(value, key, charset) {
        if (charset !== undefined && charset !== 'UTF-8') throw new Error(`unexpected charset ${charset}`);
        return signedBytes(createHmac('sha256', Buffer.from(key, 'utf8')).update(Buffer.from(value, 'utf8')).digest());
      },
      base64Decode(s) {
        if (typeof s !== 'string' || s.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(s)) {
          throw new Error('Could not decode string.');
        }
        return signedBytes(Buffer.from(s, 'base64'));
      },
      newBlob(data, contentType, name) {
        return { getBytes: () => [...data], getContentType: () => contentType, getName: () => name };
      },
      formatDate(date, tz, pattern) {
        if (pattern !== 'yyyy-MM-dd') throw new Error(`the fake formatDate knows only yyyy-MM-dd, not ${pattern}`);
        return new Intl.DateTimeFormat('en-CA', {
          timeZone: tz,
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
        }).format(date);
      },
    },
    ContentService: {
      MimeType: { JSON: 'application/json', TEXT: 'text/plain' },
      createTextOutput(content) {
        return {
          content,
          mimeType: 'text/plain',
          setMimeType(m) {
            this.mimeType = m;
            return this;
          },
          getContent() {
            return this.content;
          },
        };
      },
    },
    PropertiesService: {
      getScriptProperties: () => ({
        getProperty: (k) => (Object.hasOwn(props, k) ? props[k] : null),
        setProperty(k, v) {
          props[k] = String(v);
          return this;
        },
      }),
    },
    UrlFetchApp: {
      fetch(url, params) {
        fetches.push({ url, params });
        const answer = typeof options.fetch === 'function' ? options.fetch(url) : options.fetch;
        if (!answer) throw new Error('the test gave no fetch answer');
        if (answer instanceof Error) throw answer;
        return { getResponseCode: () => answer.code, getContentText: () => answer.body };
      },
    },
    console: {
      log: (...a) => logs.push(['log', ...a]),
      info: (...a) => logs.push(['info', ...a]),
      warn: (...a) => logs.push(['warn', ...a]),
      error: (...a) => logs.push(['error', ...a]),
    },
  };

  const ctx = vm.createContext(fakes);
  vm.runInContext(CODE_TEXT, ctx, { filename: 'Code.gs' });
  const run = (expr) => vm.runInContext(expr, ctx);
  const setNow = (iso) => run(`now_ = function () { return new Date(${JSON.stringify(iso)}); }`);
  setNow(options.now ?? '2027-05-01T16:00:00Z');

  return {
    ctx,
    book,
    lock,
    props,
    drive,
    fetches,
    logs,
    run,
    setNow,
    /** Calls doGet with these query parameters and parses its JSON answer. */
    get(params) {
      return JSON.parse(ctx.doGet({ parameter: params }).getContent());
    },
    /** Calls doPost the way the app does (a text/plain JSON body) and parses its JSON answer. */
    post(body) {
      const contents = typeof body === 'string' ? body : JSON.stringify(body);
      return JSON.parse(ctx.doPost({ postData: { contents, type: 'text/plain' } }).getContent());
    },
    sheet(name) {
      return book.getSheetByName(name);
    },
  };
}

export const CONTENT = JSON.parse(readFileSync(join(HERE, '..', '..', 'content', 'challenges.json'), 'utf8'));

/**
 * The id of the first challenge in content/challenges.json whose `trail` is `trail` (and whose kind is `kind`, when
 * given). Read from the content, so a test about "an AT hike" does not break when the list is re-authored.
 */
export function challengeOn(trail, kind) {
  const found = CONTENT.challenges.find((c) => c.trail === trail && (!kind || c.kind === kind));
  if (!found) throw new Error(`content/challenges.json has no ${kind ?? 'challenge'} with trail ${trail}`);
  return found.id;
}

/** A valid entry for POST a=log; override any field. */
export function entry(overrides = {}) {
  return {
    entry_id: '3f2a9c1e-7b4d-4e8a-9c0f-1a2b3c4d5e6f',
    challenge_id: 'H02',
    done_on: '2027-05-01',
    trail: 'AT',
    photo_count: 0,
    ...overrides,
  };
}

/** The smallest bytes that start like a JPEG, as base64. Not a viewable picture; Code.gs checks only FF D8 FF. */
export const JPEG_B64 = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0xff, 0xd9]).toString(
  'base64',
);
