// The through-route badge: the trail's registry mark plus its name, drawn
// once per line in view (#1283).
//
// WHAT IT ANSWERS. The opening camera drew every published trail as a solid
// thread in its blaze hue and named none of them - map/trailLabels.ts's
// floor was the pins' z9, and its filter deliberately never names a
// through-route, because the header already does. That is right for a map
// whose one line the header names, and wrong the moment the map holds a
// country's worth of lines: the A.T. is then one thread among hundreds and
// nothing on the sheet says which. The maintainer's design handoff
// (2026-09-08, chosen from six drawn directions) gives a through-route ONE
// badge in view - mark, plate, name - and gives everything else a name set
// along its own line. A trail carries a badge or an along-line name, never
// both; TRAIL_LABEL_FILTER over there is the other half of that sentence.
//
// WHY THE BADGE IS NOT `symbol-placement: line-center` ON THE TRAIL LAYER.
// That is the layer specification the handoff writes, and it does not do
// what the handoff wants it for: MapLibre places a line-center symbol at the
// centre of each feature IN EACH TILE (symbol_layout.ts, "No clipping,
// multiple lines per feature"), and a GeoJSON source is tiled internally.
// The A.T. across a z12 screen is three or four tile-clipped pieces, so it
// would wear three or four badges - the repetition down the corridor that
// the along-line layer already refuses for this very trail. So the badge is
// a symbol on a POINT SOURCE, and map/trailsInView.ts computes the points:
// one per named through-route on screen, on a vertex of its longest visible
// piece, recomputed as the camera settles. One badge per line, because the
// data says so rather than because the placer happened to.
//
// WHAT THE DATA CANNOT DO YET, written down the way map/labelLadder.ts
// writes down its junction rung. `trail_id` is not published on a trail
// feature - features/SOURCE_REGISTRY.md's field map is what would introduce
// it - so the mark is keyed off `source` instead: `centerline` is the A.T.
// and takes the ATC mark. EVERY OTHER SOURCE DRAWS NO MARK AT ALL, and the
// badge is the plate and the name. Until 2026-09-29 it fell through to an
// OurHike-drawn blaze chip, which put a generated shape where an
// organisation's identity goes - the one thing sources.json's `org_marks`
// block says must never be approximated. pipeline/reference/trail_marks.json
// holds the 35 steward marks found for these trails and what each needs
// before it could ship. When a `trail_id` arrives, BADGE_MARK_BY_SOURCE
// becomes a lookup against the registry and nothing else here changes.
//
// WHERE TO SEE THAT CHANGE, since the answer moved twice. When it was made,
// BADGE_SOURCES and BADGE_MARK_BY_SOURCE held the same two sources, so every
// badge was a trail that HAD a mark and the empty slot showed nowhere. Two
// roads have reached it since. map/longTrailNames.ts badges a line by its
// published NAME (#1543), and 5 of the 22 trails that table names have no
// steward marker (its SLUGS_WITH_A_STEWARD_MARKER says which) - so those
// badges are already the plate and the name. And BADGE_SOURCES grew a third
// source with no mark: NYNJTC's Highlands Trail, under **#2104 — Draw the
// Highlands Trail as a main trail, beside the A.T. and the Long Path**
// (the maintainer's poll, 2026-12-12). pipeline/reference/trail_marks.json
// records no Highlands Trail mark cleared to ship, so it gets no
// BADGE_MARK_BY_SOURCE entry, and it is the first badge drawn off the SOURCE
// list with an empty slot - in New Jersey and the Hudson Highlands, beside
// the A.T.'s and the Long Path's marked ones. The fitted draw in markFitBox
// is still invisible: all four registry marks are square or all but
// (at-logo.png and the two SVGs are exactly 1:1; lp-logo.png is 150x151, so
// 1.007:1), so fitting and filling render identically today. That is
// exactly why a filling draw survived unnoticed, and why both changes are
// guarded by tests rather than by a picture.
//
// WHEN THE PILL HAS NO ROOM, THE MARK STANDS ALONE. The fourth preview frame
// over Harriman is the reason: with the anchor in the clear and the pins in
// view, no vertex of the A.T. had a free 230 px strip for the full plate -
// shelters, campsites and springs sit a thumb's width apart along that
// stretch - and a badge whose every position collides is dropped whole. The
// design handoff's frame `3c` drew an unselected trail wearing its bare mark
// on the line, "24 px so a gloved thumb still hits it", and rejected it as
// the default because the name is what makes a badge findable. As the
// FALLBACK it is exactly right: map/trailsInView.ts searches for room for the
// full plate first and for the mark's small plate second, writes which it
// found on the feature (BADGE_FIT_PROPERTY), and the layer sets the name or
// not accordingly. A tap on either opens the line's sheet with the full
// name. Never nothing, on the screen the badge was designed for.
//
// The pill. MapLibre cannot draw a rectangle behind an icon-and-text
// pair from a style spec alone, and the handoff's preferred answer is the one
// built here: one stretchable plate image (a 9-slice pill) fitted to the text
// with `icon-text-fit`, and the mark carried INSIDE the text as an image
// section of a `format` expression - so mark, plate and name are one symbol,
// one collision box, one placement decision. The alternative (compositing a
// raster per trail) would re-rasterise the name whenever the sheet's ink
// changed; here the ink is a paint property and the plate is two images, one
// per sheet family, swapped in attachMapAppearance like every other colour.

