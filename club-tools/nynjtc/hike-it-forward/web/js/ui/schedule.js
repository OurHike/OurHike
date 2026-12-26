// The two steps on screen 5 for a challenge with `schedule` in challenges.json, It's a Date (W46) today (SPEC.md,
// "It's a Date"): 1, pick the days (four Saturdays suggested, any of them changeable, each all day or at a time);
// 2, add them to a calendar. They take the place of the big button: sending the days to a calendar is what logs
// the challenge (schedule.js says exactly when), and the app then goes to the usual celebration.
//
// No brand logos. Apple's guidelines for third parties forbid the Apple logo on a web site without a licence
// (apple.com/legal/intellectual-property/guidelinesfor3rdparties.html, read 2026-12-12); Google's and Microsoft's
// rules were not checked, so their logos went too. Each row has an icon from the app's own set and the
// calendar's name.

import { LOG_HOURS_URL } from '../../config.js';
import {
  allSaturdays,
  copyText,
  EVENT_TITLE,
  googleLink,
  ICS_FILE_NAME,
  icsFile,
  rowLabels,
  TIME_CHOICES,
  TIMED_HOURS,
  timeWords,
} from '../calendar.js';
import { cap, formatDay, formatLongDay } from '../format.js';
import { countWord } from '../progress.js';
import { localDateIso } from '../queue.js';
import { href } from '../router.js';
import { createScheduler, SCHEDULE_LABEL, seasonBlock } from '../schedule.js';
import { h, icon, srOnly } from './dom.js';

// Apple Calendar, Outlook and "Any other calendar" download one file with every day in it; Google opens one link
// per day (calendar.js says why each). The last row's icon is a file rather than a calendar, as on the board the
// maintainer picked from (board 3, 2026-12-12).
const CALENDARS = [
  { key: 'apple', icon: 'calendar-dots', name: 'Apple Calendar', sub: () => 'iPhone, iPad or Mac', way: 'file' },
  { key: 'google', icon: 'calendar-dots', name: 'Google Calendar', sub: () => null, way: 'google' },
  { key: 'outlook', icon: 'calendar-dots', name: 'Outlook', sub: (four) => `A file with all ${four} days`, way: 'file' },
  { key: 'other', icon: 'file-arrow-down', name: 'Any other calendar', sub: () => 'The same file', way: 'file' },
];

// Opened from the app on an iPhone's home screen (navigator.standalone, which only iOS Safari sets), Google gets
// "Copy the four dates" instead of its links. Measured 2026-12-12 in headless Chromium posing as an iPhone, signed
// out: Google's add-event link ended on a Google product page with the day gone. An iOS home-screen app opens an
// outside link in a browser that "is not sharing storage … with Safari" (firt.dev/ios-12.2, read 2026-12-12, an
// article from 2019), so a volunteer signed in to Google in Safari is probably signed out there. Inferred, not
// tried on a real iPhone (@unvalidated), which is why the words say "may".
const GOOGLE_IN_IOS_APP =
  'From the app on your home screen, Google’s page may open signed out, and the day is lost. Copy the four dates and add them in Google Calendar yourself.';

function safeStorage() {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // storage blocked: the days last as long as the screen does
  }
}

/** Put `text` on the clipboard: the Clipboard API, then the older copy command. Resolves true if either worked. */
async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // No Clipboard API (a page not served over HTTPS) or permission refused: try the older way.
  }
  const area = h('textarea', { readonly: true, class: 'sr-only' }, text);
  document.body.append(area);
  area.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  area.remove();
  return ok;
}

