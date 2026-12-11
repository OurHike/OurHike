/**
 * The Trail Magic Challenge's card for the Trail Conference's volunteer dashboard: #2102 — Build the Trail
 * Magic Challenge, a 2027 thank-you challenge for NY-NJ Trail Conference volunteers.
 *
 * Two links, "Open the challenge" and "Add to my phone", each opening the app in a new tab with the signed-in
 * volunteer's signed ID in the address (TrailMagicSign.getLaunchUrl()). The app keeps that ID on first open
 * (SPEC.md, "Identity"), so it keeps knowing who the volunteer is after they leave the portal. The link is
 * fetched fresh on every view and never cached, so that a shared computer never shows the volunteer who
 * signed in before. TrailMagicSign's comment on getLaunchUrl gives the reason.
 *
 * A LINK, NOT A FRAME. SPEC.md first planned to show the app inside this card. Framing it costs the admin a
 * second setting on top of the deploy (the app's address in Trusted URLs with frame-src); that much is
 * certain. It also risks three breakages nobody has tested here (@unvalidated): browsers keep a framed page's
 * storage apart from the same page opened directly (Safari and Chrome both partition third-party storage, per
 * their own documentation), so a volunteer ID the app saved while framed would be missing from the installed
 * copy; a phone offers to install the page it is showing, which would be the portal and not the app; and a
 * frame is where Salesforce's mobile app is least predictable. A plain link needs no Trusted URL, opens the
 * app as a page of its own that the phone can install, and keeps the Trail Conference's one ask as small as
 * it can be. salesforce/README.md says the same to the admin.
 *
 * The volunteer dashboard is a Lightning Web Runtime (LWR) site: fetched 2026-12-11, its login page is served
 * by LWR and styled through --dxp-* styling hooks (brand #008851, button corner 5px). LWR sites do not
 * promise SLDS classes, so the card styles itself with those hooks, falling back to the values measured that
 * day. The styles are inline style attributes. Whether the site's Content Security Policy allows those has
 * not been checked (@unvalidated). If it refuses them, the browser console says "Refused to apply inline
 * style" and the two links show as plain links. They still work.
 *
 * Nothing here has been deployed or rendered in Salesforce: written 2026-12-11 in a sandbox with no org.
 */
import { LightningElement, api } from 'lwc';
import getLaunchUrl from '@salesforce/apex/TrailMagicSign.getLaunchUrl';

const CARD_STYLE = [
    'display:block',
    'box-sizing:border-box',
    'padding:1rem',
    'border:1px solid var(--dxp-g-neutral-1, #d9d7d5)',
    'border-radius:var(--dxp-s-button-radius-border, 5px)',
    'background:var(--dxp-g-root, #ffffff)',
    'color:var(--dxp-g-root-contrast, #000000)'
].join(';');

const TITLE_STYLE = 'margin:0 0 0.25rem;font-size:1.25rem;font-weight:700;line-height:1.25';
const LINE_STYLE = 'margin:0 0 0.75rem;line-height:1.4';
const NOTE_STYLE = 'margin:0;line-height:1.4;color:var(--dxp-g-neutral-3, #76716b)';
const ROW_STYLE = 'display:flex;flex-wrap:wrap;gap:0.5rem';

const BUTTON_STYLE = [
    'position:relative',
    'display:inline-block',
    'padding:0.5rem 1rem',
    'border-radius:var(--dxp-s-button-radius-border, 5px)',
    'font-weight:600',
    'line-height:1.5',
    'text-decoration:none'
].join(';');

// Contrast, worked 2026-12-11 with the WCAG 2 relative-luminance formula: white on #008851 is 4.53:1, just
// inside AA's 4.5:1 for normal text; #03633d on white (the second button) is 7.35:1; the grey note #76716b on
// white is 4.83:1. Those are the fallbacks and the portal's values that day. A theme that lightens its brand
// colour later would take the first one below AA, and this card cannot tell.
const PRIMARY_STYLE = [
    BUTTON_STYLE,
    'border:1px solid var(--dxp-s-button-color, var(--dxp-g-brand, #008851))',
    'background:var(--dxp-s-button-color, var(--dxp-g-brand, #008851))',
    'color:var(--dxp-g-brand-contrast, #ffffff)'
].join(';');

const SECONDARY_STYLE = [
    BUTTON_STYLE,
    'border:1px solid var(--dxp-g-brand-1, #03633d)',
    'background:var(--dxp-g-root, #ffffff)',
    'color:var(--dxp-g-brand-1, #03633d)'
].join(';');

// Read out by screen readers, invisible on screen: both links open a new tab, and somebody who cannot see
// the tab appear should be told before it happens.
const SCREEN_READER_ONLY_STYLE = [
    'position:absolute',
    'width:1px',
    'height:1px',
    'margin:-1px',
    'padding:0',
    'overflow:hidden',
    'clip:rect(0 0 0 0)',
    'white-space:nowrap',
    'border:0'
].join(';');

export default class TrailMagicCard extends LightningElement {
    /**
     * Experience Builder's "Minimum height (pixels)". 0 fits the card to what it holds; a number lines it up
     * with the components beside it. A minimum, not a fixed height, so nothing is ever cut off.
     */
    @api minHeight = 0;

    /** The signed link, once TrailMagicSign has answered with one. */
    launchUrl;

    /** loading, then one of: ready (a link), signedOut (no Contact), notReady (refused or failed). */
    status = 'loading';

    titleStyle = TITLE_STYLE;
    lineStyle = LINE_STYLE;
    noteStyle = NOTE_STYLE;
    rowStyle = ROW_STYLE;
    primaryStyle = PRIMARY_STYLE;
    secondaryStyle = SECONDARY_STYLE;
    screenReaderOnlyStyle = SCREEN_READER_ONLY_STYLE;

    connectedCallback() {
        getLaunchUrl()
            .then((url) => {
                this.launchUrl = url;
                this.status = url ? 'ready' : 'signedOut';
            })
            .catch((error) => {
                this.status = 'notReady';
                // For the admin setting this up: the volunteer sees only "not ready yet", and the reason
                // (still REPLACE_ME, a bad App URL, or no access to the TrailMagicSign class) lands here.
                // eslint-disable-next-line no-console
                console.error('Trail Magic Challenge card:', reasonOf(error));
            });
    }

    get cardStyle() {
        const pixels = Number(this.minHeight);
        return Number.isFinite(pixels) && pixels > 0 ? `${CARD_STYLE};min-height:${Math.round(pixels)}px` : CARD_STYLE;
    }

    /** The app opens its install help at #install (SPEC.md, "Install it"); the signature still rides along. */
    get installUrl() {
        return `${this.launchUrl}#install`;
    }

    get isReady() {
        return this.status === 'ready';
    }

    get isSignedOut() {
        return this.status === 'signedOut';
    }

    get isNotReady() {
        return this.status === 'notReady';
    }
}

/** An Apex error's message: AuraHandledException puts it at body.message. */
function reasonOf(error) {
    if (error && error.body && error.body.message) {
        return error.body.message;
    }
    if (error && error.message) {
        return error.message;
    }
    return String(error);
}