import type { LayerSpecification } from '@maplibre/maplibre-gl-style-spec'
import type { Map as MapLibreMap } from 'maplibre-gl'
import { TRAILS } from '../lib/trails'
import { longTrailHasMarker } from './longTrailNames'
import { LABEL_TIER } from './labelLadder'
import { sheetVariant, type SheetAppearance } from './sheets'
import { CHOSEN_SYSTEM_SOURCES, nearbyTrailOpacityExpression } from './nearbyTrails'
import { POI_PIN_MIN_ZOOM } from './poiIds'
import { parseHex, POI_PIN_PIXEL_RATIO, type PoiIconImage } from './poiIcons'
import { whenStyleReady } from './styleReady'

export const TRAIL_BADGE_SOURCE_ID = 'trail-badges'
export const TRAIL_BADGE_LAYER_ID = 'trail-badge'

/**
 * Who earns a badge: the through-routes. map/style.ts's PRIMARY_TRAIL_SOURCES,
 * restated for the reason map/trailLabels.ts restates THROUGH_ROUTE_SOURCES -
 * style.ts imports this module, so importing it back is a cycle.
 * trailBadges.test.ts imports both and fails if they drift. Literal source
 * keys rather than style.ts's CENTERLINE_SOURCE/LONG_PATH_SOURCE for the
 * same cycle reason.
 *
 * A badge is a claim that the line is a destination, so exactly the tier the
 * map already keys width and sort order off wears one. That is what keeps the
 * badge count roughly constant as networks are added: a state park's forty
 * trails add forty fine lines and forty along-line names, and no badges.
 * The Long Path joined this tier at #1307, the first source promoted off
 * export_nearby_trails.py's write_overview naming it below the seam. The
 * Highlands Trail joined at #2104, and is the first entry here with no
 * BADGE_MARK_BY_SOURCE row - the header's "WHERE TO SEE THAT CHANGE" says
 * why, and trailBadges.test.ts holds that it stays markless.
 *
 * AND THIS LIST IS WHAT "LONG-DISTANCE TRAIL" MEANS TO THE MAP (#1586): "Long
 * trails are those named with pills showing" - the maintainer, 2026-09-18 -
 * so the A.T.'s prominence below the seam (map/style.ts's
 * NETWORK_OVERVIEW_CASING_LAYER_ID) follows the badge, not the data's
 * `through_route` flag, which names 142 features on the pinned release's
 * sketch. A trail earns both by joining here.
 */
export const BADGE_SOURCES: readonly string[] = [
  'centerline',
  'nynjtc_long_path',
  'nynjtc_highlands_trail',
]

/**
 * Which registry mark a source wears - the gap named in the header. Keyed
 * off `source` because nothing publishes a `trail_id`; `centerline` is ATC's
 * centerline feed, which is the A.T., and `nynjtc_long_path` is NYNJTC's
 * Long Path feed (#1307) - both in lib/trails.ts. A source with no entry
 * draws no mark at all, and `nynjtc_highlands_trail` deliberately has none
 * (#2104): no Highlands Trail mark is cleared to ship
 * (pipeline/reference/trail_marks.json holds no row for it), and
 * sources.json's `org_marks` block says an organisation's mark is never
 * approximated. Adding one here is a decision about NYNJTC's identity, not
 * a gap to fill.
 */
export const BADGE_MARK_BY_SOURCE: Readonly<Record<string, string>> = {
  centerline: TRAILS.AT.id,
  nynjtc_long_path: TRAILS.LP.id,
}

/** The badge image id for a long trail's own marker, which is registered
 *  from lib/stewardMarks.ts rather than from the registry. Separate from
 *  TRAILS' ids so the two can never collide in the sprite. */
export function stewardMarkImageId(slug: string): string {
  return `trail-mark-steward-${slug}`
}

/**
 * Which image a badge draws: the registry's mark where the SOURCE has one,
 * otherwise the steward's own marker for the TRAIL (#1543).
 *
 * Source first, deliberately. `centerline` is the A.T. and carries the
 * marker the repo owner supplied; a USFS segment spelled "APPALACHIAN TRAIL"
 * resolves to the same trail through map/longTrailNames.ts, and both must
 * draw the one mark rather than two different files depending on which feed
 * the nearest piece came from.
 */
export function badgeMarkImageId(
  source: string,
  longTrail: string | null | undefined,
): string | null {
  const registry = trailMarkImageId(source)
  if (registry !== null) return registry
  // FALSY RATHER THAN `=== null`, because the first version of this line was
  // `longTrail === null` and a feature built without the field asked the
  // sprite for `trail-mark-steward-undefined` - an id nothing holds, so the
  // badge silently lost its slot rather than failing anywhere visible. The
  // empty string is refused for the same reason.
  if (!longTrail || !longTrailHasMarker(longTrail)) return null
  return stewardMarkImageId(longTrail)
}

