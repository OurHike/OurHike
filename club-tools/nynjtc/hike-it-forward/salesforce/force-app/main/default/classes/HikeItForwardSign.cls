/**
 * Builds the signed link from the Trail Conference's volunteer dashboard to the Hike It Forward app:
 * #2102 — Build Hike It Forward, a 2027 thank-you challenge for NY-NJ Trail Conference volunteers.
 * The contract is club-tools/nynjtc/hike-it-forward/SPEC.md, "Identity".
 *
 * The link is APP_URL/?vid=<ContactId>&sig=<hex>, where sig = hex(HMAC-SHA256(key = secret, message = vid)).
 * The organiser's Google Apps Script holds the same secret, recomputes the HMAC on every entry and refuses a
 * mismatch. There is no expiry, deliberately: the challenge runs on the honour system, and the signature is
 * there so a volunteer cannot be entered as somebody else by typing an ID, not to stop a determined attacker
 * (SPEC.md says the same).
 *
 * vid is always the 18-character ContactId, because an Apex Id always turns into its 18-character form as a
 * String. The script must sign the string it receives, character for character: the 15- and 18-character
 * forms of one Contact give different signatures (HikeItForwardSignTest shows both). Neither vid (letters and
 * digits) nor sig (lowercase hex) needs URL-encoding.
 *
 * The secret is trimmed before signing, because the script trims its copy (apps-script/Code.gs,
 * scriptProperty_ returns String(value).trim()). Without this, a space pasted after the secret in Setup
 * would make every signature differ from the script's, and every volunteer's entries would be refused with
 * nothing on the card to show why.
 *
 * The app's address and the secret come from the Hike_It_Forward_Setting__mdt record named Default. Git only ever
 * holds the placeholder REPLACE_ME, and this class refuses to sign with it: a secret printed in a public
 * repository would let anybody sign any ContactId. A fresh deploy, or a redeploy that put the placeholder
 * back, therefore shows "not ready" on the card instead of handing out forgeable links. It also refuses a
 * secret shorter than SECRET_MIN_CHARS: anyone holding one volunteer's link can test guesses at the secret
 * offline, and a short one takes fewer guesses to find (SECRET_MIN_CHARS says why the line is at 32).
 *
 * NOT COMPILED, NOT RUN. This class and its test were written on 2026-12-11 in a sandbox with no Salesforce
 * org and no Apex compiler. The first deploy (README.md, step 1) is the first time either meets one.
 */
