// Screen 10, Install it (SPEC.md): iPhone (Share → Add to Home Screen, in Safari), Android (Install), computer.
// The approved wireframe's words, which are OurHike's own install copy (client/src/screens/InstallPrompt.tsx).
// The Android button appears only once Chrome has offered to install (the `beforeinstallprompt` event app.js
// keeps); until then the steps are the honest answer.

import { h, icon } from './dom.js';
import { appBar } from './parts.js';

const APP_ICON = new URL('../../icons/app-icon.svg', import.meta.url).href;

function installed() {
  return globalThis.matchMedia?.('(display-mode: standalone)').matches || globalThis.navigator?.standalone === true;
}

export function render({ state, back, onChange }) {
  const androidSlot = h('div', {});
  const drawAndroid = () => {
    androidSlot.replaceChildren(
      state.installPrompt
        ? h(
            'button',
            {
              type: 'button',
              class: 'btn primary block',
              onclick: async () => {
                const prompt = state.installPrompt;
                state.installPrompt = null;
                await prompt.prompt();
                drawAndroid();
              },
            },
            'Install Hike It Forward',
          )
        : '',
    );
  };
  drawAndroid();
  const off = onChange(drawAndroid);

  const el = h(
    'div',
    { class: 'screen' },
    appBar({ title: 'Put it on your phone', sub: 'Two taps, once', back }),
    h(
      'div',
      { class: 'body install' },
      h(
        'div',
        { class: 'inst-hero' },
        h('img', { src: APP_ICON, alt: '', width: 64, height: 64 }),
        h(
          'div',
          {},
          h('h2', {}, 'Hike It Forward'),
          h('p', {}, 'Installed, it opens like any other app, keeps what you log with no signal, and sends it when you are back.'),
        ),
      ),
      installed() ? h('p', { class: 'notice ok' }, icon('check-fat'), 'You are using the installed app already.') : null,
      h(
        'section',
        { class: 'inst' },
        h('h2', { class: 'inst-h' }, 'iPhone ', h('span', {}, 'in Safari')),
        h(
          'ol',
          {},
          h('li', {}, 'Tap ', h('b', {}, 'Share'), ' ', icon('export', { cls: 'inline' }), ', the square with an arrow out of it.'),
          h('li', {}, 'Scroll down and tap ', h('b', {}, 'Add to Home Screen'), '.'),
        ),
        h('p', { class: 'fine' }, 'On iPhone this has to be done in Safari; other browsers cannot install it.'),
      ),
      h(
        'section',
        { class: 'inst' },
        h('h2', { class: 'inst-h' }, 'Android ', h('span', {}, 'in Chrome')),
        androidSlot,
        h(
          'p',
          { class: 'fine' },
          'No button? Open Chrome’s ',
          icon('dots-three-vertical', { cls: 'inline' }),
          ' menu and tap ',
          h('b', {}, 'Install app'),
          ', or ',
          h('b', {}, 'Add to Home screen'),
          '.',
        ),
      ),
      h(
        'section',
        { class: 'inst' },
        h('h2', { class: 'inst-h' }, 'Computer ', h('span', {}, 'Chrome or Edge')),
        h(
          'ol',
          {},
          h('li', {}, 'Click the install icon at the right end of the address bar.'),
          h('li', {}, "Or open the browser's menu and choose ", h('b', {}, 'Install'), '.'),
        ),
      ),
    ),
  );
  return { el, title: 'Put it on your phone', cleanup: off };
}
