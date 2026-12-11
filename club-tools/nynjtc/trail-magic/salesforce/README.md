# Trail Magic Challenge: the volunteer dashboard component

**For the Trail Conference's Salesforce admin.** This folder is the one thing the Trail Magic Challenge asks of
Salesforce: a small card on the volunteer dashboard with two buttons.

- **Open the challenge** opens the Trail Magic Challenge app in a new tab, already knowing which volunteer it is.
- **Add to my phone** opens the same app at its install help.

The Trail Magic Challenge is a thank-you for volunteers, March 1 to October 1, 2027. In the OurHike repository
it is issue **#2102 — Build the Trail Magic Challenge, a 2027 thank-you challenge for NY-NJ Trail Conference
volunteers**. The app, and the Google Sheet that keeps volunteers' entries, are run by the organiser, not by
Salesforce.

## What it adds to your org

| Item | What it is |
|---|---|
| `trailMagicCard` | Lightning Web Component. Experience Builder lists it as **Trail Magic Challenge**. |
| `TrailMagicSign` | Apex class. Builds the signed link for whoever is signed in. |
| `TrailMagicSignTest` | Its tests. |
| `Trail_Magic_Setting__mdt` | Custom metadata type with two fields, **App URL** and **Secret**, and one record, **Default**. |

It writes nothing to Salesforce, makes no callouts, and needs no Trusted URL, remote site setting or new object
beyond the setting above. The only thing that leaves Salesforce is the volunteer's Contact ID, in the link they
tap.

## Before you start

From the organiser, sent privately (not in a shared ticket, a group email or a chat channel):

- **App URL**: where the app lives. It starts with `https://`.
- **Secret**: a long random string of letters and digits, at least 32 characters. The organiser's Google Sheet
  script holds the same one, and the two must match exactly.

You will need System Administrator on the org, the Salesforce CLI (`sf`, from
https://developer.salesforce.com/tools/salesforcecli), and this folder (`club-tools/nynjtc/trail-magic/salesforce`
in the OurHike repository, or a zip of it from the organiser).

## Install

1. **Deploy this folder.** Into a sandbox first if you have one, then production. From inside this folder:

   ```
   sf org login web --alias nynjtc
   sf project deploy start --source-dir force-app --target-org nynjtc --test-level RunSpecifiedTests --tests TrailMagicSignTest
   ```

   For a sandbox, add `--instance-url https://test.salesforce.com` to the login line. `RunSpecifiedTests` runs
   only this component's tests, which production deploys need.

2. **Fill in the two values.** In Setup, search Quick Find for **Custom Metadata Types**. Next to **Trail Magic
   Setting**, click **Manage Records**, then **Edit** on **Default**.
   - **App URL**: paste the address the organiser sent.
   - **Secret**: paste it exactly, with no spaces before or after.

   Save. Both arrive as `REPLACE_ME`, and until both are replaced the card says "The challenge link is not ready
   yet." instead of showing its buttons.

3. **Let volunteers use the component.** In Setup, open **Profiles**, then the profile your volunteer site's
   members have. Under **Enabled Apex Class Access**, click **Edit**, add **TrailMagicSign**, and save. If members
   have more than one profile, do each one, or add the class to a permission set they all have. Salesforce checks
   this access every time the card asks for a link, so without it every volunteer sees "not ready yet".

4. **Put the card on the dashboard.** In Setup, open **Digital Experiences**, then **All Sites**, and click
   **Builder** next to the volunteer site. Open the dashboard page. In the **Components** panel, under **Custom
   Components**, drag **Trail Magic Challenge** onto the page. **Minimum height** is optional: leave it at 0, or
   set it to line the card up with what is beside it.

   In Builder the card says "Your challenge link shows here when you are signed in as a volunteer." That is
   expected: you are signed in as staff.

5. **Publish.** Click **Publish** in Builder.

6. **Check it as a volunteer.** Open a volunteer's Contact (a test volunteer, if you have one) and use **Log in
   to Experience as User**, where your org allows it. The dashboard should show the card with two buttons. Click
   **Open the challenge**: the app should open in a new tab with no banner saying it is a demo.

Then tell the organiser it works.

## How long it takes