public with sharing class HikeItForwardSign {
    /** What git holds in place of both values. Compared case-insensitively (Apex's == on Strings). */
    @TestVisible
    private static final String PLACEHOLDER = 'REPLACE_ME';

    /**
     * The shortest Secret this class signs with, in characters after trimming. Every volunteer's link carries
     * their ContactId and its signature, so anybody holding one link has a message and its HMAC, and can try
     * candidate secrets offline until one gives the same signature; that secret then signs any ContactId. The
     * number is reasoned, not measured: 32 characters of random hex is 32 x 4 = 128 bits to search. The
     * organiser makes the secret (apps-script/README.md, "Set it up") with `openssl rand -hex 32`, which prints
     * 64 hex characters (256 bits), twice this. Counting characters cannot
     * tell random hex from a 32-letter phrase, which is far easier to guess, so this refuses a short secret, not
     * every weak one. apps-script/Code.gs refuses the same (its SECRET_MIN_CHARS), and
     * tests/apps-script/identity.test.mjs keeps the two numbers equal.
     */
    @TestVisible
    private static final Integer SECRET_MIN_CHARS = 32;

    /** The one Hike_It_Forward_Setting__mdt record this class reads. */
    @TestVisible
    private static final String SETTING_NAME = 'Default';

    // Seams for HikeItForwardSignTest, and nothing else: @TestVisible opens a private member to test code only.
    // A test cannot insert a custom metadata record, and cannot count on the org letting it create a portal
    // user, so a test sets these instead. Outside a test they are always null, which means "read the real
    // value".
    @TestVisible
    private static Id contactIdForTest;
    @TestVisible
    private static String appUrlForTest;
    @TestVisible
    private static String secretForTest;

    /**
     * The signed link for the signed-in volunteer, or null for a user with no Contact: staff, and the admin
     * previewing the page in Experience Builder, are internal users and have none.
     *
     * Throws AuraHandledException, with a message meant for the admin, while the setting still holds the
     * placeholder, a Secret shorter than SECRET_MIN_CHARS, or an unusable App URL. The card shows the volunteer
     * a plain "not ready yet" and writes this message to the browser console.
     *
     * NOT cacheable, on purpose (SPEC.md, "Salesforce", says why too). The answer is one
     * person's signed link, which is the one thing the signature exists to keep from being somebody else's.
     * On an LWR site, cacheable=true without scope='global' still means browser caching (Salesforce's
     * Commerce LWR performance guide, read through a search excerpt 2026-12-11; the page itself refused this
     * sandbox), and nothing found says that cache is cleared when one volunteer signs out and another signs
     * in on the same browser: a library or family computer. Whether it would actually hand out the earlier
     * volunteer's link is @unvalidated. What would settle it is the Cache-Control and Vary headers on this
     * method's GET in the real site. A plain @AuraEnabled call is sent fresh every time, and costs one small
     * request per dashboard view. It also means a changed secret is in the next link straight away.
     */
    @AuraEnabled
    public static String getLaunchUrl() {
        Id contactId = runningUsersContactId();
        if (contactId == null) {
            return null;
        }
        try {
            return signedUrl(configuredAppUrl(), configuredSecret(), contactId);
        } catch (NotSetUpException notSetUp) {
            // The constructor's message is what the browser receives (Salesforce's "Returning Errors from an
            // Apex Server-Side Controller"). setMessage() is added so that getMessage() in Apex returns the
            // same text, which HikeItForwardSignTest reads. Without it, getMessage() is widely reported to return
            // "Script-thrown exception" (community reports; Salesforce's reference does not say so).
            AuraHandledException forTheCard = new AuraHandledException(notSetUp.getMessage());
            forTheCard.setMessage(notSetUp.getMessage());
            throw forTheCard;
        }
    }

    /**
     * APP_URL/?vid=<contactId>&sig=<hex>, or NotSetUpException naming every problem with the setting at once.
     * Never puts either value in a message. That includes the App URL: the message reaches every volunteer's
     * browser, and an admin who pasted the secret into the App URL box by mistake would otherwise publish it
     * there. The admin can read both values in Setup.
     */
    @TestVisible
    private static String signedUrl(String appUrl, String secret, Id contactId) {
        // Both are trimmed before they are checked or used: the script trims its copy of the secret, and a
        // space pasted before "https://" should not turn a correct address into a refusal.
        String key = secret == null ? '' : secret.trim();
        String base = appUrl == null ? '' : appUrl.trim();

        List<String> problems = new List<String>();
        if (String.isBlank(key) || key == PLACEHOLDER) {
            problems.add('the Secret is empty or still ' + PLACEHOLDER);
        } else if (key.length() < SECRET_MIN_CHARS) {
            // The message names the minimum and never the secret's own length: it reaches every volunteer's
            // browser, and a short secret's length is a head start on guessing it.
            problems.add('the Secret is shorter than ' + String.valueOf(SECRET_MIN_CHARS) + ' characters');
        }
        // https only: the link carries the signature, and a plain http address would send it unencrypted.
        // No ? or #: this class appends the query itself and the card appends #install after it.
        if (
            String.isBlank(base) ||
            !base.startsWithIgnoreCase('https://') ||
            base.contains('?') ||
            base.contains('#')
        ) {
            problems.add('the App URL is empty, still ' + PLACEHOLDER + ', not https://, or holds a ? or #');
        }
        if (!problems.isEmpty()) {
            throw new NotSetUpException(
                'Hike It Forward is not set up yet: ' +
                String.join(problems, '; ') +
                '. Fix the Hike It Forward Setting record named ' +
                SETTING_NAME +
                ' in Setup, under Custom Metadata Types.'
            );
        }

        // SPEC.md writes the link as APP_URL/?vid=..., so the address ends in exactly one / before the query,
        // whether or not the admin typed one. An address naming a file (.../index.html) would break here; the
        // App URL is the folder the app is served from (README.md, step 2).
        if (!base.endsWith('/')) {
            base += '/';
        }
        String vid = String.valueOf(contactId);
        return base + '?vid=' + vid + '&sig=' + hmacHex(vid, key);
    }

    /**
     * hex(HMAC-SHA256(key = secret, message = message)), lowercase, both read as UTF-8.
     * 'hmacSHA256' is one of the four algorithm names the Apex reference lists for Crypto.generateMac. The
     * toLowerCase() is there because no Salesforce page found says which case EncodingUtil.convertToHex
     * writes. The script and the app both lower-case sig before comparing, so the link works either way, but
     * the test vectors are lowercase.
     */
    @TestVisible
    private static String hmacHex(String message, String secret) {
        Blob mac = Crypto.generateMac('hmacSHA256', Blob.valueOf(message), Blob.valueOf(secret));
        return EncodingUtil.convertToHex(mac).toLowerCase();
    }

    /**
     * The signed-in user's ContactId: set for somebody signed in to the volunteer site (a site member's User
     * record carries the Contact it was made from), null for staff and for a guest. It reads only the running
     * user's own row, so it is not checked against field permissions.
     */
    private static Id runningUsersContactId() {
        if (contactIdForTest != null) {
            return contactIdForTest;
        }
        List<User> me = [SELECT ContactId FROM User WHERE Id = :UserInfo.getUserId() LIMIT 1];
        return me.isEmpty() ? null : me[0].ContactId;
    }

    private static String configuredAppUrl() {
        return appUrlForTest != null ? appUrlForTest : setting()?.App_URL__c;
    }

    private static String configuredSecret() {
        return secretForTest != null ? secretForTest : setting()?.Secret__c;
    }

    /**
     * getInstance on a custom metadata type uses no SOQL query; null when the record is missing. It works for
     * a volunteer who has no access to the type, because the org setting "Restrict access to custom metadata
     * types" does not apply to Apex running in system mode. That rests on Salesforce's Trailhead module on
     * custom metadata manageability, read through a search excerpt 2026-12-11, and is not tested in an org.
     */
    private static Hike_It_Forward_Setting__mdt setting() {
        return Hike_It_Forward_Setting__mdt.getInstance(SETTING_NAME);
    }

    /** The setting is missing, still the placeholder, or unusable. */
    public class NotSetUpException extends Exception {
    }
}