/**
 * Which sources a badge tap TAKES (#1306) - deliberately narrower than
 * BADGE_MARK_BY_SOURCE above, and not derived from its keys. Every takeable
 * source needs a mark, but not every marked source is takeable yet: #1307
 * named and badged the Long Path without making it takeable, because taking
 * a trail is a claim about mileage, elevation and position
 * (lib/hikes.ts's trailHasMileAxis, #1317) that only the A.T. can back
 * today. Kept as its own list so the NEXT source to earn a mark does not
 * have to reopen trailIdForSource to stay unmeasurable.
 */
const TAKEABLE_SOURCES: ReadonlySet<string> = new Set(['centerline'])

/** The mark's image id, or null where the source has no mark to draw. */
/**
 * The registry trail a badge's source stands for, or null - what a tap on
 * the badge TAKES (#1306). Reads the same mark lookup the badge draws from,
 * so a badge can never be taken as one trail and drawn with another's mark,
 * but gates on TAKEABLE_SOURCES first, so a marked-but-unmeasurable source
 * (the Long Path, today) is never taken by a tap that only meant to open its
 * sheet.
 */
export function trailIdForSource(source: string | null | undefined): string | null {
  if (source === null || source === undefined || !TAKEABLE_SOURCES.has(source))
    return null
  return BADGE_MARK_BY_SOURCE[source] ?? null
}

/**
 * The name the registry gives a marked source, or null - what a badge prints
 * when the DATA carries no name (#1374, the maintainer's frame of
 * 2026-09-11).
 *
 * THE SKETCH BELOW THE SEAM IS THE CASE THIS EXISTS FOR. Under
 * POI_PIN_MIN_ZOOM the other organizations' trails draw from one coarse file
 * (lib/config.ts's NETWORK_OVERVIEW_KEY), and the copy in the bucket carries
 * `source`, `blaze_color` and `trail_status` and nothing else - 38 features,
 * none of them named, read live 2026-09-11. export_nearby_trails.py's
 * write_overview has named its qualifying trails since #1307, and its test
 * pins that; the artifact is simply older than the exporter, because the
 * publish that would refresh it is held back with the network file it
 * sketches (two New Jersey sources carry `reaches_hikers: false` since
 * #1293). So the Long Path drew below the seam with no name, and
 * map/trailsInView.ts's `if (name === null) continue` left it unbadged and
 * off the "Trails in view" list, while the A.T. beside it kept both - the
 * A.T. draws from its own file, which is named at every zoom.
 *
 * NAMING IT FROM THE REGISTRY IS THE SAME CLAIM THE MARK ALREADY MAKES. The
 * badge's mark is keyed off `source` through BADGE_MARK_BY_SOURCE above,
 * because nothing publishes a `trail_id` (this file's header). A source in
 * that table has already been declared to BE one registry trail; taking that
 * trail's name from lib/trails.ts when the feature carries none says nothing
 * the mark did not. It fires for exactly the two sources in that table, so no
 * unnamed haze gains a name: the forty fine lines of a state park have no
 * entry and stay unnamed, which is what keeps them out of the list.
 *
 * THE DATA'S NAME ALWAYS WINS where there is one, which is why this is a
 * fallback and not a lookup: this answers "the data gave us nothing", never
 * "the data gave us something we would rather it hadn't". In practice it
 * never fires for `centerline` at all - the A.T.'s own file carries names at
 * every zoom - and it is written to be correct if it did.
 *
 * WHICH IS A DIFFERENT QUESTION FROM WHAT THE BADGE PRINTS, and until
 * 2026-09-16 this paragraph ran the two together: it said ATC's
 * "Appalachian National Scenic Trail" was "what a hiker reads on the badge
 * today and that does not change". It changed - the maintainer asked for the
 * app to say "Appalachian Trail" - but not here. map/trailsInView.ts passes
 * every name, this fallback's included, through lib/trails.ts's
 * displayTrailName on its way to the badge and the legend. The rename lives
 * in one table there; this function still only ever answers for a feature
 * that arrived with no name at all.
 */
export function registryNameForSource(source: string | null | undefined): string | null {
  const trail =
    source === null || source === undefined ? undefined : BADGE_MARK_BY_SOURCE[source]
  return trail === undefined ? null : (TRAILS[trail]?.name ?? null)
}

export function trailMarkImageId(source: string | null | undefined): string | null {
  const trail =
    source === null || source === undefined ? undefined : BADGE_MARK_BY_SOURCE[source]
  return trail === undefined ? null : `trail-mark-${trail}`
}

/**
 * Every mark is registered twice: with the gap to the name baked
 * in, for the full badge, and bare, for the mark-only plate - where a gap
 * would be paper with nothing after it. This is the bare twin's id.
 */
export function bareImageId(id: string): string {
  return `${id}-bare`
}

/** Which form a badge takes - see the header. Written on the feature by
 *  map/trailsInView.ts, read by the layer's `text-field`. */
export type BadgeFit = 'full' | 'mark'
export const BADGE_FIT_PROPERTY = 'fit'

/** Which side of its vertex the badge sits - one of TRAIL_BADGE_ANCHORS,
 *  chosen by map/trailsInView.ts and read by the layer's `text-anchor`.
 *  The placer's, not the engine's: see the layout below. */
