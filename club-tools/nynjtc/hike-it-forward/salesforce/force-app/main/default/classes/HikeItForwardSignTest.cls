/**
 * Tests for HikeItForwardSign, the link signer for #2102 — Build Hike It Forward, a 2027 thank-you
 * challenge for NY-NJ Trail Conference volunteers.
 *
 * NOT COMPILED, NOT RUN: written on 2026-12-11 in a sandbox with no Salesforce org. The first deploy is the
 * first run.
 *
 * Where the expected signatures come from. Three vectors, each produced outside Salesforce so these tests check
 * Apex against something other than itself:
 *
 *  - RFC 4231 test case 2 (key "Jefe", data "what do ya want for nothing?"): the published HMAC-SHA256 test
 *    vector. Re-computed 2026-12-11 with Node v22.23.5's crypto and with Python 3.13's hmac; both printed the
 *    value the RFC gives.
 *  - A ContactId-shaped vector: key VECTOR_SECRET, message VECTOR_CONTACT_ID, computed 2026-12-11 with
 *    node:crypto (createHmac('sha256', key).update(message).digest('hex'), Node v22.23.5) and cross-checked
 *    with Python 3.13's hmac.new(key, message, hashlib.sha256).hexdigest(). The same Node script signed the
 *    15-character form (VECTOR_SIG_OF_15) and worked out the 18-character ID's last three letters with the
 *    usual 15-to-18 rule (one letter per five characters, marking which are uppercase). Neither the ID nor the
 *    secret belongs to anyone: both are invented.
 *  - A secret of exactly HikeItForwardSign.SECRET_MIN_CHARS (32) characters, added 2026-12-11 with the minimum:
 *    key VECTOR_SECRET_32, message VECTOR_CONTACT_ID, signature VECTOR_SIG_32. Computed 2026-12-11 with
 *    Node v22.23.5's createHmac('sha256', key).update(message).digest('hex') and with Python 3.13.18's
 *    hmac.new(key, message, hashlib.sha256).hexdigest(); both printed the same value. VECTOR_SECRET (41
 *    characters) was already past the minimum, so its vector did not change.
 *
 * A review on 2026-12-11 re-ran the first two vectors' three signatures (RFC4231_HMAC, VECTOR_SIG and
 * VECTOR_SIG_OF_15) and the AAV suffix independently, with Node v22.23.5 (createHmac) and Python 3.13 (hmac),
 * and got the same values. A second review the same day re-ran all four signatures, VECTOR_SIG_32 included,
 * with Node v22.23.5 and Python 3.13.18, and got the same values again.
 *
 * The portal-user test builds a real volunteer login (Account, Contact, community-profile User) and runs as
 * it. An org can refuse to let a test build one: no community profile, a validation rule or required field on
 * Account or Contact, no spare community licence. Rather than fail the deploy on a rule that is the org's and
 * not this code's, that test then stops early and says why in the debug log (a line starting
 * "HikeItForwardSignTest:"). Apex has no way to mark a test skipped, so it shows as a pass: read the log to know
 * which happened. getLaunchUrlSignsTheContactIdItIsGiven covers the same signing through a seam either way.
 */
@IsTest
private class HikeItForwardSignTest {
    private static final String RFC4231_KEY = 'Jefe';
    private static final String RFC4231_DATA = 'what do ya want for nothing?';
    private static final String RFC4231_HMAC = '5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843';

    private static final String VECTOR_CONTACT_ID_15 = '0035e00000AbCdE';
    private static final String VECTOR_CONTACT_ID = '0035e00000AbCdEAAV';
    private static final String VECTOR_SECRET = 'hike-it-forward-test-vector-not-a-real-secret';
    private static final String VECTOR_SIG = '1be5863d46ec8f00874578f88014146197439c046a840591f212acff7ae8f405';
    private static final String VECTOR_SIG_OF_15 = '086fd2f86c06f900a64132563951294852079858f2278eaa8609d51ea66d9cb3';