Roughly 30 to 60 minutes for an admin who has deployed source with the Salesforce CLI before, plus installing the
CLI if not. **@unvalidated**: nobody has done these steps yet. The figure is a guess from counting them (six, two
of which wait on Salesforce: the deploy's test run and the publish), not a timing. The organiser would like to
hear how long it really took.

## If something is wrong

| What you see | Why | What to do |
|---|---|---|
| "The challenge link is not ready yet." | App URL or Secret still says `REPLACE_ME`; the Secret is shorter than 32 characters (anyone holding one volunteer's link can test guesses at the secret offline, and a short one takes fewer); the App URL does not start with `https://` or contains `?` or `#`; or the volunteer's profile has no access to `TrailMagicSign`. | Steps 2 and 3. For a short Secret, ask the organiser for a new one (they make it with `openssl rand -hex 32`, 64 characters) and change it in both places. Your browser's developer console shows a line starting `Trail Magic Challenge card:` with the reason. |
| "Your challenge link shows here when you are signed in as a volunteer." | You are signed in as staff, who have no Contact. | Nothing: check as a volunteer (step 6). |
| The organiser says your volunteers' entries are being refused. | The Secret here and the organiser's copy differ. Spaces before or after it do not matter: both sides trim them. | Paste the secret again and ask the organiser to check theirs. |
| The app opens from **Open the challenge** but says it is a demo. | The app did not keep the volunteer's ID from the link. That happens on the app's side, not in Salesforce. | Tell the organiser which phone or browser it was. |
| The deploy stops on a `TrailMagicSignTest` failure. | This code has not been compiled before (see the last section). | Send the organiser the test's name and its message. |

## Worth knowing

**Deploying this folder again resets both values to `REPLACE_ME`.** The card then says "not ready yet" (it
refuses to sign with the placeholder, rather than handing out links anybody could forge) until you repeat step 2.
To redeploy only the code, leave the setting record out:

```
sf project deploy start --source-dir force-app/main/default/classes --source-dir force-app/main/default/lwc --target-org nynjtc --test-level RunSpecifiedTests --tests TrailMagicSignTest
```

Republish the site after any redeploy (step 5). This site runs on Salesforce's Lightning Web Runtime (its login
page did on 2026-12-11), and an LWR site keeps serving the component code it had when last published.

**Who can read the secret.** The setting is marked Protected, but Protected does nothing here. Salesforce's Apex
reference (the `CustomMetadata` class page) says a protected custom metadata type behaves like a public one
outside a managed package, and this folder is not a managed package. So any admin who can see custom metadata in
Setup can read the secret. The org setting **Restrict access to custom metadata types**, under Setup → Schema
Settings, controls who can read it through the API. With it on, only users with Customize Application, or with
access to this type granted through a profile or permission set, can read it that way. `TrailMagicSign` still
reads it either way, because the setting does not apply to Apex. That paragraph rests on search excerpts of
Salesforce's documentation and Trailhead read on 2026-12-11, not on a test in your org (**@unvalidated**). This
much protection fits what the secret guards. The challenge runs on the honour system, and the secret exists so
nobody can enter a volunteer under another person's ID by typing it. It is not meant to stop a determined
attacker.

**Changing the secret.** Change it here and in the organiser's script at the same time. The card asks Salesforce
for a fresh link every time it is shown, so it uses the new secret straight away. The app saves the link the
first time a volunteer opens it, and a link from the dashboard replaces whatever it saved before. So after a
change, each volunteer has to open the challenge from the dashboard once more before their entries are
accepted. On an iPhone, the app added to the home screen may keep its own saved copy. If so, it would need adding
again. Nobody has checked this (**@unvalidated**).

**Why a link, and not the app inside the page.** An earlier plan showed the app inside the card. That would have
added a second ask (the app's address in Trusted URLs, allowed as a frame source) and risks three breakages
nobody has tested (**@unvalidated**): browsers keep a framed page's saved data apart from the same page opened
directly, so the volunteer's ID could be missing from the app on their phone; a phone offers to install the page
it is showing, which would be the portal, not the app; and frames are where Salesforce's mobile app is least
predictable. A plain link avoids all of that, and the setting it would have needed.

**The portal-user test.** One test in `TrailMagicSignTest` builds a sample volunteer login (an Account, a Contact
and a User on a community profile) and checks the link it gets. Some orgs will not let a test build one: no
community profile, a validation rule or required field on Account or Contact, no spare community licence. Rather
than stop your deploy over a rule that is yours and not this component's, that test then ends early, and it still
counts as passed, because Apex cannot mark a test skipped. The debug log says which happened, in a line starting
`TrailMagicSignTest:`. Another test covers the same signing either way.

**Nothing here has been compiled or run.** It was written on 2026-12-11 without access to any Salesforce org: the
XML was checked for well-formedness and the JavaScript for syntax, and the expected signatures in the tests were
computed outside Salesforce (with Node's and Python's HMAC libraries, and RFC 4231's published example). A
second pass the same day recomputed every expected signature and checked the code against search excerpts of
Salesforce's documentation. Salesforce's documentation site refused direct reads from that sandbox. The first
deploy, to a sandbox if you have one, is the first time Salesforce compiles it.