export const BADGE_ANCHOR_PROPERTY = 'anchor'

/*
 * THE GEOMETRY - the only invented numbers in the handoff, listed there under
 * "Design tokens". Every colour is an existing token; these sizes are the
 * badge's own.
 */

/** The mark's side, CSS px. */
export const TRAIL_BADGE_MARK_SIZE = 18
/** Between the mark and the name. Baked into the mark image as transparent
 *  columns rather than typed as spaces in the text, so it is the same width
 *  in every font and at every letter-spacing. */
export const TRAIL_BADGE_MARK_GAP = 10
/** The plate is the mark plus four px of paper above and below it. */
export const TRAIL_BADGE_PLATE_HEIGHT = TRAIL_BADGE_MARK_SIZE + 8
export const TRAIL_BADGE_PLATE_BORDER = 1
/** [top, right, bottom, left]: how far the plate's CONTENT extends past the
 *  text block. The border sits outside the content, so the visible paper is
 *  one px more on every side - 4 left of the mark, 10 right of the name, and
 *  a plate exactly TRAIL_BADGE_PLATE_HEIGHT tall. */
export const TRAIL_BADGE_TEXT_FIT_PADDING: readonly [number, number, number, number] = [
  3, 9, 3, 3,
]
export const TRAIL_BADGE_TEXT_SIZE = 12

/**
 * Where the plate may sit around its vertex, in the order the placer tries
 * them (#1283). THE PLACER'S LIST, NOT THE LAYER'S, since the review of
 * #1374: the layer draws the one anchor map/trailsInView.ts writes on the
 * feature (BADGE_ANCHOR_PROPERTY) rather than trying these itself - see
 * `text-anchor` in the layout below for why it may not.
 *
 * ONE POSITION WAS NOT ENOUGH, and the first preview frame is the evidence:
 * over Harriman at z12 the A.T.'s badge anchored beside a water pin, pins
 * are placed first (they are later layers), and a symbol whose only
 * position collides is dropped whole - the map's one badge, gone, on
 * exactly the screen it was designed for. Reproduced in a stand-alone
 * MapLibre render with a synthetic pin at the anchor (2026-09-08), and
 * fixed there by exactly this list: the placer tries each anchor in turn
 * and keeps the first that neither collides nor leaves the screen.
 *
 * `left` first - the plate to the right of the vertex with the mark
 * nearest the line, the prototype's own layout - then the mirror, then
 * above and below, then the diagonals. Eight positions is what the
 * prototype's three (0.5, 0.3, 0.7 along the line) become when the anchor
 * is a point rather than a fraction of a path.
 */
export const TRAIL_BADGE_ANCHORS: readonly string[] = [
  'left',
  'right',
  'top',
  'bottom',
  'top-left',
  'top-right',
  'bottom-left',
  'bottom-right',
]

/** How far the text block sits from its vertex, in ems of the text size:
 *  a few pixels, so the plate reads as attached to the line rather than
 *  centred on it, and the mark is never drawn over the very vertex it
 *  claims. Measured on the stand-alone render above at 0.5 and eased in. */
export const TRAIL_BADGE_RADIAL_OFFSET = 0.3

/**
 * The plate's two faces - one per sheet family - and the ink on each.
 *
 * Day: `--paper-0` at 95% with a border between `--border-1` and
 * `--border-2`, text `--fg-1`; the handoff's tokens, matching the phone's
 * own plate over the map. Night: the dark theme's raised surface (`--ink-850`)
 * at the same 95%, its `--border-1`, and `--fg-1` as the dark theme resolves
 * it (`--bone-100`). A paper pill on a night sheet would be the brightest
 * thing on the screen, which is the one property a badge must not have.
 */
export const TRAIL_BADGE_PLATE_DAY = {
  id: 'trail-badge-plate-day',
  fill: '#fffdf7',
  fillAlpha: 0.95,
  border: '#d8d1bd',
  text: '#2b2620',
} as const
export const TRAIL_BADGE_PLATE_NIGHT = {
  id: 'trail-badge-plate-night',
  fill: '#1c1a15',
  fillAlpha: 0.95,
  border: '#332f26',
  text: '#ece7db',
} as const

function plateFor(appearance: SheetAppearance) {
  return sheetVariant(appearance).dark ? TRAIL_BADGE_PLATE_NIGHT : TRAIL_BADGE_PLATE_DAY
}

/** Which plate image the layer draws under an appearance. */
export function badgePlateImageId(appearance: SheetAppearance): string {
  return plateFor(appearance).id
}

/** The name's ink under an appearance. */
export function badgeTextColor(appearance: SheetAppearance): string {
  return plateFor(appearance).text
}

/** The halo behind the name: the plate's own paper, so it disappears into
 *  the plate and only ever shows where a glyph would otherwise touch the
 *  border. */
export function badgeHaloColor(appearance: SheetAppearance): string {
  return plateFor(appearance).fill
}

/*
 * THE RASTERISER. A rounded rectangle is all either image is, so this is the
 * smallest thing that draws one: a predicate per shape, sampled 3x3 per
 * pixel and averaged in premultiplied alpha - the same standard as
 * map/poiIcons.ts and map/atcNoticeMark.ts, so a mark beside a pin reads as
 * the same weight of ink.
 */