    // A secret of exactly the minimum, and one a character short of it. Both invented.
    private static final String VECTOR_SECRET_32 = 'hike-it-forward-vector-exactly32';
    private static final String VECTOR_SIG_32 = 'dbe6cc20121ff4a34259fd4fba5fa905bf78afebec2216d0e56f4bf368643657';
    private static final String SECRET_31 = 'hike-it-forward-vector-exact-31';

    private static final String APP_URL = 'https://hikeitforward.example.org/';

    @IsTest
    static void hmacHexMatchesRfc4231TestCase2() {
        Assert.areEqual(RFC4231_HMAC, HikeItForwardSign.hmacHex(RFC4231_DATA, RFC4231_KEY));
    }

    @IsTest
    static void hmacHexMatchesTheContactIdVectorNodeComputed() {
        Assert.areEqual(VECTOR_SIG, HikeItForwardSign.hmacHex(VECTOR_CONTACT_ID, VECTOR_SECRET));
    }

    @IsTest
    static void the15And18CharacterFormsOfOneContactSignDifferently() {
        Assert.areEqual(VECTOR_SIG_OF_15, HikeItForwardSign.hmacHex(VECTOR_CONTACT_ID_15, VECTOR_SECRET));
        Assert.areNotEqual(VECTOR_SIG, VECTOR_SIG_OF_15, 'the script must sign the vid exactly as it arrives');
    }

    @IsTest
    static void signedUrlIsTheAppUrlThenVidThenSig() {
        String url = HikeItForwardSign.signedUrl(APP_URL, VECTOR_SECRET, Id.valueOf(VECTOR_CONTACT_ID));
        Assert.areEqual(APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG, url);
    }

    @IsTest
    static void signedUrlAlwaysCarriesThe18CharacterId() {
        // Given the 15-character form, the link still carries (and signs) the 18-character one, because an
        // Apex Id becomes its 18-character form as a String.
        String url = HikeItForwardSign.signedUrl(APP_URL, VECTOR_SECRET, Id.valueOf(VECTOR_CONTACT_ID_15));
        Assert.areEqual(APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG, url);
    }

    @IsTest
    static void signedUrlAddsTheSlashAnAppUrlWithoutOneIsMissing() {
        String url = HikeItForwardSign.signedUrl(
            'https://hikeitforward.example.org/app',
            VECTOR_SECRET,
            Id.valueOf(VECTOR_CONTACT_ID)
        );
        Assert.areEqual(
            'https://hikeitforward.example.org/app/?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG,
            url
        );
    }

    @IsTest
    static void signedUrlTrimsTheSecretTheWayTheScriptDoes() {
        // apps-script/Code.gs trims its copy of the secret, so a space pasted around it in Setup must not
        // change the signature.
        String url = HikeItForwardSign.signedUrl(APP_URL, '  ' + VECTOR_SECRET + ' ', Id.valueOf(VECTOR_CONTACT_ID));
        Assert.areEqual(APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG, url);
    }

    @IsTest
    static void signedUrlTrimsTheAppUrl() {
        String url = HikeItForwardSign.signedUrl(' ' + APP_URL + '  ', VECTOR_SECRET, Id.valueOf(VECTOR_CONTACT_ID));
        Assert.areEqual(APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG, url);
    }

    @IsTest
    static void signedUrlRefusesThePlaceholderSecret() {
        assertRefused(APP_URL, 'REPLACE_ME', 'Secret');
        assertRefused(APP_URL, '  REPLACE_ME  ', 'Secret');
        assertRefused(APP_URL, 'replace_me', 'Secret');
    }

    @IsTest
    static void signedUrlRefusesAnEmptySecret() {
        assertRefused(APP_URL, null, 'Secret');
        assertRefused(APP_URL, '   ', 'Secret');
    }

