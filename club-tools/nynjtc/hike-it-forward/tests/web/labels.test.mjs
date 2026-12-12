import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { ACCESSIBLE_NAME, SEND_LABEL, celebrationFor, labelPool, nextLabel, pickLabel } from '../../web/js/labels.js';
import { fakeStorage, readJson, sequence } from './helpers.mjs';

const LABELS = [
  { label: 'Any A', celebration: 'cA', pool: 'any' },
  { label: 'Any B', celebration: 'cB', pool: 'any' },
  { label: 'Hike C', celebration: 'cC', pool: 'hike' },
  { label: 'Work D', celebration: 'cD', pool: 'work' },
];

describe('labels.js labelPool()', () => {
  it('gives a hike the "any" labels plus the hike ones, and never a work label', () => {
    assert.deepEqual(
      labelPool(LABELS, 'hike').map((l) => l.label),
      ['Any A', 'Any B', 'Hike C'],
    );
  });

  it('gives trail work the "any" labels plus the work ones', () => {
    assert.deepEqual(
      labelPool(LABELS, 'work').map((l) => l.label),
      ['Any A', 'Any B', 'Work D'],
    );
  });

  it('gives every kind a pool from the committed labels.json, so the button always has a label', () => {
    const labels = readJson('labels.json').labels;
    assert.ok(labelPool(labels, 'hike').length > 1);
    assert.ok(labelPool(labels, 'work').length > 1);
  });
});

describe('labels.js pickLabel()', () => {
  it('picks by random() position in the pool: 0 is the first, 0.999 the last', () => {
    assert.equal(pickLabel(LABELS, 'hike', { random: () => 0 }).label, 'Any A');
    assert.equal(pickLabel(LABELS, 'hike', { random: () => 0.999 }).label, 'Hike C');
  });

  it('never repeats the last pick when the pool has another choice', () => {
    for (const r of [0, 0.34, 0.5, 0.67, 0.999]) {
      const pick = pickLabel(LABELS, 'hike', { last: 'Any A', random: () => r });
      assert.notEqual(pick.label, 'Any A', `random() = ${r}`);
    }
  });

  it('repeats the only label when the pool has just one', () => {
    const one = [{ label: 'Solo', celebration: 'c', pool: 'any' }];
    assert.equal(pickLabel(one, 'hike', { last: 'Solo', random: () => 0.5 }).label, 'Solo');
  });

  it('returns null for an empty pool rather than throwing', () => {
    assert.equal(pickLabel([], 'hike'), null);
  });

  it('stays inside the pool even if random() returns exactly 1', () => {
    assert.equal(pickLabel(LABELS, 'work', { random: () => 1 }).label, 'Work D');
  });
});

describe('labels.js nextLabel() across calls', () => {
  it('remembers its pick in storage so two calls in a row never show the same label', () => {
    const storage = fakeStorage();
    const random = sequence(0, 0, 0, 0);
    const first = nextLabel(LABELS, 'hike', { storage, random });
    const second = nextLabel(LABELS, 'hike', { storage, random });
    assert.equal(first.label, 'Any A');
    assert.notEqual(second.label, first.label);
    assert.equal(storage.getItem('tm.lastLabel'), second.label);
  });

  it('still picks a label when storage throws on every call', () => {
    const broken = {
      getItem() {
        throw new Error('blocked');
      },
      setItem() {
        throw new Error('blocked');
      },
    };
    assert.ok(nextLabel(LABELS, 'work', { storage: broken, random: () => 0 }));
  });
});

describe('labels.js celebrationFor() and the fixed button words', () => {
  it('returns the celebration line that goes with a label, and null for an unknown label', () => {
    assert.equal(celebrationFor(LABELS, 'Hike C'), 'cC');
    assert.equal(celebrationFor(LABELS, 'Nope'), null);
  });

  it('matches every committed label with its own celebration line', () => {
    const labels = readJson('labels.json').labels;
    for (const l of labels) assert.equal(celebrationFor(labels, l.label), l.celebration);
  });

  it('keeps the accessible name "Log this" and the send button "Log it" (SPEC.md word table)', () => {
    assert.equal(ACCESSIBLE_NAME, 'Log this');
    assert.equal(SEND_LABEL, 'Log it');
  });
});