const SUPERSAMPLE = 3

type Rgba = readonly [number, number, number, number]

/** Is (x, y) inside the rounded rectangle at (x0, y0) of size w x h with
 *  corner radius r? The nearest point of the inset rectangle is at most r
 *  away exactly when the point is inside. */
function insideRoundedRect(
  x: number,
  y: number,
  x0: number,
  y0: number,
  w: number,
  h: number,
  r: number,
): boolean {
  const radius = Math.min(r, w / 2, h / 2)
  const cx = Math.min(Math.max(x, x0 + radius), x0 + w - radius)
  const cy = Math.min(Math.max(y, y0 + radius), y0 + h - radius)
  const dx = x - cx
  const dy = y - cy
  return dx * dx + dy * dy <= radius * radius
}

function rasterise(
  width: number,
  height: number,
  colorAt: (x: number, y: number) => Rgba | null,
): PoiIconImage {
  const data = new Uint8ClampedArray(width * height * 4)
  const samples = SUPERSAMPLE * SUPERSAMPLE
  for (let py = 0; py < height; py += 1) {
    for (let px = 0; px < width; px += 1) {
      let r = 0
      let g = 0
      let b = 0
      let a = 0
      for (let sy = 0; sy < SUPERSAMPLE; sy += 1) {
        for (let sx = 0; sx < SUPERSAMPLE; sx += 1) {
          const x = px + (sx + 0.5) / SUPERSAMPLE
          const y = py + (sy + 0.5) / SUPERSAMPLE
          const sample = colorAt(x, y)
          if (sample === null) continue
          // Premultiplied, so the transparent samples outside a shape carry
          // no colour of their own into the edge - see buildPinImage.
          r += sample[0] * sample[3]
          g += sample[1] * sample[3]
          b += sample[2] * sample[3]
          a += sample[3]
        }
      }
      const offset = (py * width + px) * 4
      if (a > 0) {
        data[offset] = Math.round(r / a)
        data[offset + 1] = Math.round(g / a)
        data[offset + 2] = Math.round(b / a)
        data[offset + 3] = Math.round((a / samples) * 255)
      }
    }
  }
  return { width, height, data }
}

function solid(hex: string, alpha = 1): Rgba {
  const [r, g, b] = parseHex(hex)
  return [r, g, b, alpha]
}

/** What `map.addImage` takes for a stretchable image, alongside the pixels. */
export interface StretchableImageOptions {
  pixelRatio: number
  stretchX: Array<[number, number]>
  stretchY: Array<[number, number]>
  content: [number, number, number, number]
}

/**
 * The plate, as a 9-slice pill: two fully rounded ends around a one-pixel
 * stretchable column, and a stretchable band across its waist so a name that
 * wraps still gets a plate (text-max-width keeps that from happening for any
 * name the data holds, but a plate that could not grow would clip the day it
 * does). `content` is everything inside the border, which is what
 * `icon-text-fit` fits the padded text into; the border is then drawn outside
 * that, one px all round.
 */
export function buildBadgePlate(
  face: typeof TRAIL_BADGE_PLATE_DAY | typeof TRAIL_BADGE_PLATE_NIGHT,
  pixelRatio: number = POI_PIN_PIXEL_RATIO,
): { image: PoiIconImage; options: StretchableImageOptions } {
  const height = TRAIL_BADGE_PLATE_HEIGHT
  const radius = height / 2
  // Two caps and one stretchable column between them.
  const width = radius * 2 + 1
  const border = TRAIL_BADGE_PLATE_BORDER
  const fill = solid(face.fill, face.fillAlpha)
  const edge = solid(face.border)

  const pw = Math.round(width * pixelRatio)
  const ph = Math.round(height * pixelRatio)
  const image = rasterise(pw, ph, (x, y) => {
    const cx = x / pixelRatio
    const cy = y / pixelRatio
    if (
      insideRoundedRect(
        cx,
        cy,
        border,
        border,
        width - border * 2,
        height - border * 2,
        radius - border,
      )
    ) {
      return fill
    }
    if (insideRoundedRect(cx, cy, 0, 0, width, height, radius)) return edge
    return null
  })

  const px = (css: number) => Math.round(css * pixelRatio)
  return {
    image,
    options: {
      pixelRatio,
      stretchX: [[px(radius), px(radius + 1)]],
      stretchY: [[px(radius - 1), px(radius + 1)]],
      content: [px(border), px(border), px(width - border), px(height - border)],
    },
  }
}