    @IsTest
    static void signedUrlRefusesASecretShorterThanTheMinimum() {
        Assert.areEqual(32, HikeItForwardSign.SECRET_MIN_CHARS, 'apps-script/Code.gs refuses below 32 too');
        Assert.areEqual(HikeItForwardSign.SECRET_MIN_CHARS - 1, SECRET_31.length(), 'precondition: one too short');
        assertRefused(APP_URL, SECRET_31, 'shorter than 32 characters');
        // Counted after trimming: spaces pasted around a short secret do not make it long enough.
        assertRefused(APP_URL, '   ' + SECRET_31 + '   ', 'shorter than 32 characters');
        assertRefused(APP_URL, 'x', 'shorter than 32 characters');
    }

    @IsTest
    static void signedUrlSignsWithASecretOfExactlyTheMinimum() {
        Assert.areEqual(HikeItForwardSign.SECRET_MIN_CHARS, VECTOR_SECRET_32.length(), 'precondition: exactly 32');
        String url = HikeItForwardSign.signedUrl(APP_URL, VECTOR_SECRET_32, Id.valueOf(VECTOR_CONTACT_ID));
        Assert.areEqual(APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG_32, url);
    }

    @IsTest
    static void signedUrlRefusesAnAppUrlItCannotSafelyBuildOn() {
        assertRefused('REPLACE_ME', VECTOR_SECRET, 'App URL');
        assertRefused(null, VECTOR_SECRET, 'App URL');
        assertRefused('http://hikeitforward.example.org/', VECTOR_SECRET, 'App URL');
        assertRefused('https://hikeitforward.example.org/?x=1', VECTOR_SECRET, 'App URL');
        assertRefused('https://hikeitforward.example.org/#install', VECTOR_SECRET, 'App URL');
    }

    @IsTest
    static void refusalNeverPrintsTheSecret() {
        try {
            HikeItForwardSign.signedUrl(
                'http://hikeitforward.example.org/',
                VECTOR_SECRET,
                Id.valueOf(VECTOR_CONTACT_ID)
            );
            Assert.fail('an http App URL should have been refused');
        } catch (HikeItForwardSign.NotSetUpException e) {
            Assert.isFalse(e.getMessage().contains(VECTOR_SECRET), e.getMessage());
        }
    }

    @IsTest
    static void refusalNeverEchoesTheAppUrlEitherInCaseTheSecretWasPastedThere() {
        // The refusal reaches every volunteer's browser console. An admin who pasted the secret into the
        // App URL box must not have it printed there.
        try {
            HikeItForwardSign.signedUrl(VECTOR_SECRET, 'REPLACE_ME', Id.valueOf(VECTOR_CONTACT_ID));
            Assert.fail('a secret in the App URL box should have been refused');
        } catch (HikeItForwardSign.NotSetUpException e) {
            Assert.isFalse(e.getMessage().contains(VECTOR_SECRET), e.getMessage());
            Assert.isTrue(e.getMessage().contains('App URL'), e.getMessage());
        }
    }

    @IsTest
    static void getLaunchUrlReturnsNullForAUserWithNoContact() {
        // Whoever runs the tests (the admin deploying) is an internal user, so has no ContactId.
        Assert.isNull(
            [SELECT ContactId FROM User WHERE Id = :UserInfo.getUserId()].ContactId,
            'precondition: tests run as an internal user'
        );
        HikeItForwardSign.appUrlForTest = APP_URL;
        HikeItForwardSign.secretForTest = VECTOR_SECRET;
        Assert.isNull(HikeItForwardSign.getLaunchUrl());
    }

    @IsTest
    static void getLaunchUrlSignsTheContactIdItIsGiven() {
        HikeItForwardSign.contactIdForTest = Id.valueOf(VECTOR_CONTACT_ID);
        HikeItForwardSign.appUrlForTest = APP_URL;
        HikeItForwardSign.secretForTest = VECTOR_SECRET;
        Assert.areEqual(
            APP_URL + '?vid=' + VECTOR_CONTACT_ID + '&sig=' + VECTOR_SIG,
            HikeItForwardSign.getLaunchUrl()
        );
    }

