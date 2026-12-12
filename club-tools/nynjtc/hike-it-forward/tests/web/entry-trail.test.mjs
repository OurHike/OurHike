// The log form's "Which trail" (queue.js entryTrailRule, used by ui/log.js) against Code.gs's own validateEntry,
// for every challenge in content/challenges.json. Found in review 2026-12-11: the form let an "any of the three"
// hike go with no trail or "Another trail", the phone celebrated it, and Code.gs then refused it for good as
// `bad_trail` (retry: false), so it dropped off the volunteer's season. Whatever the form can send must be taken.

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { loadCodeGs, plain } from '../apps-script/harness.mjs';
import { ENTRY_TRAILS, buildEntry, entryTrailRule } from '../../web/js/queue.js';
import { realContent } from './helpers.mjs';

const content = realContent();
const { ctx } = loadCodeGs();

/** Every trail value the form can put in an entry for this challenge. */
function sendable(challenge) {
  const rule = entryTrailRule(challenge.trail);
  if (rule.fixed) return [rule.fixed];
  const values = [...rule.choices];
  if (!rule.required) values.push(null);
  return values;
}

describe('queue.js entryTrailRule(): what the log form asks about the trail', () => {
  it('asks nothing for a hike on one trail, and sends that trail', () => {
    for (const t of ['AT', 'LP', 'HT']) assert.deepEqual(entryTrailRule(t), { fixed: t, choices: [], required: false });
  });

  it('makes an "any of the three" challenge pick one of the three, with no "Another trail"', () => {
    assert.deepEqual(entryTrailRule('ANY'), { fixed: null, choices: ['AT', 'LP', 'HT'], required: true });
  });

  it('asks nothing for "all three", and lets an any-trail challenge pick or skip', () => {
    assert.deepEqual(entryTrailRule('ALL'), { fixed: null, choices: [], required: false });
    assert.deepEqual(entryTrailRule('TC'), { fixed: null, choices: ENTRY_TRAILS, required: false });
  });

  it(`every value the form can send, for all ${content.challenges.length} challenges, is one Code.gs validateEntry takes`, () => {
    const refused = [];
    for (const c of content.challenges) {
      for (const trail of sendable(c)) {
        const entry = { ...buildEntry({ challenge_id: c.id, done_on: '2027-05-01', trail }), photo_count: 0 };
        const answer = plain(ctx.validateEntry(entry, { demo: false }));
        if (!answer.ok) refused.push(`${c.id} (${c.trail}) trail=${trail}: ${answer.error}`);
      }
    }
    assert.deepEqual(refused, []);
  });
});