/**
 * Where a mark of `width` x `height` lands inside a `side`-square slot, fitted
 * rather than filled.
 *
 * Its own function so the arithmetic can be tested: `rasteriseTrailMark` below
 * needs a 2D canvas and jsdom has none, so every test of that function is
 * skipped in this suite and a filling draw could be reintroduced without one
 * of them going red.
 *
 * MEASURED, and a smaller reason than an earlier draft of this comment
 * claimed. Across the 35 steward marks collected on 2026-09-29
 * (pipeline/reference/trail_marks.json), 20 are exactly 1:1 and 15 are not;
 * only TWO depart from square by more than half again - the Foothills Trail's
 * at 185x120 (1.54:1) and the Long Trail's at 322.738x210.842 (1.531:1).
 * Re-measured from the bytes on 2026-09-30 when the marks were fetched into
 * the tree, which moved five rows - four in absolute size only and
 * Mason-Dixon's from square to 1.042:1. A filling
 * draw stretches the Foothills mark's 120 px of height to the full 18 px
 * slot, 54% in one axis, which is the visible defect this ends.
 *
 * The earlier draft said "11 sit further than 1.5:1 and the widest is CDTC's
 * at 4.40:1", and both halves were false - CDTC's mark is 192x192. That
 * number was a fossil of a superseded sweep round that collected WORDMARK
 * banners; the maintainer's instruction to find symbol-only marks is why the
 * manifest is nearly all square, so the round that produced 4.40:1 no longer
 * exists in the file being cited. Recorded rather than quietly swapped,
 * because a stated measurement that nobody can reproduce is the exact failure
 * CLAUDE.md's evidence standard is for.
 *
 * The fit is still the right arithmetic at any distribution: it is what the
 * slot means. The four marks the registry held before that sweep are square
 * or all but - the widest is lp-logo.png at 150x151, 1.007:1 - which is why
 * filling the square was invisible for as long as it was.
 */
export function markFitBox(
  width: number,
  height: number,
  side: number,
): { x: number; y: number; width: number; height: number } {
  if (!(width > 0) || !(height > 0)) return { x: 0, y: 0, width: side, height: side }
  const fit = Math.min(side / width, side / height)
  const drawn = { width: width * fit, height: height * fit }
  return { x: (side - drawn.width) / 2, y: (side - drawn.height) / 2, ...drawn }
}

/**
 * A registry mark, drawn from its asset onto the same mark-plus-gap canvas
 * the plate expects, at the device pixel ratio.
 *
 * Needs a 2D canvas, which is the one thing this file asks of the browser:
 * the A.T. mark is a PNG and the placeholders are SVGs, and nothing but a
 * canvas turns either into pixels. Where there is none - jsdom, a browser
 * that refuses one - this resolves to null, the image is never added, and the
 * layer's `['image', ...]` finds nothing to draw. A missing mark costs the
 * badge its logo, never the badge: the plate and the name still place.
 */
export function rasteriseTrailMark(
  url: string,
  pixelRatio: number = POI_PIN_PIXEL_RATIO,
  gap: number = TRAIL_BADGE_MARK_GAP,
): Promise<PoiIconImage | null> {
  if (typeof document === 'undefined' || typeof Image === 'undefined') {
    return Promise.resolve(null)
  }
  const canvas = document.createElement('canvas')
  const width = Math.round((TRAIL_BADGE_MARK_SIZE + gap) * pixelRatio)
  const height = Math.round(TRAIL_BADGE_MARK_SIZE * pixelRatio)
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (context === null) return Promise.resolve(null)

  return new Promise((resolve) => {
    const image = new Image()
    image.decoding = 'async'
    image.onload = () => {
      try {
        const side = Math.round(TRAIL_BADGE_MARK_SIZE * pixelRatio)
        context.clearRect(0, 0, width, height)
        // FITTED INTO THE SQUARE, NOT STRETCHED TO FILL IT. This was
        // `drawImage(image, 0, 0, side, side)` until 2026-09-29, and that was
        // free for as long as the registry held four marks none wider than
        // 1.007:1. markFitBox above has the measurement that ends it.
        const box = markFitBox(image.width, image.height, side)
        context.drawImage(image, box.x, box.y, box.width, box.height)
        const pixels = context.getImageData(0, 0, width, height)
        resolve({ width, height, data: pixels.data })
      } catch {
        // A tainted canvas or a decode that failed after load: no mark, and
        // the slot stays empty - the same place a trail with no granted mark
        // already is.
        resolve(null)
      }
    }
    image.onerror = () => resolve(null)
    image.src = url
  })
}

/**
 * Registers every image the badge layer can name, on a map that is already
 * built, and returns a detach.
 *
 * Two clocks. The plates are arithmetic and land the moment the layer is in
 * the style. The registry marks decode from their assets, so they land when
 * they land - and a badge drawn before its mark arrives shows an empty slot
 * for a frame, then the mark, because adding an image re-lays the symbols
 * that name it. Never re-added: images outlive a style reload and
 * re-adding one throws, the same rule every other registrar in map/ keeps.
 */