    @IsTest
    static void getLaunchUrlRefusesThePlaceholderWithAMessageTheCardCanRead() {
        HikeItForwardSign.contactIdForTest = Id.valueOf(VECTOR_CONTACT_ID);
        HikeItForwardSign.appUrlForTest = APP_URL;
        HikeItForwardSign.secretForTest = 'REPLACE_ME';
        try {
            HikeItForwardSign.getLaunchUrl();
            Assert.fail('the placeholder secret should have been refused');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('REPLACE_ME'), e.getMessage());
        }
    }

    @IsTest
    static void getLaunchUrlRefusesAShortSecretWithoutPrintingIt() {
        // The message reaches every volunteer's browser console: it names the minimum, never the secret or
        // its length.
        HikeItForwardSign.contactIdForTest = Id.valueOf(VECTOR_CONTACT_ID);
        HikeItForwardSign.appUrlForTest = APP_URL;
        HikeItForwardSign.secretForTest = SECRET_31;
        try {
            HikeItForwardSign.getLaunchUrl();
            Assert.fail('a secret shorter than the minimum should have been refused');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Secret is shorter than 32 characters'), e.getMessage());
            Assert.isFalse(e.getMessage().contains(SECRET_31), e.getMessage());
            Assert.isFalse(e.getMessage().contains(String.valueOf(SECRET_31.length())), e.getMessage());
        }
    }

    @IsTest
    static void getLaunchUrlUsesTheDeployedDefaultRecord() {
        // No setting seams: this reads the real Hike_It_Forward_Setting__mdt record. Straight after a deploy it
        // holds REPLACE_ME and must be refused; once the admin has filled it in it must sign with it. Either
        // way the link is never signed with the placeholder, or with a secret shorter than SECRET_MIN_CHARS.
        // The secret only ever stays inside this test. Both values are trimmed here exactly as
        // HikeItForwardSign.signedUrl trims them.
        HikeItForwardSign.contactIdForTest = Id.valueOf(VECTOR_CONTACT_ID);
        Hike_It_Forward_Setting__mdt deployed = Hike_It_Forward_Setting__mdt.getInstance('Default');
        String secret = deployed?.Secret__c == null ? '' : deployed.Secret__c.trim();
        String appUrl = deployed?.App_URL__c == null ? '' : deployed.App_URL__c.trim();
        Boolean unusable =
            String.isBlank(secret) ||
            secret == 'REPLACE_ME' ||
            secret.length() < HikeItForwardSign.SECRET_MIN_CHARS ||
            String.isBlank(appUrl) ||
            !appUrl.startsWithIgnoreCase('https://') ||
            appUrl.contains('?') ||
            appUrl.contains('#');
        try {
            String url = HikeItForwardSign.getLaunchUrl();
            Assert.isFalse(unusable, 'signed a link with the placeholder or an unusable setting');
            String sig = HikeItForwardSign.hmacHex(VECTOR_CONTACT_ID, secret);
            Assert.isTrue(
                url.endsWith('?vid=' + VECTOR_CONTACT_ID + '&sig=' + sig),
                'the link is not signed with the deployed secret'
            );
        } catch (AuraHandledException e) {
            Assert.isTrue(unusable, 'refused a setting that looks filled in: ' + e.getMessage());
        }
    }

    @IsTest
    static void portalUserGetsTheirOwnSignedLink() {
        List<Profile> communityProfiles = [
            SELECT Id
            FROM Profile
            WHERE UserType IN ('CspLitePortal', 'CustomerSuccess', 'PowerCustomerSuccess', 'PowerPartner')
            ORDER BY Name
            LIMIT 1
        ];
        if (communityProfiles.isEmpty()) {
            System.debug(
                LoggingLevel.WARN,
                'HikeItForwardSignTest: this org has no community profile, so portalUserGetsTheirOwnSignedLink did ' +
                'not run; getLaunchUrlSignsTheContactIdItIsGiven covers the signing.'
            );
            return;
        }

        User volunteer;
        try {
            volunteer = makeVolunteerLogin(communityProfiles[0].Id);
        } catch (DmlException e) {
            System.debug(
                LoggingLevel.WARN,
                'HikeItForwardSignTest: this org would not let the test create a volunteer login (' +
                e.getMessage() +
                '), so portalUserGetsTheirOwnSignedLink did not run; getLaunchUrlSignsTheContactIdItIsGiven ' +
                'covers the signing.'
            );
            return;
        }

        HikeItForwardSign.appUrlForTest = APP_URL;
        HikeItForwardSign.secretForTest = VECTOR_SECRET;
        String url;
        Test.startTest();
        System.runAs(volunteer) {
            url = HikeItForwardSign.getLaunchUrl();
        }
        Test.stopTest();

        String vid = String.valueOf(volunteer.ContactId);
        Assert.areEqual(APP_URL + '?vid=' + vid + '&sig=' + HikeItForwardSign.hmacHex(vid, VECTOR_SECRET), url);
    }

    private static void assertRefused(String appUrl, String secret, String expectedProblem) {
        try {
            HikeItForwardSign.signedUrl(appUrl, secret, Id.valueOf(VECTOR_CONTACT_ID));
            Assert.fail('should have refused App URL "' + appUrl + '" with this secret');
        } catch (HikeItForwardSign.NotSetUpException e) {
            Assert.isTrue(e.getMessage().contains(expectedProblem), e.getMessage());
        }
    }

    /**
     * A volunteer login the way the volunteer site has them: a User on a community profile, tied to a
     * Contact. The Contact's Account needs an owner with a role before a community user can be made on it.
     * The role and owner are inserted inside System.runAs as the running user, and the Account, Contact and
     * login inside System.runAs as the owner. Salesforce's "Mixed DML Operations in Test Methods" uses runAs
     * blocks this way so that setup records (User, UserRole) and ordinary records can share one test. That
     * page also says the mixed DML error can still occur inside runAs. If it does here, it arrives as the
     * DmlException the caller turns into a logged early return.
     */
    private static User makeVolunteerLogin(Id communityProfileId) {
        String suffix = String.valueOf(Math.abs(Crypto.getRandomInteger()));

        Profile admin = [
            SELECT Id
            FROM Profile
            WHERE UserType = 'Standard' AND PermissionsModifyAllData = TRUE
            ORDER BY Name
            LIMIT 1
        ];
        User owner = newUser('hifowner', suffix, admin.Id);
        User me = [SELECT Id FROM User WHERE Id = :UserInfo.getUserId()];
        System.runAs(me) {
            UserRole ownerRole = new UserRole(
                Name = 'Hike It Forward test owner ' + suffix,
                DeveloperName = 'Hike_It_Forward_test_owner_' + suffix
            );
            insert ownerRole;
            owner.UserRoleId = ownerRole.Id;
            insert owner;
        }

        User volunteer;
        System.runAs(owner) {
            Account club = new Account(Name = 'Hike It Forward test account ' + suffix, OwnerId = owner.Id);
            insert club;
            Contact person = new Contact(
                FirstName = 'Hike It',
                LastName = 'Forward Test ' + suffix,
                AccountId = club.Id,
                Email = 'hike-it-forward-volunteer-' + suffix + '@example.com'
            );
            insert person;
            volunteer = newUser('hifvol', suffix, communityProfileId);
            volunteer.ContactId = person.Id;
            insert volunteer;
        }
        return volunteer;
    }

    private static User newUser(String alias, String suffix, Id profileId) {
        return new User(
            Alias = alias,
            Email = 'hike-it-forward-' + alias + '-' + suffix + '@example.com',
            Username = 'hike-it-forward-' + alias + '-' + suffix + '@example.com',
            LastName = 'Hike It Forward Test',
            ProfileId = profileId,
            EmailEncodingKey = 'UTF-8',
            LanguageLocaleKey = 'en_US',
            LocaleSidKey = 'en_US',
            TimeZoneSidKey = 'America/New_York'
        );
    }
}