function downloadFile(days) {
  // Fresh UIDs and a fresh DTSTAMP on every download (calendar.js icsFile).
  const blob = new Blob([icsFile(days)], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  // Attached for the click: some browsers ignore a click on a link that is not in the page.
  const a = h('a', { href: url, download: ICS_FILE_NAME, hidden: true });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function stepHead(n, id, title) {
  return h('div', { class: 'sstep-h' }, h('span', { class: 'sstep-n', 'aria-hidden': 'true' }, String(n)), h('h2', { id }, title));
}

/** Returns `{el}`: both steps, and above them the season's note when a send today would not count. */
export function scheduleBlock({ state, challenge, navigate, refresh }) {
  const { season } = state.content;
  const today = localDateIso();
  const sched = createScheduler({
    challenge,
    season,
    today,
    demo: state.demo,
    storage: safeStorage(),
    isCounted: (entryId) => state.records.some((r) => r.entry_id === entryId),
    log: (entry) => state.outbox.log({ entry, photos: [], identity: state.identity }),
  });
  const { days, range } = sched;
  const four = countWord(sched.n);
  const iosHomeScreen = globalThis.navigator?.standalone === true;
  const ui = { googleOpen: false };

  // ---- The season's note
  const block = seasonBlock(season, today, state.demo);
  const opens = formatLongDay(season.opens);
  let seasonNote = null;
  if (block === 'before') {
    seasonNote = h(
      'p',
      { class: 'notice' },
      icon('calendar-dots'),
      h(
        'span',
        {},
        `The season opens ${opens}, and nothing logged before then counts. Put your days on your calendar now; from ${opens}, tap “Or copy the ${four} dates” and it counts, without adding them twice.`,
      ),
    );
  } else if (block === 'closed') {
    seasonNote = h('p', { class: 'notice' }, icon('calendar-dots'), h('span', {}, `The season ended ${formatLongDay(season.closes)}, so this one can no longer be logged.`));
  } else if (range.left < sched.n) {
    seasonNote = h(
      'p',
      { class: 'notice' },
      icon('calendar-dots'),
      h('span', {}, `Fewer than ${four} days are left before ${formatLongDay(season.closes)}, so there is no room for all ${four} this season.`),
    );
  }

  // ---- Step 1: the days
  const sub1 = h('p', { class: 'sstep-sub' });
  const rows = days.map((d, i) => {
    const id = `sday-${i}`;
    const name = h('label', { class: 'sday-k', for: id });
    const dow = h('span', { class: 'sday-dow' });
    const date = h('input', {
      id,
      type: 'date',
      value: d.date,
      min: range.min,
      max: range.max,
      oninput: (e) => {
        sched.setDay(i, { date: e.target.value });
        drawDays();
        drawCalendars();
      },
    });
    const time = h(
      'select',
      {
        'aria-label': `Time on day ${i + 1}`,
        onchange: (e) => {
          sched.setDay(i, { time: e.target.value || null });
          drawDays();
          drawCalendars();
        },
      },
      h('option', { value: '', selected: !d.time }, 'All day'),
      TIME_CHOICES.map((t) => h('option', { value: t, selected: d.time === t }, timeWords(t))),
    );
    const li = h('li', { class: 'sday' }, h('div', { class: 'sday-top' }, name, dow), h('div', { class: 'sday-in' }, date, time));
    return { li, name, dow };
  });

  // Updates the words around the boxes in place; the boxes themselves are never redrawn, so a date half-typed on a
  // computer keeps its focus.
  function drawDays() {
    const labels = rowLabels(days);
    rows.forEach((r, i) => {
      r.name.textContent = labels[i];
      r.dow.textContent = days[i].date ? formatDay(days[i].date, { year: false }) : 'Pick a day';
      r.li.classList.toggle('blank', !days[i].date);
    });
    const from = range.min === today ? 'today' : formatLongDay(range.min);
    // With fewer than four days left the season's note says there is no room, and this line says nothing. On the
    // day four are left, only three come after today, so a suggested row stays blank (calendar.js suggestDays):
    // "Four … spread" would be untrue, and "from today" says where the fourth is.
    sub1.textContent =
      range.left < sched.n
        ? ''
        : sched.suggested && days.every((d) => d.date)
          ? allSaturdays(days)
            ? `${cap(four)} Saturdays spread over what is left of the season. Change any of them.`
            : `${cap(four)} days spread over what is left of the season. Change any of them.`
          : `Any ${four} days from ${from} to ${formatLongDay(range.max)}.`;
    sub1.hidden = !sub1.textContent;
  }

  const step1 = h(
    'section',
    { class: 'sstep', 'aria-labelledby': 'sstep1' },
    stepHead(1, 'sstep1', `Pick your ${four} days`),
    sub1,
    h('ol', { class: 'sdays' }, rows.map((r) => r.li)),
    h(
      'p',
      { class: 'sstep-fine' },
      `“All day” puts no time on it. A day with a time goes in as ${countWord(TIMED_HOURS)} hours; stretch it in your calendar.`,
    ),
  );

  // ---- Step 2: the calendars
  const calBox = h('div', { class: 'calbtns' });
  const status = h('p', { class: 'calstatus', role: 'status', hidden: true });
  const needs = h('p', { class: 'calneeds', hidden: true });

  function say(text) {
    status.textContent = text;
    status.hidden = !text;
  }

  // What a send the season held back adds to the status line, so the line under the buttons never reads as if
  // it counted when it did not.
  const heldBack = {
    before: ` It does not count yet: the season opens ${opens}.`,
    closed: ' The season has ended, so it was not logged.',
  };

  /** After a send: go to the celebration if it logged, else say what happened and redraw. */
  async function after(result, words) {
    if (result.logged) {
      await refresh();
      navigate(href('celebrate', result.logged, { label: SCHEDULE_LABEL, sent: result.how }));
      return;
    }
    say(words(result.why) + (heldBack[result.why] ?? ''));
    drawCalendars();
  }

  async function send(way, dayIndex, words, how = way) {
    try {
      const result = await sched.send(way, dayIndex);
      await after({ ...result, how }, words);
    } catch (err) {
      console.error(err);
      say(`That did not save on this phone (${err?.message ?? err}). Try once more.`);
    }
  }

  const fileWords = () => `Downloaded. Open it to add the ${four} days to your calendar.`;

  async function copyDates() {
    const copied = await copyToClipboard(copyText(days));
    // A copy the phone refused still counts: the celebration lists the days to copy by hand.
    await send('copy', null, () => (copied ? 'Copied. Paste them into any calendar, or a note.' : 'Your phone did not let the app copy. The days are listed above.'), copied ? 'copy' : 'copy-by-hand');
  }

  function googleRows() {
    return h(
      'ul',
      { class: 'calrows' },
      days.map((d, i) => {
        const opened = sched.isOpened(i);
        return h(
          'li',
          { class: ['calrow', opened && 'opened'] },
          h('span', { class: 'calrow-t' }, h('b', {}, formatDay(d.date, { year: false })), h('span', {}, timeWords(d.time))),
          opened
            ? h('span', { class: 'calrow-ok' }, icon('check-fat'), 'Opened')
            : h(
                'a',
                {
                  class: 'btn ghost small',
                  href: googleLink(d, i + 1, days.length),
                  target: '_blank',
                  rel: 'noopener',
                  // The link opens Google in a new tab as usual; the app counts it after.
                  onclick: () =>
                    send('google', i, (why) => {
                      if (why !== 'more-links') return `All ${four} days opened in Google.`;
                      const done = days.filter((_, k) => sched.isOpened(k)).length;
                      // Outside the season the fourth link will not count either, so the promise is left off.
                      return `${cap(countWord(done))} of ${four} days opened in Google.${block ? '' : ` It counts when all ${four} are.`}`;
                    }),
                },
                'Add',
                icon('arrow-up-right', { cls: 'ic-out' }),
                srOnly(` ${formatDay(d.date)} in Google Calendar (opens in a new tab)`),
              ),
        );
      }),
    );
  }

  function googlePanel() {
    if (iosHomeScreen) {
      return h(
        'div',
        { class: 'calmore', id: 'cal-google' },
        h('p', {}, GOOGLE_IN_IOS_APP),
        h('button', { type: 'button', class: 'btn ghost small', onclick: copyDates }, icon('clipboard-text'), `Copy the ${four} dates`),
      );
    }
    return h(
      'div',
      { class: 'calmore', id: 'cal-google' },
      h('p', {}, 'Google opens one day at a time. Tap each day, then ', h('b', {}, 'Save'), ' in Google.'),
      h('p', { class: 'calmore-warn' }, icon('wifi-slash'), 'Opens Google Calendar. Needs signal, and you must already be signed in to Google there.'),
      googleRows(),
    );
  }

  function drawCalendars() {
    const problem = sched.problem();
    const ready = !problem;
    calBox.replaceChildren(
      ...CALENDARS.map((cal) => {
        const google = cal.way === 'google';
        const open = google && ui.googleOpen && ready;
        const btn = h(
          'button',
          {
            type: 'button',
            class: ['calbtn', open && 'open'],
            disabled: !ready,
            'aria-expanded': google ? String(open) : null,
            'aria-controls': google && open ? 'cal-google' : null,
            onclick: () => {
              if (google) {
                ui.googleOpen = !ui.googleOpen;
                drawCalendars();
                return;
              }
              downloadFile(days);
              send('file', null, fileWords);
            },
          },
          icon(cal.icon, { cls: 'cal-ic' }),
          h('span', { class: 'cal-t' }, h('b', {}, cal.name), cal.sub(four) ? h('small', {}, cal.sub(four)) : null),
          google ? icon('caret-left', { cls: ['cal-caret', open && 'up'].filter(Boolean).join(' ') }) : icon('download-simple', { cls: 'cal-trail' }),
        );
        return h('div', { class: 'calitem' }, btn, open ? googlePanel() : null);
      }),
      h('button', { type: 'button', class: 'calcopy', disabled: !ready, onclick: copyDates }, icon('clipboard-text'), `Or copy the ${four} dates`),
    );
    // With fewer than four days left, the season's note above already says there is no room; asking for all four
    // here would contradict it.
    const why =
      range.left < sched.n
        ? null
        : {
            blank: `Pick all ${four} days first, then add them here.`,
            repeat: `Pick ${four} different days, then add them here.`,
            outside: `Pick days from ${formatDay(range.min, { year: false })} to ${formatDay(range.max, { year: false })}, then add them here.`,
          }[problem];
    needs.replaceChildren(...(why ? [icon('info'), h('span', {}, why)] : []));
    needs.hidden = !why;
    if (!ready) say('');
  }

  const hoursLink = h('a', { href: LOG_HOURS_URL, target: '_blank', rel: 'noopener', class: 'evprev-u' }, LOG_HOURS_URL.replace('https://', ''), srOnly(' (opens in a new tab)'));
  const preview = h(
    'div',
    { class: 'evprev' },
    h('p', { class: 'evprev-k' }, 'Each day goes in as'),
    h('p', { class: 'evprev-t' }, icon('calendar-dots'), h('b', {}, EVENT_TITLE)),
    h('p', { class: 'evprev-n' }, 'Afterwards, report your hours: ', hoursLink),
    h('p', { class: 'evprev-n' }, 'The file also sets two reminders: a week before, and the evening before. A Google link sets none.'),
  );

  const step2 = h(
    'section',
    { class: 'sstep', 'aria-labelledby': 'sstep2' },
    stepHead(2, 'sstep2', 'Add them to your calendar'),
    h('p', { class: 'sstep-sub' }, 'Pick the calendar you use. Each day becomes its own calendar entry.'),
    needs,
    calBox,
    status,
    preview,
  );

  drawDays();
  drawCalendars();
  return { el: h('div', { class: 'sched' }, seasonNote, step1, step2) };
}