export function attachTrailBadgeImages(map: MapLibreMap): () => void {
  let detached = false

  const stopWaiting = whenStyleReady(
    map,
    () => map.getLayer(TRAIL_BADGE_LAYER_ID) !== undefined,
    () => {
      for (const face of [TRAIL_BADGE_PLATE_DAY, TRAIL_BADGE_PLATE_NIGHT]) {
        if (map.hasImage(face.id)) continue
        const { image, options } = buildBadgePlate(face)
        map.addImage(face.id, image, options)
      }
      const register = (logo: string, base: string) => {
        for (const [id, gap] of [
          [base, TRAIL_BADGE_MARK_GAP],
          [bareImageId(base), 0],
        ] as const) {
          if (map.hasImage(id)) continue
          void rasteriseTrailMark(logo, POI_PIN_PIXEL_RATIO, gap).then((image) => {
            if (detached || image === null || map.hasImage(id)) return
            if (map.getLayer(TRAIL_BADGE_LAYER_ID) === undefined) return
            map.addImage(id, image, { pixelRatio: POI_PIN_PIXEL_RATIO })
          })
        }
      }

      for (const trail of Object.values(TRAILS)) {
        register(trail.logo, `trail-mark-${trail.id}`)
      }

      // THE STEWARDS' OWN MARKERS, behind an `import()` (#1543). These are 32
      // files and their URLs have no business in the launch path - the same
      // argument lib/stewardMarks.ts's header makes for the line sheet - and
      // nothing above waits on them: rasteriseTrailMark is already async, so
      // a badge draws its plate and name first and the marker lands when it
      // lands. A steward trail whose marker never arrives keeps the empty
      // slot, which is what it wore before this existed.
      void import('../lib/stewardMarks')
        .then(({ stewardMarkForSlug, stewardMarkSlugs }) => {
          if (detached || map.getLayer(TRAIL_BADGE_LAYER_ID) === undefined) return
          for (const slug of stewardMarkSlugs()) {
            const logo = stewardMarkForSlug(slug)
            if (logo !== null) register(logo, stewardMarkImageId(slug))
          }
        })
        .catch(() => {
          // A chunk that will not load is a badge with an empty slot, never a
          // broken image and never a throw that takes the map down.
        })
    },
    'Trail badge images',
  )

  return () => {
    detached = true
    stopWaiting()
  }
}

/** Every badge feature carries these, copied from the line it names. */
export const BADGE_NAME_PROPERTY = 'name'
export const BADGE_SOURCE_PROPERTY = 'source'
export const BADGE_MARK_PROPERTY = 'mark'

/** The point source the badges draw from: empty in the style, filled by
 *  map/trailsInView.ts as the camera settles. A function rather than a
 *  shared constant, for the reason style.ts's emptyTrailOverview gives. */
export function buildTrailBadgeSource(): {
  type: 'geojson'
  data: GeoJSON.FeatureCollection
} {
  return { type: 'geojson', data: { type: 'FeatureCollection', features: [] } }
}

/**
 * The badge layer.
 *
 * One symbol per point: the plate is the icon, fitted to the text; the mark
 * is the first section of the text, the name the second, both centred on
 * the line. The plate hangs off its vertex at one of TRAIL_BADGE_ANCHORS,
 * `left` preferred - so the MARK, not the middle of the pill, is what sits
 * by the trail: the prototype's rule, because a long name would otherwise
 * carry its own mark seventy pixels off the line it claims - and the placer
 * moves it round the vertex when a pin is in the way, which is what keeps
 * a park's one badge on the screen.
 *
 * Required, both halves: a plate with no name is a pill that says nothing,
 * and a name with no plate is the along-line label this layer exists to be
 * distinct from. `symbol-sort-key` is map/labelLadder.ts's routeTrail rung,
 * and where the layer sits in the stack (style.ts) is what decides it beats
 * an along-line name and loses to every pin.
 */
