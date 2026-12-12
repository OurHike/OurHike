// The Highlands Trail as a main trail, on a phone at z6 over New Jersey and
// the Hudson Highlands (#2104).
//
// WHAT CHANGED. **#2104 — Draw the Highlands Trail as a main trail, beside
// the A.T. and the Long Path**: the maintainer decided by poll on 2026-12-12
// that NYNJTC's Highlands Trail joins map/style.ts's PRIMARY_TRAIL_SOURCES.
// Before this change it drew as a thin dashed red context line with no
// badge. After it, with blaze colours off (the shipped default), it is a
// solid red line at the A.T.'s weight wearing a badge that reads "Highlands
// Trail".
//
// WHAT THE BADGE SHOULD LOOK LIKE: the plate and the name, with NO marker.
// No Highlands Trail mark is cleared to ship, so map/trailBadges.ts's
// BADGE_MARK_BY_SOURCE has no row for it - the first BADGE_SOURCES badge with
// an empty slot. It is not the first markless plate on the map: five trails
// map/longTrailNames.ts badges by name already draw one, and
// mountains-to-sea-badge.mjs photographs one of them. A marker here would be
// a defect. The name is "Highlands Trail" although the data says
// "Highlands": lib/trails.ts's STEWARD_NAMES_BY_SOURCE has why.
//
// WHERE THE CAMERA POINTS, MEASURED against production release 2026-10-17-2's
// network_overview.geojson (read 2026-12-12): the Highlands Trail's one
// sketch feature spans lon -75.191..-73.992 and lat 40.594..41.444. The
// centre is that extent's midpoint. z6 because the badge layer stops at
// POI_PIN_MIN_ZOOM = 7 (exclusive) - mountains-to-sea-badge.mjs explains why
// a z7 or z8 frame shows no badge at all. At z6 a 390 px phone spans about
// 4.3 degrees of longitude, so the A.T.'s badge and the Long Path's should
// be in frame beside it.
//
// WHAT THIS FRAME IS FOR, beyond the badge: #2104 lists as @unvalidated how
// a third thick line and a third badge read where the A.T. already draws.
// This is that frame. If one of the three badges is missing, a collision is
// the first thing to rule out (map/trailsInView.ts drops a badge with no
// clear position rather than stacking it).
//
// WHAT IT CANNOT SHOW WELL: the line's new weight. A local render of this
// camera against production release 2026-10-17-2 (2026-12-12, outside CI)
// drew the park trails of northern New Jersey as heavy red patches at z6,
// and the Highlands Trail's line was hard to pick out among them before or
// after. The width change reads plainly at z10-z12, where no badge draws.
//
// Nothing here reaches an account, anybody's reports or photos, a dispersed
// campsite at a readable zoom, or a real location fix - the four things
// .claude/skills/pr-screenshot/SKILL.md says must never appear in a shot. At
// z6 nothing is readable but public ground and place names.
export const caption =
  'The Highlands Trail on a phone at z6 over New Jersey and the Hudson Highlands, blaze colours off. Look for the new badge that reads "Highlands Trail" with no marker (no Highlands Trail mark is cleared to ship), beside the A.T.’s and the Long Path’s badges. Before #2104 the Highlands Trail had no badge. Its line now draws at the A.T.’s weight, but at this zoom it is hard to pick out from the park trails massed around it.'
export const alt =
  'The map screen over northern New Jersey and the lower Hudson valley at zoom 6, dense with red trail lines. Near the middle are three paper badges: "Long Path" and "Appalachian Trail", each with its emblem, and "Highlands Trail" with no emblem.'

/** The same figure mountains-to-sea-badge.mjs and long-distance-trails.mjs
 *  settled on for a frame this wide. */
export const wait = 8000

export default async function drive(page) {
  // lib/cameraMemory.ts's contract: { center: [lon, lat], zoom }, seeded the
  // way mountains-to-sea-badge.mjs does.
  await page.evaluate(() => {
    sessionStorage.setItem(
      'ourhike:camera',
      JSON.stringify({ center: [-74.59, 41.02], zoom: 6 }),
    )
  })
  await page.reload({ waitUntil: 'load' })

  // First run stays skipped across the reload: scripts/screenshot.mjs's
  // skipFirstRun installs it through an init script on the context.
  await page.getByRole('tab', { name: 'Map' }).click()
  await page.getByRole('region', { name: /trail map/i }).waitFor()
}