export function buildTrailBadgeLayer(
  appearance: SheetAppearance,
  chosen: readonly string[] = CHOSEN_SYSTEM_SOURCES,
): LayerSpecification {
  return {
    id: TRAIL_BADGE_LAYER_ID,
    type: 'symbol',
    source: TRAIL_BADGE_SOURCE_ID,
    // No floor of its own (the review of #1374): the badge draws wherever
    // the placer put one, and the placer only has a vertex to put it on
    // where a named line layer is drawing - the line layers' own floors
    // are the badge's. TRAIL_LABEL_MIN_ZOOM floored this at 4, and the
    // opening camera on a laptop fits the corridor a shade below it, which
    // is one of the two frames the review found nameless.
    //
    // A CEILING, THOUGH, AND IT IS THE WAYPOINT SEAM (the maintainer,
    // 2026-09-14: "when a user zooms in close enough to see a POI, the trail
    // pills (AT & LP) should hide").
    //
    // The badge answers "which trail is this line?", and that is a question
    // about a map with nothing else on it. Above the seam the map has
    // shelters, water and warnings on it, every one of them a pin the badge
    // is competing with for the same ground - and features/POI_VISIBILITY.md
    // already says the seam is where the map stops being "a complete map of
    // something else" and starts being the map a hiker walks with. The pill
    // belongs to the first of those, not the second.
    //
    // POI_PIN_MIN_ZOOM itself rather than a 7.5 that happens to agree: the
    // ceiling is the pins' floor by construction, and one that drifted from
    // it would put pills back on a map that had just filled with pins.
    // maplibre reads `maxzoom` as exclusive, so the badge is gone on the
    // first frame a pin can draw rather than sharing that frame with it.
    //
    // THE PINS' FLOOR, NOT "WHERE WAYPOINTS START" (#1585, 2026-09-18). The
    // dot rank draws at every zoom now, so a badge and a waypoint do share
    // the frames below this ceiling - which is the ceiling still doing its
    // job rather than a hole in it. What the maintainer asked to hide the
    // pills was pins competing for the same ground; a 2.5 px dot is not
    // competing with a pill for anything.
    maxzoom: POI_PIN_MIN_ZOOM,
    filter: ['!=', ['to-string', ['get', BADGE_NAME_PROPERTY]], ''] as never,
    layout: {
      'symbol-placement': 'point',
      'icon-image': badgePlateImageId(appearance),
      'icon-text-fit': 'both',
      'icon-text-fit-padding': [...TRAIL_BADGE_TEXT_FIT_PADDING],
      'icon-optional': false,
      'text-optional': false,
      // The full badge, or the mark alone where trailsInView found room for
      // nothing wider - the header's fallback. Both are one `format`: the
      // registry mark where the source has one, in the form with the gap to
      // the name or the bare form.
      // AN EMPTY SLOT WHERE THERE IS NO MARK, never a stand-in. This carried
      // `['coalesce', ['image', mark], ['image', chip]]` until 2026-09-29, so
      // a trail whose steward has granted nothing still wore an OurHike-drawn
      // blaze chip in the mark's place. sources.json's `org_marks` block had
      // already ruled on that shape of thing - "never a placeholder mark,
      // never an initial, never a generated shape" - and a chip is a
      // generated shape standing where an organisation's identity goes.
      // `['image', '']` renders as nothing rather than as a broken-image box,
      // which is the whole mechanism and is measured against maplibre-gl
      // 6.7.0 rather than assumed: `ResolvedImage.fromString` returns null for
      // a falsy name (maplibre-gl-shared-dev.mjs:7725), and a format section
      // whose image is null is laid out as a TEXT section (:23287), so it
      // contributes no glyph - and never reaches the `addImageSection` branch
      // that would `warnOnce` about an empty image (:23390). Evaluated through
      // the style-spec parser in trailBadges.test.ts, so a maplibre upgrade
      // that changed any of that would go red here rather than on a phone.
      //
      // So a markless badge is the plate and the name, and the blaze still
      // reaches the hiker where it always did: on the line itself, and on the
      // tapped trail's sheet.
      'text-field': [
        'case',
        ['==', ['get', BADGE_FIT_PROPERTY], 'mark'],
        [
          'format',
          ['image', ['concat', ['get', BADGE_MARK_PROPERTY], '-bare']],
          { 'vertical-align': 'center' },
        ],
        [
          'format',
          ['image', ['get', BADGE_MARK_PROPERTY]],
          { 'vertical-align': 'center' },
          ['get', BADGE_NAME_PROPERTY],
          { 'vertical-align': 'center' },
        ],
      ] as never,
      'text-font': ['Noto Sans Regular'],
      'text-size': TRAIL_BADGE_TEXT_SIZE,
      // THE PLACER'S ANCHOR, NOT THE ENGINE'S. This was `text-variable-anchor`
      // over TRAIL_BADGE_ANCHORS until the review of #1374, and that was
      // right while the engine also did the collision pass: it tried the
      // same list and kept the first that fit. Allowing overlap (below)
      // took the collision pass away and left the anchor pass, which then
      // accepts the FIRST anchor on the list for every feature - there is
      // nothing left for a later one to be better at - so a plate the placer
      // had given the mirror anchor at the right edge was drawn to the right
      // regardless, half off the screen (the phone frame at 05e9506a). The
      // placer already chose; the feature says which, and the layer obeys.
      'text-anchor': ['get', BADGE_ANCHOR_PROPERTY] as never,
      'text-radial-offset': TRAIL_BADGE_RADIAL_OFFSET,
      // Justified toward the anchor, so the mark stays the end nearest the
      // line on either side of it.
      'text-justify': 'auto',
      // No wrapping for any name the data holds: the longest published
      // through-route name is 33 characters (trailLabels.ts's measurement),
      // and a badge that wrapped would be two lines of pill.
      'text-max-width': 40,
      'text-letter-spacing': 0.02,
      'symbol-sort-key': LABEL_TIER.routeTrail,
      // ALWAYS DRAWN (the maintainer's review of #1374): map/trailsInView.ts
      // already keeps the plate clear of every pin, warning, workday and
      // notice and inside the frame, and falls back to the bare mark where
      // nothing fits - so the engine's own collision pass, which dropped the
      // badge whole wherever a basemap label or a pin box touched it (the
      // opening camera, and the review's z12 frame), has nothing left to
      // decide. Allowed to overlap rather than ignoring placement: the
      // badge still claims its box, so the along-line names and the sheet's
      // own labels placed after it keep yielding to it as they did.
      'icon-allow-overlap': true,
      'text-allow-overlap': true,
    },
    paint: {
      'text-color': badgeTextColor(appearance),
      'text-halo-color': badgeHaloColor(appearance),
      'text-halo-width': 2,
      // The ghosting rule, on both halves of the symbol, so a badge for a
      // through-route outside the chosen system dims with its line.
      'icon-opacity': nearbyTrailOpacityExpression(chosen) as never,
      'text-opacity': nearbyTrailOpacityExpression(chosen) as never,
    },
  }
}
