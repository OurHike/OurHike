import { describe, it, expect, vi } from 'vitest'
import { CLUB_CLOSURE_FAR_LAYER_ID } from './styleIds'
import {
  ATC_UPDATE_BAND_LAYER_IDS,
  ATC_UPDATE_LAYER_ID,
  ATC_UPDATE_POINT_LAYER_ID,
} from '../lib/atcUpdateStyle'
import {
  SHARED_GROUND_BLAZE_LAYER_ID,
  SHARED_GROUND_CASING_LAYER_ID,
  SHARED_GROUND_EXCLUDED,
  SHARED_GROUND_FILTER,
} from './sharedGround'
import {
  createExpression,
  featureFilter,
  latest,
  validateStyleMin,
} from '@maplibre/maplibre-gl-style-spec'
import {
  BLAZE_MATCH_EXPRESSION,
  NEUTRAL_BLAZE_COLOR,
  PLAIN_TRAIL_COLOR,
} from '../lib/blaze'
import { OSM_CREDIT, USGS_TOPO_CREDIT } from './credits'
import {
  attachChosenTrail,
  buildMapStyle,
  TOPO_SOURCE_ID,
  TRAILS_SOURCE_ID,
  BLAZE_LAYER_ID,
  BLAZE_UNTAKEN_LAYER_ID,
  BLAZE_LINE_LAYER_IDS,
  TRAIL_CASING_LAYER_ID,
  TRAIL_CASING_UNTAKEN_LAYER_ID,
  TRAIL_CASING_LAYER_IDS,
  TAPPABLE_BLAZE_LAYER_IDS,
  NEARBY_BLAZE_UNTAKEN_LAYER_ID,
  NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID,
  NETWORK_OVERVIEW_UNTAKEN_LAYER_ID,
  NEAR_WHITE_BLAZES,
  SIDE_TRAIL_WIDTH,
  inksNearWhiteAsCasing,
  TRAIL_OVERVIEW_LAYER_ID,
  TRAIL_OVERVIEW_SOURCE_ID,
  NEARBY_TRAILS_SOURCE_ID,
  NEARBY_BLAZE_LAYER_ID,
  NEARBY_TRAIL_CASING_LAYER_ID,
  NEARBY_LONG_TERM_CLOSURE_LAYER_ID,
  NETWORK_OVERVIEW_SOURCE_ID,
  NETWORK_OVERVIEW_LAYER_ID,
  NETWORK_OVERVIEW_CLOSURE_LAYER_ID,
  CLUB_CLOSURE_LAYER_ID,
  BACKDROP_LAYER_ID,
  MAP_BACKGROUND_COLOR,
  CENTERLINE_SOURCE,
  PRIMARY_TRAIL_SOURCES,
  PRIMARY_TRAIL_WIDTH,
  TRAIL_LINE_WIDTHS,
  DEFAULT_TRAIL_LINE_WIDTH,
  CASING_OVERHANG,
  TOPO_LAYER_ID,
  MAP_BACKDROP,
  ARCHIVE_RASTER_PAINT,
  RED_LIGHT_BLAZE_COLOR,
  archiveRasterPaint,
  attachMapAppearance,
  blazeLineColor,
  paintsBlazeHues,
  mapBackdrop,
  closureTapeGround,
  redLightActive,
  sheetIsDark,
  trailCasingColor,
  CHOSEN_TRAIL_SPLIT_LAYERS,
  NETWORK_OVERVIEW_FAR_WIDTH,
  NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION,
  NETWORK_OVERVIEW_THROUGH_ROUTE_FAR_WIDTH,
  NETWORK_OVERVIEW_WIDTH_EXPRESSION,
  NETWORK_OVERVIEW_CASING_LAYER_ID,
  NETWORK_OVERVIEW_TILED_LAYER_ID,
  NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID,
  NETWORK_OVERVIEW_TILED_CASING_LAYER_ID,
  NETWORK_OVERVIEW_LINE_LAYER_IDS,
  THROUGH_ROUTE_SOURCE_CONDITION,
  LONG_PATH_SOURCE,
  HIGHLANDS_TRAIL_SOURCE,
  sketchLineColor,
  plainRedActive,
  plainLineColor,
  contextDashExpression,
  solidDashExpression,
  blazeDashArray,
  blazeWidthExpressionFor,
  casingVisibility,
  CONTEXT_TRAIL_WIDTH_SCALE,
  CONTEXT_TRAIL_DASH,
  SOLID_DASH,
  TRAIL_WIDTH_EXPRESSION,
  sketchWidthExpression,
  untakenTrailWidthExpression,
  untakenTrailCasingWidthExpression,
  OVERVIEW_FAR_ZOOM,
  TRAIL_CASING_WIDTH_EXPRESSION,
  solidTrailWidthExpression,
  DARK_INKED_BLAZE_LAYER_IDS,
  CLOSURE_BAND_IDS,
  closureInk,
  afterTrailLineDrawn,
  TRAIL_LINE_WAIT_MS,
  NETWORK_SKETCH_MAX_ZOOM,
} from './style'
import {
  POSITION_ACCURACY_LAYER_ID,
  POSITION_LAYER_ID,
  POSITION_SOURCE_ID,
} from './positionLayers'
import { POSITION_INKS } from './positionMark'
import {
  BUNDLED_GLYPHS,
  LIVE_TOPO_LAYER_IDS,
  TOPO_PALETTE,
  TOPO_PALETTE_DARK,
  TOPO_PALETTE_RED,
} from './liveTopo'
import { POI_LAYER_ID, POI_PIN_MIN_ZOOM, POI_SOURCE_ID } from './poiLayers'
// Every seam this file asserts is a LINE's, and since #1585 a line's seam is
// the sketch ceiling rather than the pin floor - the waypoints moved to z8
// and the trails stayed at the zoom their archive is cut from.
import { CORRIDOR_MAX_ZOOM } from './corridorLayers'
import { CLOSURE_SOURCE_ID } from './closureLayers'
import { CLUB_CLOSURE_SHADE_LAYER_ID } from './clubClosureLayers'
import { HAZARD_EDGE_LAYER_ID, HAZARD_POINT_LAYER_ID } from './hazardAreaLayers'
// The real opening camera, not a copy of it: the case below is only a guard
// if it fails when somebody reframes the app.
import { UNITED_STATES_BOUNDS } from '../App'
import { WARNING_LAYER_ID, WARNING_SOURCE_ID } from './warningLayers'
import {
  CLOSURE_CROSS_ICON_ID,
  CLOSURE_INK,
  closureCrossesId,
  closureLayerIds,
  closureMarkId,
  closurePointId,
  closureTraceId,
  CLOSURE_LAYER_ID,
  LONG_TERM_CLOSED_FILTER,
  LONG_TERM_CLOSURE_LAYER_ID,
} from '../lib/closureStyle'
import { CAMERA_ZOOM_TILE_OFFSET } from '../lib/archiveCoverage'

/** The one point cross in the style: the clubs' feed alone carries points
 *  (the maintainer's closure-map standard, map/clubClosureLayers.ts). */
const CLUB_CLOSURE_POINT_LAYER_ID = closurePointId(CLUB_CLOSURE_LAYER_ID)
import {
  NEARBY_TRAIL_LABEL_LAYER_ID,
  TRAIL_LABEL_LAYER_ID,
  TRAIL_LABEL_MIN_ZOOM,
} from './trailLabels'
import {
  chosenSystemFilter,
  nearbyTrailFilter,
  nearbyTrailOpacityExpression,
  CHOSEN_TRAIL_OPACITY,
} from './nearbyTrails'
import {
  BADGE_ANCHOR_PROPERTY,
  TRAIL_BADGE_ANCHORS,
  TRAIL_BADGE_LAYER_ID,
  TRAIL_BADGE_PLATE_DAY,
  TRAIL_BADGE_PLATE_NIGHT,
  TRAIL_BADGE_RADIAL_OFFSET,
  TRAIL_BADGE_SOURCE_ID,
  badgePlateImageId,
  badgeTextColor,
} from './trailBadges'
import { LABEL_TIER } from './labelLadder'
import { NETWORK_TILES_LAYER, NETWORK_TILES_URL } from './networkTiles'
import { NEARBY_TRAILS_TILES_MAX_ZOOM, NEARBY_TRAILS_TILES_MIN_ZOOM } from '../lib/config'
import { MockMap } from '../test/mocks/maplibre-gl'
import { TRAILS } from '../lib/trails'

// See WIREFRAMES.md "Trail line rendering — blazes". Three rules there are
// load-bearing rather than decorative:
//   1. ONE `match` expression drives line-color for every trail source - no
//      per-layer hardcoded hexes, so a new imported source inherits the rule.
//   2. EVERY line is SOLID, and WIDTH is the second, hue-independent
//      channel: the AT centerline is the widest line on the map, so the
//      through-line survives greyscale and glare (WIREFRAMES.md `9d`) with
//      colour removed entirely. Dash rhythm used to carry that channel, and
//      the gaps it left were what made the near-white centerline unreadable
//      - what a hiker saw was a dotted grey-and-white thread, not a trail.
//      #1283 brought a dot rhythm back for every line OUTSIDE the chosen
//      system, on a layer of its own under the taken one; the maintainer
//      took it off again on 2026-09-10 ("the dashes are distracting", and
//      "make it white" of an A.T. inked dark under those dots). The split
//      stays, solid on both sides, and the tests below hold what it still
//      does: an untaken line draws under the taken one and at the network's
//      weight below the seam, and a white blaze is white with its casing on
//      every layer that has one - dark ink is the uncased sketches' rule.
//   3. A side trail never covers the through-route it branches from. They
//      share geometry often enough that leaving it to export order put grey
//      and blue stretches through the white AT.

// The background is PINNED rather than left to the default, and that is the
// point of the `as const`. This file is about the offline sheet - the archive
// raster, the trail lines, the pins, the paper - and every rule it asserts is
// a rule about that style. Left implicit, `background` defaulted to the live
// sheet and these cases only passed because a live style with no terrain used
// to collapse into the offline one. The day that collapse was fixed, twenty-
// four tests silently changed subject and the glyphs case below started
// failing for a reason that had nothing to do with POI pins.
//
// The live sheet has its own file (liveTopo.test.ts), which is where a live
// style's glyphs and text-fields are asserted.
const STYLE_OPTIONS = {
  topoArchiveUrl: 'pmtiles://ourhike-corridor',
  trailsUrl: '/data/trails.geojson',
  background: 'usgs_topo_offline' as const,
}

function style() {
  return buildMapStyle(STYLE_OPTIONS)
}

function layer(id: string) {
  const found = style().layers.find((l) => l.id === id)
  if (found === undefined) throw new Error(`no layer "${id}" in the style`)
  return found
}

/** What a `match` on `source` resolves to for one source key. */
/**
 * The tier a trail line lands on at the seam.
 *
 * Since #1306 every trail-line width is a taper - `interpolate(zoom, 4,
 * <scaled tier>, CORRIDOR_MAX_ZOOM, <tier>)` - because a line drawn at its
 * tier below the seam is a rope at the corridor camera. The cases below are
 * about the TIER, so they unwrap the taper rather than restating it; the
 * taper itself is pinned in its own cases further down.
 */
const seamTier = (width: unknown): unknown =>
  Array.isArray(width) && width[0] === 'interpolate' ? width[width.length - 1] : width

function widthFor(
  expression: unknown,
  source: string,
  properties: Record<string, unknown> = {},
): number {
  // Through MapLibre's engine rather than read back off the array, so a
  // `case` over the source list (the sketch's far stop since #1586) and the
  // bare `match` answer the same way: with the number the renderer gets.
  const compiled = createExpression(
    expression as never,
    latest.paint_line['line-width'] as never,
  )
  if (compiled.result === 'error') {
    throw new Error('not a valid line-width expression')
  }
  return compiled.value.evaluate({ zoom: 12 }, {
    properties: { source, ...properties },
  } as never) as number
}

/** A paint property of one layer, evaluated by MapLibre's own engine for
 *  one feature - the way the renderer will, rather than by reading the
 *  array back. `spec` is the property's entry in the style spec. */
function paintFor(
  built: ReturnType<typeof buildMapStyle>,
  layerId: string,
  property: string,
  spec: unknown,
  properties: Record<string, unknown>,
): unknown {
  const found = built.layers.find((l) => l.id === layerId)
  if (found === undefined) throw new Error(`no layer "${layerId}" in the style`)
  const compiled = createExpression(
    (found.paint as Record<string, unknown>)[property] as never,
    spec as never,
  )
  if (compiled.result === 'error') {
    throw new Error(`${property} on "${layerId}" is not a valid expression`)
  }
  const value = compiled.value.evaluate({ zoom: 12 }, { properties } as never)
  return typeof value === 'object' && value !== null && 'toString' in value
    ? String(value)
    : value
}

/**
 * What one trail line's sort key comes out as, evaluated by MapLibre's own
 * expression engine rather than by reading the array back.
 *
 * Draw order is the thing under test here, and it is decided at render time
 * from a feature's properties - so the assertion has to go through the same
 * evaluator MapLibre will, or it is checking the shape of an expression
 * instead of the order it produces.
 */
function sortKeyFor(layerId: string, source: string): number {
  const layout = layer(layerId).layout as Record<string, unknown>
  const compiled = createExpression(
    layout['line-sort-key'] as never,
    latest.layout_line['line-sort-key'] as never,
  )
  if (compiled.result === 'error') {
    throw new Error(`line-sort-key on "${layerId}" is not a valid expression`)
  }
  return compiled.value.evaluate({ zoom: 14 }, { properties: { source } } as never)
}

/**
 * The closure treatment drawn over the trails source (#783,
 * features/NEARBY_TRAILS.md §3). Bound to that source because a long-term
 * closure's geometry IS the trail line, but it is a BARRIER rather than a
 * trail line - so the two invariants below, which are about how trail lines
 * are drawn, do not reach it. Its own rules are lib/closureStyle.ts's and are
 * tested there.
 */
const CLOSURE_OVERLAY_LAYER_IDS: readonly string[] = closureLayerIds(
  LONG_TERM_CLOSURE_LAYER_ID,
)

/** Every trail layer bound to the trail source - casing and blaze alike. */
function trailLayerIds(): string[] {
  return style()
    .layers.filter(
      (l) =>
        l.type === 'line' &&
        'source' in l &&
        l.source === TRAILS_SOURCE_ID &&
        !CLOSURE_OVERLAY_LAYER_IDS.includes(l.id),
    )
    .map((l) => l.id)
}

describe('buildMapStyle', () => {
  it('is a valid MapLibre style according to MapLibre’s own spec validator', () => {
    // Guards against typos and shape errors that hand-written assertions miss.
    expect(validateStyleMin(style())).toEqual([])
  })

  it('drives line-color from the single shared blaze match expression, not per-layer hexes', () => {
    // On a day sheet the expression is the shared match with near-white
    // swapped for the casing ink (NEAR_WHITE_BLAZES) - still ONE expression,
    // and the match is its fallback rather than a copy. On a dark sheet it
    // IS the match. Every blaze-coloured layer, so a fifth cannot drift.
    for (const id of BLAZE_LINE_LAYER_IDS) {
      const day = layer(id).paint as Record<string, unknown>
      if (NETWORK_OVERVIEW_LINE_LAYER_IDS.includes(id)) {
        // The network sketch decides per feature since #1586: the cased
        // rule - the match itself - on a through-route, the uncased sketch
        // rule everywhere else. Still the one match, reached twice
        // (sketchLineColor).
        const perFeature = day['line-color'] as unknown[]
        expect(perFeature[0], id).toBe('case')
        expect(perFeature[1], id).toEqual(THROUGH_ROUTE_SOURCE_CONDITION)
        expect(perFeature[2], id).toBe(BLAZE_MATCH_EXPRESSION)
        expect((perFeature[3] as unknown[])[0], id).toBe('case')
        expect((perFeature[3] as unknown[])[3], id).toBe(BLAZE_MATCH_EXPRESSION)
      } else if (DARK_INKED_BLAZE_LAYER_IDS.includes(id)) {
        // The A.T.'s uncased sketch: the match with near-white swapped for
        // the casing ink, the match still its fallback (#1306).
        expect((day['line-color'] as unknown[])[0], id).toBe('case')
        expect((day['line-color'] as unknown[])[3], id).toBe(BLAZE_MATCH_EXPRESSION)
      } else {
        // A cased line keeps its white blaze, taken or not (2026-09-10).
        expect(day['line-color'], id).toBe(BLAZE_MATCH_EXPRESSION)
      }

      const night = buildMapStyle({ ...STYLE_OPTIONS, theme: 'dark' }).layers.find(
        (l) => l.id === id,
      )
      if (night === undefined) throw new Error(`no layer "${id}" in the dark style`)
      expect((night.paint as Record<string, unknown>)['line-color']).toBe(
        BLAZE_MATCH_EXPRESSION,
      )
    }
  })

  it('draws every trail line solid, so no line ever alternates with its casing', () => {
    // The regression a whole block of dash-rhythm assertions used to guard
    // against: a dashed blaze over a dark casing is a line alternating
    // between its blaze colour and the casing showing through, and for the
    // centerline, whose blaze is near-white, the casing was the part that
    // read. #1283 brought a dot rhythm back on the untaken half of every
    // split; the maintainer took it off on 2026-09-10 ("the dashes are
    // distracting"), so this now holds for every line layer the style
    // builds - both halves of all three splits and the A.T.'s sketch.
    //
    // The closure overlay is excluded and is the exception WIREFRAMES.md §3
    // states: the barrier tape is a barrier drawn over the trail, not the
    // trail - and the test below pins it patterned.
    //
    // Solid is SOLID_DASH on every feature of a blaze layer rather than no
    // dasharray at all (#1698): a switch that took the per-feature dash
    // away drew every trail grey. So a casing carries none, and a blaze
    // layer's dash is asked of the engine, for a through-route's feature and
    // for a context trail's.
    const built = style()
    const painted = (id: string) =>
      built.layers.find((l) => l.id === id)?.paint as Record<string, unknown> | undefined
    for (const id of TRAIL_CASING_LAYER_IDS) {
      expect(painted(id)?.['line-dasharray'], id).toBeUndefined()
    }
    for (const id of BLAZE_LINE_LAYER_IDS) {
      // Parsed with the property's root key, so the engine type-checks it as
      // an array of numbers; paintFor passes no root key, and would accept
      // ['1000', '0'] and stringify it to the same thing.
      const compiled = createExpression(
        painted(id)?.['line-dasharray'] as never,
        'paint.line-dasharray',
        latest.paint_line['line-dasharray'] as never,
      )
      if (compiled.result === 'error')
        throw new Error(`line-dasharray on ${id} is not valid`)
      for (const source of ['centerline', 'oprhp_trails']) {
        const dash = compiled.value.evaluate({ zoom: 12 }, {
          properties: { source },
        } as never)
        expect([...(dash as number[])], `${id} / ${source}`).toEqual([...SOLID_DASH])
      }
    }
    for (const id of [TRAIL_CASING_LAYER_ID, BLAZE_LAYER_ID]) {
      expect((layer(id) as { filter?: unknown }).filter).toEqual(chosenSystemFilter())
    }
  })

  it('draws every other line on its own layer under the taken one (#1283)', () => {
    // What the split still does with the dots gone: the untaken pair is
    // filtered to everything outside the chosen system, and drawn UNDER the
    // taken pair, so the trail the map is about is never crossed by one.
    for (const id of [TRAIL_CASING_UNTAKEN_LAYER_ID, BLAZE_UNTAKEN_LAYER_ID]) {
      expect((layer(id) as { filter?: unknown }).filter).toEqual(nearbyTrailFilter())
    }
    // Round caps on both halves - a nick at every joint is what butt caps
    // leave on a solid line.
    expect(
      (layer(BLAZE_UNTAKEN_LAYER_ID).layout as Record<string, unknown>)['line-cap'],
    ).toBe('round')

    const ids = style().layers.map((l) => l.id)
    expect(ids.indexOf(TRAIL_CASING_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(BLAZE_UNTAKEN_LAYER_ID),
    )
    expect(ids.indexOf(BLAZE_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(TRAIL_CASING_LAYER_ID),
    )
  })

  it('gives both halves of the split one treatment, differing only in filter and taper', () => {
    // Four layers from one builder. Anything else that differed would be a
    // channel added to one side and forgotten on the other. The two that do
    // differ are the two the split exists for: which lines each half draws,
    // and the width taper the untaken side takes below the seam (#1306) -
    // and the taper is not a second treatment, because it LANDS on the
    // taken side's own width at the seam, which the assertions under the
    // loop hold. Colour is the same expression on both halves since
    // 2026-09-10: a white blaze is white on either, with its casing.
    const strip = (id: string) => {
      const built = layer(id) as { filter?: unknown; paint: Record<string, unknown> }
      const paint = { ...built.paint }
      delete paint['line-width']
      return { ...built, id: undefined, paint, filter: undefined }
    }
    expect(strip(BLAZE_UNTAKEN_LAYER_ID)).toEqual(strip(BLAZE_LAYER_ID))
    expect(strip(TRAIL_CASING_UNTAKEN_LAYER_ID)).toEqual(strip(TRAIL_CASING_LAYER_ID))

    const seam = (id: string) =>
      seamTier((layer(id).paint as Record<string, unknown>)['line-width'])
    expect(seam(BLAZE_UNTAKEN_LAYER_ID)).toEqual(seam(BLAZE_LAYER_ID))
    expect(seam(TRAIL_CASING_UNTAKEN_LAYER_ID)).toEqual(seam(TRAIL_CASING_LAYER_ID))
  })

  it('partitions the trail source: every line lands on exactly one side', () => {
    // The filters are complements (nearbyTrails.test.ts holds that) and the
    // style uses exactly that pair, so this is the one-line check that the
    // style did not spell its own.
    // Complements over plain lines; both refuse a shared-ground half (#1384).
    const taken = (layer(BLAZE_LAYER_ID) as { filter?: unknown[] }).filter ?? []
    expect((layer(BLAZE_UNTAKEN_LAYER_ID) as { filter?: unknown }).filter).toEqual([
      'all',
      ['!', taken[1]],
      SHARED_GROUND_EXCLUDED,
    ])
  })

  it('keeps the long-term closure crossed out, which is the exception the rule above allows', () => {
    // The other half of the exception. A long-term closure that lost its
    // crosses and its dotted trace would be a line over a trail - which reads
    // as a route, and is the confident false statement lib/closureStyle.ts
    // exists to prevent. On the paper of the sheet this style was built for:
    // the field day sheet, which is what a build with no appearance draws.
    const crosses = layer(closureCrossesId(LONG_TERM_CLOSURE_LAYER_ID))
    const trace = layer(closureTraceId(LONG_TERM_CLOSURE_LAYER_ID))

    expect((crosses.layout as Record<string, unknown>)['icon-image']).toBe(
      CLOSURE_CROSS_ICON_ID,
    )
    expect((trace.paint as Record<string, unknown>)['line-dasharray']).toBeDefined()
    expect(
      (layer(LONG_TERM_CLOSURE_LAYER_ID).paint as Record<string, unknown>)['line-color'],
    ).toBe(mapBackdrop({ theme: 'light' }))
  })

  it('gives every closure feed in the style the whole crossed-out mark, in order', () => {
    // ONE TREATMENT ACROSS FOUR SOURCES, as a property of the built style
    // rather than four assertions that currently agree: every feed has its
    // paper, trace, chain and far mark together, whichever source it draws
    // from. The corridor sketch alone has no chain, because it ends at the
    // seam and the chain starts above it. A fifth closure source added
    // without the whole mark would fail here.
    const ids = style().layers.map((l) => l.id)

    for (const bandId of CLOSURE_BAND_IDS) {
      const expected = closureLayerIds(bandId).filter(
        (id) =>
          bandId !== NETWORK_OVERVIEW_CLOSURE_LAYER_ID || id !== closureCrossesId(bandId),
      )
      const at = ids.indexOf(bandId)
      expect(at, bandId).toBeGreaterThan(-1)
      expect(ids.slice(at, at + expected.length), bandId).toEqual(expected)
    }
    // And nothing else in the style places the cross along a line, so the
    // sweep above is over the whole set rather than the four it knows. The
    // clubs' feed adds one cross per point closure, right after its mark
    // (the maintainer's closure-map standard), and one small ✕ per closure at z5 and z6 right
    // after that.
    const chains = style()
      .layers.filter(
        (l) =>
          l.type === 'symbol' &&
          (l.layout as Record<string, unknown> | undefined)?.['icon-image'] ===
            CLOSURE_CROSS_ICON_ID,
      )
      .map((l) => l.id)
    expect([...chains].sort()).toEqual(
      [...CLOSURE_BAND_IDS, ATC_UPDATE_LAYER_ID]
        .flatMap((id) => [closureCrossesId(id), closureMarkId(id)])
        .filter((id) => id !== closureCrossesId(NETWORK_OVERVIEW_CLOSURE_LAYER_ID))
        .concat(CLUB_CLOSURE_POINT_LAYER_ID, CLUB_CLOSURE_FAR_LAYER_ID)
        .sort(),
    )
    expect(ids[ids.indexOf(closureMarkId(CLUB_CLOSURE_LAYER_ID)) + 1]).toBe(
      CLUB_CLOSURE_POINT_LAYER_ID,
    )
    expect(ids[ids.indexOf(CLUB_CLOSURE_POINT_LAYER_ID) + 1]).toBe(
      CLUB_CLOSURE_FAR_LAYER_ID,
    )
  })

  it('crosses a club\u2019s closure out over the A.T.\u2019s own line, which a club\u2019s area now closes like any trail', () => {
    // The pipeline cuts the A.T.'s stretch inside a club's area with the
    // rest (prepare_closure_trail_lines.py), and the mark has to be drawn
    // over the line it closes, or the A.T. would read open through it.
    const ids = style().layers.map((l) => l.id)
    const trails = [...trailLayerIds(), ...TAPPABLE_BLAZE_LAYER_IDS].filter((id) =>
      ids.includes(id),
    )
    expect(trails).toContain(BLAZE_LAYER_ID)
    for (const id of [
      ...closureLayerIds(CLUB_CLOSURE_LAYER_ID),
      CLUB_CLOSURE_POINT_LAYER_ID,
    ]) {
      for (const trail of trails) {
        expect(ids.indexOf(id), `${id} over ${trail}`).toBeGreaterThan(ids.indexOf(trail))
      }
    }
  })

  it('shades a club\u2019s area with no trail inside under every trail line, mark and pin, over the hazard areas', () => {
    // "Shade them, no edge": a trail along or just inside the area is drawn
    // over the hatch whole, and nothing that says closed or warns is ever
    // under it. Over the hazard areas' three layers, the weaker claim.
    const ids = style().layers.map((l) => l.id)
    const shade = ids.indexOf(CLUB_CLOSURE_SHADE_LAYER_ID)
    expect(shade).toBeGreaterThan(-1)
    expect(shade).toBeGreaterThan(ids.indexOf(HAZARD_EDGE_LAYER_ID))
    expect(shade).toBeGreaterThan(ids.indexOf(HAZARD_POINT_LAYER_ID))
    const above = [
      ...trailLayerIds(),
      ...TAPPABLE_BLAZE_LAYER_IDS,
      ...CLOSURE_BAND_IDS.flatMap(closureLayerIds),
      POI_LAYER_ID,
      WARNING_LAYER_ID,
    ].filter((id) => ids.includes(id))
    for (const id of above) expect(shade, id).toBeLessThan(ids.indexOf(id))
  })

  it('lets nothing but the ATC\u2019s notices draw over a closure or a warning', () => {
    // THE PROPERTY THE MAINTAINER ASKED FOR (#1599): "Shouldn't closures and
    // warnings just be the top 2 layers?" Held as "nothing is above them"
    // rather than as a list of the four things that were, because the four
    // things that were got there one defensible argument at a time - the
    // walk's mile marks, the volunteer workdays, the hiker's mark, its ring
    // - and a list would have to be edited by whoever adds the fifth.
    //
    // The ATC's own group is the one exception and it is not this change's
    // to move: "nothing on this map can cover one" is #461's rule, held by
    // src/test/atcAlertProminence.test.ts, which asserts the last two layers
    // by name.
    const ids = style().layers.map((l) => l.id)
    const safety = [
      ...CLOSURE_BAND_IDS.flatMap(closureLayerIds),
      CLUB_CLOSURE_POINT_LAYER_ID,
      CLUB_CLOSURE_FAR_LAYER_ID,
      WARNING_LAYER_ID,
    ]
    // The one exception inside the safety group: the hiker's own mark, over
    // the warning pins since the v1.3.2 release review, because a 44 px
    // filled warning pin over the 36 px hollow mark hid the hiker entirely.
    // It is a viewer, not a place, so it cannot hide a hazard's meaning - it
    // is hollow, and the warning shows through it.
    const mark = [POSITION_LAYER_ID]
    const atc = [...ATC_UPDATE_BAND_LAYER_IDS, ATC_UPDATE_POINT_LAYER_ID]
    const lowestSafety = Math.min(
      ...safety.filter((id) => ids.includes(id)).map((id) => ids.indexOf(id)),
    )

    expect(lowestSafety).toBeGreaterThan(-1)
    // Everything above the lowest safety mark is either a safety mark or the
    // ATC's.
    expect(ids.slice(lowestSafety).filter((id) => !safety.includes(id))).toEqual([
      ...mark,
      ...atc,
    ])
  })

  it('ends every layer of the overview\u2019s closure where the sketch ends', () => {
    // The network overview's closure stops at CORRIDOR_MAX_ZOOM, where the
    // nearby network's own takes over. A paper or trace that outlived the
    // sketch would knock out a trail the nearby network is also drawing a
    // closure on - two marks from two geometries - and a far mark that did
    // would double the one from the tiles.
    //
    // Keyed to CORRIDOR_MAX_ZOOM, the publish contract's (#1585), and not to
    // POI_PIN_MIN_ZOOM, the waypoint seam's: #1590 moved the second to 7
    // while the first stayed at 9.
    const built = style().layers.map((l) => l.id)
    const present = closureLayerIds(NETWORK_OVERVIEW_CLOSURE_LAYER_ID).filter((id) =>
      built.includes(id),
    )
    expect(present).not.toContain(closureCrossesId(NETWORK_OVERVIEW_CLOSURE_LAYER_ID))
    for (const id of present) expect(layer(id).maxzoom, id).toBe(CORRIDOR_MAX_ZOOM)
    expect(CORRIDOR_MAX_ZOOM).not.toBe(POI_PIN_MIN_ZOOM)
  })

  it('draws the long-term closure with exactly the temporary closure\u2019s treatment', () => {
    // §3's "one vocabulary for 'do not walk this'". Asserted as byte equality
    // of every layer's paint and layout rather than as matching constants, so
    // a change to either feed's appearance that forgets the other fails here
    // - the two kinds of closed are told apart by the SHEET, never by the line.
    const longTerm = closureLayerIds(LONG_TERM_CLOSURE_LAYER_ID)
    closureLayerIds(CLOSURE_LAYER_ID).forEach((id, index) => {
      expect(layer(longTerm[index]).paint, id).toEqual(layer(id).paint)
      expect(layer(longTerm[index]).layout, id).toEqual(layer(id).layout)
    })
  })

  it('draws the barrier only on lines their steward marks closed, and reads the status case-insensitively', () => {
    const filter = (layer(LONG_TERM_CLOSURE_LAYER_ID) as { filter?: unknown })
      .filter as unknown[]

    expect(filter).toEqual(LONG_TERM_CLOSED_FILTER)
    // `downcase` over the raw value, so a layer that starts publishing
    // `CLOSED` keeps drawing its barrier rather than silently dropping it.
    expect(JSON.stringify(filter)).toContain('downcase')
  })

  it('drives line-width from the source attribute, as a second data-driven channel', () => {
    const paint = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>
    const taper = paint['line-width'] as unknown[]
    const width = seamTier(taper) as unknown[]

    // Wrapped in the zoom taper (#1306), and data-driven inside it.
    expect(taper[0]).toBe('interpolate')
    expect(taper[2]).toEqual(['zoom'])
    expect(width[0]).toBe('match')
    expect(width[1]).toEqual(['get', 'source'])
  })

  it('draws every through-route wider than every side trail, so the map has a subject', () => {
    // Width is what carries the hue-independent channel now, and a
    // through-route has to win it: a hiker who cannot tell colours apart - in
    // glare, in greyscale, or at all - still needs to find the trail the map
    // is about. Asserted over the whole primary tier rather than over the
    // centerline alone, because the tier is where a second system lands.
    const width = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>
    const others = Object.entries(TRAIL_LINE_WIDTHS)
      .filter(([source]) => !PRIMARY_TRAIL_SOURCES.includes(source))
      .map(([, w]) => w)

    expect(PRIMARY_TRAIL_SOURCES.length).toBeGreaterThan(0)
    for (const primary of PRIMARY_TRAIL_SOURCES) {
      for (const other of [...others, DEFAULT_TRAIL_LINE_WIDTH]) {
        expect(widthFor(seamTier(width['line-width']), primary)).toBeGreaterThan(other)
      }
    }
  })

  it('draws every source in the primary tier at the same through-route width', () => {
    // The tier is a role, not another name for the AT. The NYNJTC maintains
    // several trail systems, so a second through-route is a question of when
    // rather than if, and it should arrive by joining PRIMARY_TRAIL_SOURCES -
    // not by adding a layer, a width or a branch. Holding the whole list to
    // one width is what keeps that a one-line change; it also means this test
    // covers a source that does not exist yet, the day someone adds it.
    const paint = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>

    for (const source of PRIMARY_TRAIL_SOURCES) {
      expect(widthFor(seamTier(paint['line-width']), source)).toBe(PRIMARY_TRAIL_WIDTH)
    }
  })

  it('draws a source it has never heard of, rather than a zero-width line', () => {
    // A trail source imported later should reach the map on the fallback arm.
    // Drawn at nothing at all, it would be real data hidden behind a client
    // release - the same call poiLayers.ts makes for an unknown POI type.
    const paint = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>

    expect(
      widthFor(seamTier(paint['line-width']), 'some_source_added_in_2027'),
    ).toBeGreaterThan(0)
  })

  it('never lets a side trail be drawn over the AT centerline', () => {
    // The defect this exists to prevent, in the words a hiker would use: the
    // white line showing grey and blue stretches. A side trail and the
    // through-route it branches from share geometry for a stretch more often
    // than not, they are in ONE layer, and so whichever the export happened to
    // write last was the colour on screen. That reads as "the blaze changes
    // here" - a false statement, at a junction, which is the one place this
    // map cannot afford to make one.
    expect(sortKeyFor(BLAZE_LAYER_ID, CENTERLINE_SOURCE)).toBeGreaterThan(
      sortKeyFor(BLAZE_LAYER_ID, 'side_trails'),
    )
  })

  it('gives every through-route that same standing over every other source', () => {
    // Asserted over the tier rather than over the centerline alone, for the
    // same reason the width test is: a second through-route arrives by joining
    // PRIMARY_TRAIL_SOURCES, and it should inherit this rule on the way in.
    // The unknown source stands for one imported after this build - it may be
    // drawn, but not over the trail the map is about.
    const others = [
      ...Object.keys(TRAIL_LINE_WIDTHS).filter(
        (source) => !PRIMARY_TRAIL_SOURCES.includes(source),
      ),
      'some_source_added_in_2027',
    ]

    expect(PRIMARY_TRAIL_SOURCES.length).toBeGreaterThan(0)
    for (const primary of PRIMARY_TRAIL_SOURCES) {
      for (const other of others) {
        expect(sortKeyFor(BLAZE_LAYER_ID, primary)).toBeGreaterThan(
          sortKeyFor(BLAZE_LAYER_ID, other),
        )
      }
    }
  })

  it('sorts every trail layer the same way, so a casing cannot reintroduce the overlap', () => {
    // Nothing visible turns on this while every casing is one colour - but a
    // casing that ever stops being one colour would be the same bug again,
    // one layer down, and the rule belongs on the layer rather than on the
    // colour that currently makes it moot.
    const ids = trailLayerIds()

    expect(ids).toContain(TRAIL_CASING_LAYER_ID)
    for (const id of ids) {
      expect(sortKeyFor(id, CENTERLINE_SOURCE)).toBeGreaterThan(
        sortKeyFor(id, 'side_trails'),
      )
    }
  })

  it('draws a casing layer underneath the blaze layer, never over it', () => {
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(TRAIL_CASING_LAYER_ID)).toBeLessThan(ids.indexOf(BLAZE_LAYER_ID))
  })

  it('overhangs that casing by the same hairline under a side trail as under a through-route', () => {
    // A casing scaled proportionally instead of by a constant would be twice
    // as heavy under a through-route as under everything else, which reads as
    // a second, darker line rather than as an edge on the first one.
    // Evaluated by MapLibre's engine for a Blue line, since the day sheet's
    // casing width is a `case` over the blaze (see the near-white block
    // below) rather than the bare match.
    const spec = latest.paint_line['line-width']
    for (const theme of ['light', 'dark'] as const) {
      const built = buildMapStyle({ ...STYLE_OPTIONS, theme })
      for (const source of [...Object.keys(TRAIL_LINE_WIDTHS), 'anything_else']) {
        const feature = { source, blaze_color: 'Blue' }
        const casing = paintFor(built, TRAIL_CASING_LAYER_ID, 'line-width', spec, feature)
        const blaze = paintFor(built, BLAZE_LAYER_ID, 'line-width', spec, feature)
        expect(((casing as number) - (blaze as number)) / 2).toBe(CASING_OVERHANG)
      }
    }
  })

  it('draws the corridor-view sketch under the real trail, never over it', () => {
    // They overlap for one frame at most - the shell clears the sketch when
    // the real line lands (lib/useTrailData.ts) - and in that frame the real
    // line is what a hiker sees.
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(TRAIL_OVERVIEW_LAYER_ID)).toBeGreaterThan(-1)
    expect(ids.indexOf(TRAIL_OVERVIEW_LAYER_ID)).toBeLessThan(
      ids.indexOf(TRAIL_CASING_LAYER_ID),
    )
  })

  it('stops drawing that sketch at the pin seam, where 100 m starts to show', () => {
    // THE assertion in this pair (#869). No point on the overview is more
    // than 100 m from the surveyed centerline, which is 0.43 px at the seam
    // and 14 px at z14 - a trail drawn somewhere it does not go. The seam is
    // the same constant the waypoints use, because it is the same question:
    // above it the map stops being an overview and starts being something a
    // hiker reads a position off.
    expect(layer(TRAIL_OVERVIEW_LAYER_ID).maxzoom).toBe(CORRIDOR_MAX_ZOOM)
  })

  it('paints the sketch with the trail expressions rather than a second set', () => {
    // The swap has to be invisible: same colour, same width, off the same two
    // published properties. Two appearances would be two things to keep in
    // step, and the drift would show as the line changing when the real one
    // arrives.
    const sketch = layer(TRAIL_OVERVIEW_LAYER_ID).paint as Record<string, unknown>
    const blaze = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>
    const network = layer(NETWORK_OVERVIEW_LAYER_ID).paint as Record<string, unknown>

    // Width from the side it is standing in for - this style has the A.T.
    // taken, so the sketch carries the taken taper.
    expect(sketch['line-width']).toEqual(blaze['line-width'])
    // Colour as the network sketch paints its haze: no casing pair, so a
    // near-white line has to be inked dark or it has no edge at all (#1306,
    // DARK_INKED_BLAZE_LAYER_IDS) - the one place it differs from the
    // cased line it stands in for. The network sketch reaches that rule
    // through a per-feature case since #1586 (sketchLineColor), its
    // through-routes being cased; the A.T.'s sketch takes the rule bare.
    expect(sketch['line-color']).toEqual(blazeLineColor({ theme: 'light' }, false))
    expect((network['line-color'] as unknown[])[3]).toEqual(sketch['line-color'])
  })

  it('opens with an empty sketch, so a launch with no overview draws nothing', () => {
    const source = style().sources[TRAIL_OVERVIEW_SOURCE_ID] as {
      data: { features: unknown[] }
    }

    expect(source.data.features).toEqual([])
  })

  it('renders the topo raster beneath every trail layer', () => {
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf('topo')).toBeLessThan(ids.indexOf(TRAIL_CASING_LAYER_ID))
  })

  it('paints a background under everything, so no camera position can show black', () => {
    // The corridor archive is a 30-mile strip. Panning off it, zooming out
    // below its minzoom, or opening the app before the download finishes all
    // leave the topo raster with nothing to draw - and a style with no
    // background layer draws nothing at all there, which composites to black.
    const backdrop = layer(BACKDROP_LAYER_ID)

    expect(backdrop.type).toBe('background')
    expect((backdrop.paint as Record<string, unknown>)['background-color']).toBe(
      MAP_BACKGROUND_COLOR,
    )
  })

  it('puts that background first, beneath every other layer', () => {
    expect(style().layers[0].id).toBe(BACKDROP_LAYER_ID)
  })

  it('needs no source for the background, so it survives a missing archive', () => {
    // A background layer bound to a source would go blank in exactly the case
    // it exists to cover: the archive absent or unreadable.
    expect(layer(BACKDROP_LAYER_ID)).not.toHaveProperty('source')
  })

  it('uses fully opaque paper, not a colour with alpha that black could show through', () => {
    expect(MAP_BACKGROUND_COLOR).toMatch(/^#[0-9a-f]{6}$/i)
  })

  it('reads the basemap from the pmtiles archive URL it was given', () => {
    const source = style().sources[TOPO_SOURCE_ID] as Record<string, unknown>

    expect(source.type).toBe('raster')
    expect(source.url).toBe(STYLE_OPTIONS.topoArchiveUrl)
  })

  it('reads trails from the local exported file, with no network path', () => {
    const source = style().sources[TRAILS_SOURCE_ID] as Record<string, unknown>

    expect(source.data).toBe(STYLE_OPTIONS.trailsUrl)
  })

  it('never lets the tiler simplify a whole trail segment away, for pre-merge data', () => {
    // geojson-vt's per-zoom tolerance does not only thin vertices - it drops
    // any whole feature shorter than the tolerance for that zoom, ~700 m at
    // z5 under the default. The pre-merge centerline was ~3,000 surveyed
    // segments averaging ~1.2 km, so at corridor zooms runs of consecutive
    // short segments vanished together and the AT drew with miles-long gaps
    // that are not in the data (#160). Zero is the one tolerance under which
    // the drop rule cannot fire, and it stays the answer for every copy of
    // the data that predates the chain merge - including when the caller
    // says nothing, because "cannot tell" must round toward the missing
    // performance, never toward a missing trail.
    const source = style().sources[TRAILS_SOURCE_ID] as Record<string, unknown>

    expect(source.tolerance).toBe(0)
  })

  it('returns to per-zoom simplification once the stored trails are merged chains', () => {
    // #161: the export merges the centerline into maximal chains far above
    // the drop bar at any zoom, so for that shape the default tolerance is
    // safe - and buys back the vertex thinning `tolerance: 0` disables.
    // Omitting the property (rather than writing the default's number) is
    // deliberate: the default lives in geojson-vt, and restating it here
    // would pin a value this file has no say over.
    const source = buildMapStyle({ ...STYLE_OPTIONS, trailsMerged: true }).sources[
      TRAILS_SOURCE_ID
    ] as Record<string, unknown>

    expect(source).not.toHaveProperty('tolerance')
  })

  it('spells OpenStreetMap out in full, which is what ODbL attribution actually requires', () => {
    // WIREFRAMES.md's map-corner copy shows the "© OSM" shorthand, but its own
    // Assets section requires a visible "© OpenStreetMap" - the abbreviation
    // does not satisfy the licence. Full form wins.
    expect(OSM_CREDIT).toContain('© OpenStreetMap')
  })

  it('gives every third-party data source an attribution, so none ships uncredited', () => {
    const sources = style().sources as Record<string, Record<string, unknown>>

    for (const id of [TOPO_SOURCE_ID, TRAILS_SOURCE_ID, POI_SOURCE_ID]) {
      expect(sources[id].attribution).toBeTruthy()
    }
  })

  it('credits nobody for the reports, because there is nobody to credit', () => {
    // The closures and the serious warnings are hikers' own observations,
    // moderated by the clubs that maintain the trail. They contain no
    // third-party data at all, so an attribution here would not be a
    // formality - map/credits.ts assembles the corner out of whichever
    // sources are actually on screen, and a "© OpenStreetMap" over a closure
    // somebody walked up to and photographed is a false statement about where
    // it came from.
    //
    // Enumerated rather than skipped so the absence is a decision on the
    // record, and so the test above cannot be read as covering these too.
    const sources = style().sources as Record<string, Record<string, unknown>>

    for (const id of [CLOSURE_SOURCE_ID, WARNING_SOURCE_ID]) {
      expect(sources[id].attribution).toBeUndefined()
    }
  })

  it('credits each source for the data IT is, not for the whole app', () => {
    // All three used to carry one composed "USGS US Topo · © OpenStreetMap
    // contributors", which made the corner's job impossible: three sources
    // declaring one string cannot say which of them is drawing, so the corner
    // had to guess and guessed wrong (map/credits.ts). The raster IS the USGS
    // survey; the trail lines and the pins contain none of it.
    const sources = style().sources as Record<string, Record<string, unknown>>

    expect(sources[TOPO_SOURCE_ID].attribution).toBe(USGS_TOPO_CREDIT)
    expect(sources[TRAILS_SOURCE_ID].attribution).not.toContain(USGS_TOPO_CREDIT)
    expect(sources[POI_SOURCE_ID].attribution).not.toContain(USGS_TOPO_CREDIT)
  })
})

describe('POI pins', () => {
  it('draws them at all, which for a long time it did not', () => {
    // The regression this file exists to prevent from coming back: shelters,
    // water, campsites, resupply and crossings were fetched, stored,
    // searchable and counted in the legend, and the style had no layer that
    // could put any of them on the map. "Which of these is closest to me" is a
    // map question, and it could only be answered through a list.
    expect(layer(POI_LAYER_ID).type).toBe('symbol')
  })

  it('draws every pin under the trail line, never over it', () => {
    // REVERSED 2026-09-20, on the maintainer's instruction: "The Trail line
    // should sit over the POI's. The user can zoom in to zee the POI."
    //
    // It is a paint-order change and nothing more - the pins allow overlap
    // and ignore placement, so nothing about which marks EXIST moves with it.
    // What a hiker gets is a trail line that stays a continuous line across a
    // crowded shelter cluster instead of being chewed by the pins on it.
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(POI_LAYER_ID)).toBeLessThan(ids.indexOf(BLAZE_LAYER_ID))
    // Both halves of the split, so a trail nobody has taken covers them too.
    expect(ids.indexOf(POI_LAYER_ID)).toBeLessThan(ids.indexOf(BLAZE_UNTAKEN_LAYER_ID))
  })

  it('starts the POI source empty, to be filled once the download lands', () => {
    // POIs are read out of IndexedDB long after the map is built. Baking them
    // into the style would mean rebuilding the style to show them, and a style
    // rebuild takes the WebGL context down with it.
    const source = style().sources[POI_SOURCE_ID] as Record<string, unknown>

    expect(source.type).toBe('geojson')
    expect(source.data).toEqual({ type: 'FeatureCollection', features: [] })
  })

  it('declares the archive @2x, paired with the coverage math it changes', () => {
    // tileSize 256 over 512px tiles (#191): retina phones get the tiles'
    // full resolution, and MapLibre requests tiles one level deeper than
    // the camera. archiveCoverage.ts's floor arithmetic must carry exactly
    // that offset - this is the pairing its comment points at, asserted so
    // a change to either is a failing test rather than an invisible
    // off-by-one at the archive floor.
    const topo = style().sources[TOPO_SOURCE_ID] as { tileSize?: number }

    expect(topo.tileSize).toBe(256)
    expect(CAMERA_ZOOM_TILE_OFFSET).toBe(Math.log2(512 / 256))
  })

  it('asks for text only from the bundled glyph endpoint, never from a network host', () => {
    // THIS USED TO ASSERT THE OPPOSITE, and the change is deliberate (#930).
    //
    // It read "declares no glyphs URL, and so must never ask for text",
    // reasoning that "fonts are fetched, there is no network on a mountain".
    // The rule that protects is right and still holds; the proxy it used to
    // enforce it - no text anywhere on the offline sheet - stopped being the
    // only way to get there, and #930's trail-name labels need text on both
    // sheets.
    //
    // What actually makes text safe here is that the endpoint is the app's own
    // origin and its 256 ranges are PRECACHED: vite.config.ts puts
    // `glyphs/**/*.pbf` in globPatterns for exactly this failure ("labels
    // render in town and vanish in airplane mode"), and
    // scripts/check-build-output.mjs fails the build if a range is missing
    // from the generated manifest. So the assertion is now the real invariant
    // rather than its proxy: text may exist, and every glyph it needs must
    // come from somewhere a service worker can hold.
    expect(style().glyphs).toBe(BUNDLED_GLYPHS)
    expect(BUNDLED_GLYPHS).not.toMatch(/^[a-z]+:\/\//i)
  })

  it('never leaves a text-field in a style with no glyph endpoint to render it', () => {
    // The other half, and the one that survives unchanged in spirit: a
    // `text-field` in a style with no `glyphs` is a per-glyph load failure in
    // the field and nowhere else. Written as an implication rather than a
    // prohibition so it keeps biting if the endpoint is ever made conditional
    // again.
    const drawn = style()
    const usesText = drawn.layers.some(
      (l) =>
        (l.layout as Record<string, unknown> | undefined)?.['text-field'] !== undefined,
    )

    if (usesText) expect(drawn.glyphs).toBeDefined()
  })
})

describe('the safety overlays', () => {
  it('draws the closure band over the blaze, not under it', () => {
    // The entire job of the band. Under the trail line it would be a closure
    // the trail is drawn straight through, which is a picture of an open
    // trail - and lib/closureStyle.ts's careful width and texture differences
    // would all be spent on something nobody can see.
    //
    // Drawn OVER is not the same as hiding, and that is the tape's whole
    // point: its gaps are transparent, so the blaze underneath still shows
    // between the stripes and a hiker can read WHICH trail is shut.
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(BLAZE_LAYER_ID)).toBeLessThan(ids.indexOf(CLOSURE_LAYER_ID))
  })

  it('draws a serious warning over every waypoint pin', () => {
    // Belt and braces with warningLayers.ts's `icon-allow-overlap`: that keeps
    // the pin from being dropped, this keeps it from being covered. A warning
    // underneath a shelter pin is as unread as one that was decluttered away.
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(POI_LAYER_ID)).toBeLessThan(ids.indexOf(WARNING_LAYER_ID))
  })

  it('binds each overlay to its own source, never to the trail source', () => {
    // A closure drawn from TRAILS_SOURCE_ID would need a filter to pick out
    // the closed features, and there are none in that file - the geometry is
    // sliced client-side from mile markers (map/closureLayers.ts).
    const bySource = Object.fromEntries(
      style()
        .layers.filter((l) => 'source' in l)
        .map((l) => [l.id, (l as { source: string }).source]),
    )

    expect(bySource[CLOSURE_LAYER_ID]).toBe(CLOSURE_SOURCE_ID)
    expect(bySource[WARNING_LAYER_ID]).toBe(WARNING_SOURCE_ID)
  })

  it('starts both sources empty, because both arrive over the network', () => {
    // And very often never arrive at all - this is an offline-first app whose
    // backend is reachable only with signal. Empty is the honest opening
    // state, and App.tsx keeps "empty" and "could not ask" apart above it.
    for (const id of [CLOSURE_SOURCE_ID, WARNING_SOURCE_ID]) {
      const source = style().sources[id] as Record<string, unknown>

      expect(source.type).toBe('geojson')
      expect(source.data).toEqual({ type: 'FeatureCollection', features: [] })
    }
  })
})

describe('the canvas under light and dark', () => {
  // The chrome follows `data-theme` through the design tokens; the canvas
  // cannot, because it is WebGL. These are the three things that have to
  // change instead, and the one that deliberately does not.
  const styled = (
    theme: 'light' | 'dark',
    background: 'usgs_topo_offline' | 'hiking_topo_live' = 'usgs_topo_offline',
  ) => buildMapStyle({ ...STYLE_OPTIONS, background, theme })

  const layerIn = (built: ReturnType<typeof buildMapStyle>, id: string) => {
    const found = built.layers.find((l) => l.id === id)
    if (found === undefined) throw new Error(`no layer "${id}" in the style`)
    return found.paint as Record<string, unknown>
  }

  it('defaults to light, so a caller with no opinion builds what it always built', () => {
    expect(
      layerIn(buildMapStyle(STYLE_OPTIONS), BACKDROP_LAYER_ID)['background-color'],
    ).toBe(MAP_BACKGROUND_COLOR)
  })

  it('paints the backdrop in the theme, so a cold start is never a white flash', () => {
    // attachMapAppearance can repaint a live map, but it necessarily runs
    // after the map exists. On a phone at night, one white frame is the thing
    // the theme was chosen to avoid.
    expect(layerIn(styled('light'), BACKDROP_LAYER_ID)['background-color']).toBe(
      MAP_BACKDROP.light,
    )
    expect(layerIn(styled('dark'), BACKDROP_LAYER_ID)['background-color']).toBe(
      MAP_BACKDROP.dark,
    )
  })

  it('keeps the light backdrop identical to the paper every other file reads', () => {
    // chrome.css's pre-WebGL fallback is keyed to this one tone. A second
    // paper would show as a seam at the handover.
    expect(MAP_BACKDROP.light).toBe(MAP_BACKGROUND_COLOR)
  })

  it('uses opaque colours for both backdrops, not alpha black could show through', () => {
    for (const colour of Object.values(MAP_BACKDROP)) {
      expect(colour).toMatch(/^#[0-9a-f]{6}$/i)
    }
  })

  it('dims the downloaded archive rather than pretending it can go dark', () => {
    // US Topo quads are pre-rendered raster - their ink is pixels, and nothing
    // here knows which pixels are contours. So the layer is turned down.
    const dark = layerIn(styled('dark'), TOPO_LAYER_ID)

    expect(dark['raster-brightness-max']).toBe(
      ARCHIVE_RASTER_PAINT.dark['raster-brightness-max'],
    )
    expect(dark['raster-brightness-max'] as number).toBeLessThan(1)
  })

  it('leaves the archive at full strength under the light theme', () => {
    const light = layerIn(styled('light'), TOPO_LAYER_ID)

    expect(light['raster-brightness-max']).toBe(1)
    expect(light['raster-saturation']).toBe(0)
  })

  it('keeps the dim readable rather than handsome', () => {
    // The one screen a hiker uses to decide where to walk. 0.3 makes a better
    // screenshot and a sheet whose 1:24,000 contour labels cannot be read.
    expect(ARCHIVE_RASTER_PAINT.dark['raster-brightness-max']).toBeGreaterThanOrEqual(0.5)
  })

  it('names every archive property in both themes, so switching back restores it', () => {
    // These are applied to a LIVE map. A property set under one theme and
    // absent from the other would stay at the dark value forever after one
    // trip through dark mode.
    expect(Object.keys(ARCHIVE_RASTER_PAINT.dark).sort()).toEqual(
      Object.keys(ARCHIVE_RASTER_PAINT.light).sort(),
    )
  })

  it('draws the live sheet in the dark palette', () => {
    const dark = layerIn(styled('dark', 'hiking_topo_live'), LIVE_TOPO_LAYER_IDS.wood)

    expect(dark['fill-color']).toBe(TOPO_PALETTE_DARK.wood)
  })

  it('leaves the blaze colours alone, because they mean something', () => {
    // A blue blaze is a blue blaze on paper and on ink. Re-hueing the trail
    // lines per theme would make the map lie about which trail a hiker is
    // standing on, which is a different and much worse problem than a bright
    // map at night. Every hue but the near-white ones, which are the
    // exception the block below argues - they have no hue to keep on paper.
    const spec = latest.paint_line['line-color']
    for (const blaze of ['Blue', 'Yellow', 'Orange', 'Red', 'Green', 'Purple', 'Aqua']) {
      const feature = { source: 'side_trails', blaze_color: blaze }
      expect(
        paintFor(styled('dark'), BLAZE_LAYER_ID, 'line-color', spec, feature),
      ).toEqual(paintFor(styled('light'), BLAZE_LAYER_ID, 'line-color', spec, feature))
    }
  })

  it('validates in both themes', () => {
    for (const theme of ['light', 'dark'] as const) {
      expect(validateStyleMin(styled(theme, 'hiking_topo_live'), latest)).toEqual([])
    }
  })
})

describe('attachMapAppearance', () => {
  // Repaints a map that is already built. Not an optimisation: swapping the
  // style out drops the WebGL context, and with it the POI source pushed in
  // from IndexedDB, every archive tile in flight, and the camera. A hiker who
  // taps "Dark" while walking must not lose the map they were reading.
  it('repaints the backdrop, the archive and the sheet in place', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID, LIVE_TOPO_LAYER_IDS.wood]

    attachMapAppearance(m as never, { theme: 'dark' })

    expect(m.paintProperties.get(`${BACKDROP_LAYER_ID}/background-color`)).toBe(
      MAP_BACKDROP.dark,
    )
    expect(m.paintProperties.get(`${TOPO_LAYER_ID}/raster-brightness-max`)).toBe(
      ARCHIVE_RASTER_PAINT.dark['raster-brightness-max'],
    )
    expect(m.paintProperties.get(`${LIVE_TOPO_LAYER_IDS.wood}/fill-color`)).toBe(
      TOPO_PALETTE_DARK.wood,
    )
  })

  it('never swaps the style out, and never tears the map down', async () => {
    // The whole point. `setStyle` would drop the WebGL context; `remove` would
    // take the GPS watcher and the camera with it.
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID, LIVE_TOPO_LAYER_IDS.wood]

    attachMapAppearance(m as never, { theme: 'dark' })

    expect(m.styles).toEqual([])
    expect(m.removed).toBe(false)
  })

  it('restores the light values on the way back', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID, LIVE_TOPO_LAYER_IDS.wood]

    attachMapAppearance(m as never, { theme: 'dark' })()
    attachMapAppearance(m as never, { theme: 'light' })

    expect(m.paintProperties.get(`${BACKDROP_LAYER_ID}/background-color`)).toBe(
      MAP_BACKDROP.light,
    )
    expect(m.paintProperties.get(`${TOPO_LAYER_ID}/raster-brightness-max`)).toBe(1)
    expect(m.paintProperties.get(`${LIVE_TOPO_LAYER_IDS.wood}/fill-color`)).toBe(
      TOPO_PALETTE.wood,
    )
  })

  it('still repaints the backdrop where the live sheet is not in the style', async () => {
    // The downloaded background has none of the sheet's layers. Folding the
    // two waits into one probe would leave the backdrop waiting on a layer
    // that is never coming, and the canvas paper-white behind a dark app.
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID]

    attachMapAppearance(m as never, { theme: 'dark' })

    expect(m.paintProperties.get(`${BACKDROP_LAYER_ID}/background-color`)).toBe(
      MAP_BACKDROP.dark,
    )
  })

  it('waits for a style that has not brought its layers yet', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})

    attachMapAppearance(m as never, { theme: 'dark' })
    expect(m.paintProperties.size).toBe(0)

    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID, LIVE_TOPO_LAYER_IDS.wood]
    m.emit('styledata')

    expect(m.paintProperties.get(`${BACKDROP_LAYER_ID}/background-color`)).toBe(
      MAP_BACKDROP.dark,
    )
    expect(m.paintProperties.get(`${LIVE_TOPO_LAYER_IDS.wood}/fill-color`)).toBe(
      TOPO_PALETTE_DARK.wood,
    )
  })

  it('detaches without writing anything', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})

    attachMapAppearance(m as never, { theme: 'dark' })()
    m.layerIds = [BACKDROP_LAYER_ID, TOPO_LAYER_ID, LIVE_TOPO_LAYER_IDS.wood]
    m.emit('styledata')

    expect(m.paintProperties.size).toBe(0)
  })
})

describe('the map style and red light (MAP_STYLE_SPEC.md)', () => {
  const TRAIL_LAYER_IDS = [
    BACKDROP_LAYER_ID,
    TOPO_LAYER_ID,
    ...TRAIL_CASING_LAYER_IDS,
    ...BLAZE_LINE_LAYER_IDS,
    TRAIL_BADGE_LAYER_ID,
    LIVE_TOPO_LAYER_IDS.wood,
  ]

  it('treats night_hike as a dark sheet even under the light theme', () => {
    // A hiker readying night vision before dusk picks the style, not the
    // whole app's theme - and everything keyed to "dark sheet" has to agree:
    // the backdrop, the archive's dimming, and the palette itself.
    const appearance = { theme: 'light', mapStyle: 'night_hike' } as const

    expect(sheetIsDark(appearance)).toBe(true)
    expect(mapBackdrop(appearance)).toBe(MAP_BACKDROP.dark)
    expect(archiveRasterPaint(appearance)).toBe(ARCHIVE_RASTER_PAINT.dark)
  })

  it('keeps field by day a day sheet, red-light toggle armed or not', () => {
    expect(sheetIsDark({ theme: 'light', mapStyle: 'field' })).toBe(false)
    // The toggle refines night_hike only; armed under field it changes nothing.
    expect(sheetIsDark({ theme: 'light', mapStyle: 'field', redLight: true })).toBe(false)
    expect(redLightActive({ theme: 'light', mapStyle: 'field', redLight: true })).toBe(
      false,
    )
  })

  it('gives red light its own ink, the red palette halo, so halos dissolve into ground', () => {
    const appearance = { mapStyle: 'night_hike', redLight: true } as const

    expect(redLightActive(appearance)).toBe(true)
    expect(mapBackdrop(appearance)).toBe(TOPO_PALETTE_RED.labelHalo)
  })

  it('inks each sheet its own casing - field at label black, dark sheets near-black', () => {
    expect(trailCasingColor({ theme: 'light' })).toBe(TOPO_PALETTE.label)
    // Dark sheets drop the casing into ground rather than keeping a warm
    // hairline: on ink the blaze itself is the edge.
    expect(trailCasingColor({ theme: 'dark' })).toBe('#060907')
    expect(trailCasingColor({ mapStyle: 'night_hike' })).toBe('#060907')
    expect(trailCasingColor({ mapStyle: 'parchment' })).toBe('#241d12')
  })

  it('overrides the blazes to one red under red light, and only there', () => {
    // A blaze colour is a fact about the ground. The override is the honest
    // form of a loss that red light imposes anyway - every hue would render
    // as murky dark red - so it applies exactly when the red palette does.
    for (const cased of [true, false]) {
      expect(blazeLineColor({ mapStyle: 'night_hike', redLight: true }, cased)).toBe(
        RED_LIGHT_BLAZE_COLOR,
      )
      expect(blazeLineColor({ mapStyle: 'night_hike' }, cased)).toBe(
        BLAZE_MATCH_EXPRESSION,
      )
      expect(blazeLineColor({ theme: 'dark' }, cased)).toBe(BLAZE_MATCH_EXPRESSION)
    }
  })

  it('seeds a red-light cold start red in its first frame', () => {
    const built = buildMapStyle({
      ...STYLE_OPTIONS,
      background: 'hiking_topo_live',
      mapStyle: 'night_hike',
      redLight: true,
    })
    const paintOf = (id: string) =>
      (built.layers.find((l) => l.id === id)?.paint ?? {}) as Record<string, unknown>

    expect(paintOf(BLAZE_LAYER_ID)['line-color']).toBe(RED_LIGHT_BLAZE_COLOR)
    expect(paintOf(BACKDROP_LAYER_ID)['background-color']).toBe(
      TOPO_PALETTE_RED.labelHalo,
    )
    expect(paintOf(LIVE_TOPO_LAYER_IDS.wood)['fill-color']).toBe(TOPO_PALETTE_RED.wood)
  })

  it('still validates as a MapLibre style under night_hike and red light', () => {
    for (const redLight of [false, true]) {
      const built = buildMapStyle({
        ...STYLE_OPTIONS,
        background: 'hiking_topo_live',
        mapStyle: 'night_hike',
        redLight,
      })
      expect(validateStyleMin(built, latest)).toEqual([])
    }
  })

  it('repaints casing and blaze in place on an appearance change, and restores', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [...TRAIL_LAYER_IDS]

    attachMapAppearance(m as never, { mapStyle: 'night_hike', redLight: true })()
    attachMapAppearance(m as never, { theme: 'light' })

    // Leaving red light is a true restore: the blaze colour goes back
    // exactly as buildMapStyle spells it for the day sheet (the shared match
    // with near-white inked as casing), and the casing returns to the field
    // ink at the day sheet's width.
    // Both halves are cased, so both restore to the plain match: a white
    // blaze keeps its own colour and its casing (2026-09-10).
    for (const id of [BLAZE_LAYER_ID, BLAZE_UNTAKEN_LAYER_ID]) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toEqual(
        blazeLineColor({ theme: 'light' }, true),
      )
    }
    expect(m.paintProperties.get(`${TRAIL_OVERVIEW_LAYER_ID}/line-color`)).toEqual(
      blazeLineColor({ theme: 'light' }, false),
    )
    expect(m.paintProperties.get(`${TRAIL_CASING_LAYER_ID}/line-color`)).toBe(
      TOPO_PALETTE.label,
    )
    expect(m.paintProperties.get(`${BACKDROP_LAYER_ID}/background-color`)).toBe(
      MAP_BACKDROP.light,
    )
    expect(m.styles).toEqual([])
  })
})

/**
 * A blaze colour is a fact about the ground, and zoom is not a hiker's choice.
 *
 * The corridor view (#598) draws the trail differently BELOW the seam: the
 * 38.5 miles ATC's centerline names no maintaining club for render in the
 * neutral grey, dashed. That is a deliberate relaxation of WIREFRAMES.md §3's
 * no-dash rule, scoped by the maintainer on 2026-08-19 to
 * z <= CORRIDOR_MAX_ZOOM, on the grounds that down there the line is
 * representational - 2.5 px standing for 2,197 miles, with no contours behind
 * it and nobody following it.
 *
 * This file asserts the OTHER half of that decision, which is the half a
 * later change can break without anybody noticing: ABOVE the seam a blaze
 * renders in its real colour, at every zoom. style.ts already says why, in
 * RED_LIGHT_BLAZE_COLOR's own docstring - "a blaze colour is a fact about the
 * ground, and recolouring facts is exactly what this map exists not to do".
 *
 * Red light is the one sanctioned exception and the distinction is the whole
 * point: it is an APPEARANCE, armed deliberately by a hiker who has accepted
 * the loss and can disarm it. A zoom-varying colour is neither chosen nor
 * reversible by anyone reading the map, which is why the corridor view's
 * treatments have to live in their own layer capped at the seam rather than
 * in this one's paint.
 *
 * The blazes are spelled out rather than imported from blaze.ts's private
 * table on purpose: this is the list a reviewer should have to read.
 */
describe('a blaze never changes colour where a hiker is navigating by it (#598)', () => {
  const BLAZES = [
    'White',
    'Blue',
    'Yellow',
    'Orange',
    'Red',
    'Green',
    'Purple',
    'None',
    'Other',
    'Unknown',
  ]

  /** The seam itself, and a spread of the zooms a hiker actually navigates at. */
  const NAVIGATIONAL_ZOOMS = [CORRIDOR_MAX_ZOOM, 10, 11, 12, 13, 14, 16, 18, 22]

  const APPEARANCES: {
    name: string
    options: Partial<typeof STYLE_OPTIONS> & Record<string, unknown>
  }[] = [
    { name: 'field by day', options: { theme: 'light', mapStyle: 'field' } },
    { name: 'the dark sheet', options: { theme: 'dark', mapStyle: 'field' } },
    { name: 'night hike', options: { theme: 'dark', mapStyle: 'night_hike' } },
    {
      name: 'night hike under red light',
      options: { theme: 'dark', mapStyle: 'night_hike', redLight: true },
    },
  ]

  /** The blaze layer's `line-color`, evaluated by MapLibre's own engine. */
  function blazeColorAt(
    options: Record<string, unknown>,
    blazeColor: string,
    zoom: number,
  ): string {
    const built = buildMapStyle({ ...STYLE_OPTIONS, ...options })
    const found = built.layers.find((l) => l.id === BLAZE_LAYER_ID)
    if (found === undefined) throw new Error('no blaze layer in the style')
    const compiled = createExpression(
      (found.paint as Record<string, unknown>)['line-color'] as never,
      latest.paint_line['line-color'] as never,
    )
    if (compiled.result === 'error') {
      throw new Error('the blaze layer’s line-color is not a valid expression')
    }
    return JSON.stringify(
      compiled.value.evaluate({ zoom }, {
        properties: { blaze_color: blazeColor },
      } as never),
    )
  }

  /** Whether an expression reads the zoom at all, at any depth. */
  function readsZoom(expression: unknown): boolean {
    if (!Array.isArray(expression)) return false
    if (expression[0] === 'zoom') return true
    return expression.some(readsZoom)
  }

  it.each(APPEARANCES)(
    'paints every blaze the same colour at every navigational zoom — $name',
    ({ options }) => {
      for (const blaze of BLAZES) {
        const atTheSeam = blazeColorAt(options, blaze, CORRIDOR_MAX_ZOOM)
        for (const zoom of NAVIGATIONAL_ZOOMS) {
          // Not `toEqual(atTheSeam)` on a collected array: naming the zoom in
          // the assertion is what makes a failure say WHERE the blaze moved.
          expect({ blaze, zoom, color: blazeColorAt(options, blaze, zoom) }).toEqual({
            blaze,
            zoom,
            color: atTheSeam,
          })
        }
      }
    },
  )

  it.each(APPEARANCES)(
    'never lets zoom into the blaze paint at all — $name',
    ({ options }) => {
      // The stronger statement, and the one that survives a future expression
      // this test did not think to evaluate: if the paint cannot read the zoom,
      // it cannot vary with it - above the seam or below.
      const built = buildMapStyle({ ...STYLE_OPTIONS, ...options })
      const found = built.layers.find((l) => l.id === BLAZE_LAYER_ID)
      if (found === undefined) throw new Error('no blaze layer in the style')
      expect(readsZoom((found.paint as Record<string, unknown>)['line-color'])).toBe(
        false,
      )
    },
  )

  it('keeps the blazes distinct from one another, so the rule has something to protect', () => {
    // Without this, collapsing every blaze to one hue would pass every
    // assertion above - it is perfectly zoom-invariant.
    const day = { theme: 'light', mapStyle: 'field' } as const
    const painted = new Set(BLAZES.map((blaze) => blazeColorAt(day, blaze, 14)))
    // Seven real hues; None, Other and Unknown share the neutral grey by
    // contract (blaze.ts), so ten blazes make eight colours.
    expect(painted.size).toBe(8)
  })

  it('takes red light as the one recolouring, and takes it honestly', () => {
    // MAP_STYLE_SPEC.md's decision: under red light every hue would render as
    // a barely-distinguishable dark red anyway, so the loss is taken openly -
    // one colour, every trail, and blaze identity moves to the tap sheet.
    const redLight = { theme: 'dark', mapStyle: 'night_hike', redLight: true } as const
    const painted = new Set(BLAZES.map((blaze) => blazeColorAt(redLight, blaze, 14)))
    expect(painted.size).toBe(1)
    // And it is still a choice rather than a zoom - covered by the cases
    // above, which run this appearance through both.
    expect(redLightActive(redLight)).toBe(true)
  })
})

describe('the trails other organizations maintain (#950)', () => {
  const ids = () => style().layers.map((l) => l.id)

  it('declares its own source, because the two artifacts are separately licensed', () => {
    // One MapLibre GeoJSON source takes one `data`. These lines ship as their
    // own artifact because publish.py holds them back while NYS OPRHP's and
    // NYNJTC's reuse terms are unstated, so two artifacts is two sources -
    // see NEARBY_TRAILS_SOURCE_ID for the whole argument.
    expect(style().sources[NEARBY_TRAILS_SOURCE_ID]).toBeDefined()
  })

  it('is a vector source over the published tiles, read by range (#1257)', () => {
    // One shape of style whatever the bucket holds: the tiles are asked for
    // through a scheme networkTiles.ts answers, and a bucket with no archive
    // answers every tile empty rather than changing the style. The zoom range
    // is the archive's - lib/config.ts holds both ends against the pipeline's.
    expect(style().sources[NEARBY_TRAILS_SOURCE_ID]).toEqual({
      type: 'vector',
      tiles: [NETWORK_TILES_URL],
      minzoom: NEARBY_TRAILS_TILES_MIN_ZOOM,
      maxzoom: NEARBY_TRAILS_TILES_MAX_ZOOM,
      attribution: expect.any(String),
    })
  })

  it('never asks the network tiles for a zoom the cut does not hold', () => {
    // The invariant that actually matters, and it is not the pin seam any
    // more (#1585): the sketch's ceiling IS the tiles' floor, or a band of
    // ground draws no trail but the A.T.
    //
    // Two halves, and only one of them is symmetric (#1613). Where the
    // SKETCH stops the TILES must start - exactly, or the band appears. What
    // the ARCHIVE holds under that is free: the cut reaches down to z5 now so
    // cut_cells.py has z<=8 tiles to route into a context artifact, and those
    // zooms are tiles nothing currently asks for. That costs archive bytes
    // nobody reads. The reverse - a layer asking below the cut - costs a
    // hiker every other organization's trail, silently, because a vector
    // source asked for a zoom its archive does not hold draws nothing and
    // says nothing.
    //
    // This was spelled `toBe` on both lines, and that is how lowering the cut
    // took the sketch's ceiling to z5 with it and handed the corridor view to
    // tiles no release holds.
    expect(layer(NEARBY_BLAZE_LAYER_ID).minzoom).toBe(CORRIDOR_MAX_ZOOM)
    expect(layer(NEARBY_BLAZE_LAYER_ID).minzoom).toBeGreaterThanOrEqual(
      NEARBY_TRAILS_TILES_MIN_ZOOM,
    )
  })

  it('names the one layer inside the tiles on every layer drawn from them', () => {
    // A vector layer with no source-layer, or the wrong one, draws nothing and
    // says nothing - the quietest failure a tileset has. Every layer over this
    // source, not a sample, so a fourth layer added later cannot forget it.
    const over = style().layers.filter(
      (l) => 'source' in l && l.source === NEARBY_TRAILS_SOURCE_ID,
    ) as { 'source-layer'?: string }[]

    expect(over.length).toBeGreaterThanOrEqual(4)
    for (const l of over) expect(l['source-layer']).toBe(NETWORK_TILES_LAYER)
  })

  it('draws the network under the chosen trail, both lines and casings', () => {
    // Opacity says which SYSTEM a line belongs to; ORDER is what keeps the
    // chosen trail's pixels. Half the A.T.'s length in Harriman runs within
    // 150 m of another marked trail (#771), so where the two are coincident
    // the last-drawn line wins whatever its opacity - and it must not be the
    // nearby one.
    const order = ids()
    expect(order.indexOf(NEARBY_BLAZE_LAYER_ID)).toBeLessThan(
      order.indexOf(TRAIL_CASING_LAYER_ID),
    )
    expect(order.indexOf(NEARBY_TRAIL_CASING_LAYER_ID)).toBeLessThan(
      order.indexOf(NEARBY_BLAZE_LAYER_ID),
    )
  })

  it('paints a nearby trail with the same expressions the chosen trail is painted with', () => {
    // THE TEST THE SECOND SOURCE EXISTS TO NEED. Two instances of one
    // treatment, not two treatments that currently agree: a channel added to
    // one and not the other is a nearby trail that stops looking like a
    // trail, and nothing else in the build would catch it.
    //
    // `minzoom` and `source-layer` are the TWO permitted differences - the
    // seam, and the layer inside the tiles - and each is asserted on its own
    // elsewhere in this block, so that admitting them here cannot quietly
    // admit a third.
    expect(layer(NEARBY_BLAZE_LAYER_ID)).toEqual({
      ...layer(BLAZE_LAYER_ID),
      id: NEARBY_BLAZE_LAYER_ID,
      source: NEARBY_TRAILS_SOURCE_ID,
      'source-layer': NETWORK_TILES_LAYER,
      minzoom: CORRIDOR_MAX_ZOOM,
    })
    expect(layer(NEARBY_TRAIL_CASING_LAYER_ID)).toEqual({
      ...layer(TRAIL_CASING_LAYER_ID),
      id: NEARBY_TRAIL_CASING_LAYER_ID,
      source: NEARBY_TRAILS_SOURCE_ID,
      'source-layer': NETWORK_TILES_LAYER,
      minzoom: CORRIDOR_MAX_ZOOM,
    })
  })

  it('draws a shared stretch as two halves of one line over both stacks (#1384)', () => {
    // map/sharedGround.ts: a casing that is also the mask, then each half at
    // half its own width, offset by a quarter of it to its own side.
    const casing = layer(SHARED_GROUND_CASING_LAYER_ID)
    const blaze = layer(SHARED_GROUND_BLAZE_LAYER_ID)
    for (const l of [casing, blaze] as Array<{
      source?: string
      'source-layer'?: string
      minzoom?: number
      filter?: unknown
    }>) {
      expect(l.source).toBe(NEARBY_TRAILS_SOURCE_ID)
      expect(l['source-layer']).toBe(NETWORK_TILES_LAYER)
      expect(l.minzoom).toBe(CORRIDOR_MAX_ZOOM)
      expect(l.filter).toEqual(SHARED_GROUND_FILTER)
    }
    // The mask is opaque, unlike every other casing's 0.7 - it is drawn
    // over two lines rather than under one.
    expect((casing.paint as Record<string, unknown>)['line-opacity']).toBe(1)

    // The halves and their casing, evaluated the way MapLibre would: the
    // stretch is weighed at the HEAVIER of the two trails' tiers, each half
    // half of that, offset a quarter of it with the feature's own sign, the
    // casing the same hairline overhang around it.
    const spec = latest.paint_line
    const at = (
      id: string,
      property: string,
      zoom: number,
      properties: Record<string, unknown>,
    ) => {
      const compiled = createExpression(
        (layer(id).paint as Record<string, unknown>)[property] as never,
        spec[property as keyof typeof spec] as never,
      )
      if (compiled.result === 'error')
        throw new Error(`${property} on ${id} is not valid`)
      return compiled.value.evaluate({ zoom }, { properties } as never) as number
    }
    const pairs: Array<[string, string]> = [
      ['centerline', 'oprhp_trails'],
      ['oprhp_trails', 'centerline'],
      ['oprhp_trails', 'oprhp_trails'],
      ['nynjtc_long_path', 'oprhp_trails'],
    ]
    for (const zoom of [OVERVIEW_FAR_ZOOM, CORRIDOR_MAX_ZOOM, 14]) {
      for (const [source, concurrent_source] of pairs) {
        const stretch = Math.max(
          at(BLAZE_LAYER_ID, 'line-width', zoom, { source }),
          at(BLAZE_LAYER_ID, 'line-width', zoom, { source: concurrent_source }),
        )
        const half = { source, concurrent_source }
        expect(at(SHARED_GROUND_BLAZE_LAYER_ID, 'line-width', zoom, half)).toBeCloseTo(
          stretch / 2,
        )
        expect(
          at(SHARED_GROUND_BLAZE_LAYER_ID, 'line-offset', zoom, {
            ...half,
            concurrent_side: 1,
          }),
        ).toBeCloseTo(stretch / 4)
        expect(
          at(SHARED_GROUND_BLAZE_LAYER_ID, 'line-offset', zoom, {
            ...half,
            concurrent_side: -1,
          }),
        ).toBeCloseTo(-stretch / 4)
        expect(at(SHARED_GROUND_CASING_LAYER_ID, 'line-width', zoom, half)).toBeCloseTo(
          stretch + CASING_OVERHANG * 2,
        )
      }
    }
    // Painted and ghosted exactly as the plain lines are.
    expect((blaze.paint as Record<string, unknown>)['line-color']).toEqual(
      (layer(NEARBY_BLAZE_LAYER_ID).paint as Record<string, unknown>)['line-color'],
    )
    expect((blaze.paint as Record<string, unknown>)['line-opacity']).toEqual(
      (layer(NEARBY_BLAZE_LAYER_ID).paint as Record<string, unknown>)['line-opacity'],
    )
    // Butt caps, so an offset half does not swing past the chord's end.
    expect((blaze.layout as Record<string, unknown>)['line-cap']).toBe('butt')

    // Over BOTH trail-line stacks - the casing hides the plain lines still
    // drawn on the stretch - and under the names that say things about them.
    const order = ids()
    expect(order.indexOf(SHARED_GROUND_CASING_LAYER_ID)).toBeGreaterThan(
      order.indexOf(BLAZE_LAYER_ID),
    )
    expect(order.indexOf(SHARED_GROUND_CASING_LAYER_ID)).toBeGreaterThan(
      order.indexOf(NEARBY_BLAZE_LAYER_ID),
    )
    expect(order.indexOf(SHARED_GROUND_BLAZE_LAYER_ID)).toBe(
      order.indexOf(SHARED_GROUND_CASING_LAYER_ID) + 1,
    )
    expect(order.indexOf(SHARED_GROUND_BLAZE_LAYER_ID)).toBeLessThan(
      order.indexOf(TRAIL_LABEL_LAYER_ID),
    )
  })

  it('keeps the two halves out of every plain line layer, and draws a release without them unchanged', () => {
    // A half carries a `source` like any line; the exclusion sits inside
    // both split filters (map/nearbyTrails.ts) so every reader of the split
    // carries it - the four network layers, the A.T.'s four, the overview.
    const passes = (filter: unknown, properties: Record<string, unknown>): boolean =>
      featureFilter(filter as never, 'layers[0].filter').filter(
        { zoom: 12 } as never,
        { properties, type: 2 } as never,
      )
    for (const [id] of CHOSEN_TRAIL_SPLIT_LAYERS) {
      const filter = (layer(id) as { filter?: unknown }).filter
      expect(JSON.stringify(filter), id).toContain(JSON.stringify(SHARED_GROUND_EXCLUDED))
      for (const source of ['centerline', 'oprhp_trails']) {
        expect(
          passes(filter, {
            source,
            concurrent_with: 'Ramapo-Dunderberg',
            concurrent_side: 1,
          }),
          id,
        ).toBe(false)
      }
    }
    // Every plain feature still lands in exactly one of a source's two
    // layers, which is what "a release without the pairs draws exactly
    // what it drew" means in the filter's own terms.
    for (const source of ['centerline', 'side_trails', 'oprhp_trails', '']) {
      const sides = [BLAZE_LAYER_ID, BLAZE_UNTAKEN_LAYER_ID].filter((id) =>
        passes((layer(id) as { filter?: unknown }).filter, { source }),
      )
      expect(sides, source).toHaveLength(1)
    }
    // And a sheet change repaints the halves with every other line.
    expect(TRAIL_CASING_LAYER_IDS).toContain(SHARED_GROUND_CASING_LAYER_ID)
    expect(BLAZE_LINE_LAYER_IDS).toContain(SHARED_GROUND_BLAZE_LAYER_ID)
    expect(TAPPABLE_BLAZE_LAYER_IDS).toContain(SHARED_GROUND_BLAZE_LAYER_ID)
  })

  it('draws the network only above the seam, so the corridor view keeps its subject', () => {
    // features/NEARBY_TRAILS.md §8: "Forty short trails are not a below-seam
    // subject - at z7 Harriman is one green shape." 3,663 lines drawn across
    // the corridor view would be a smear over the thirty club sections that
    // view exists to show.
    //
    // The chosen trail carries no minzoom and must not gain one from this:
    // the A.T. IS the corridor view's line.
    expect(layer(NEARBY_BLAZE_LAYER_ID).minzoom).toBe(CORRIDOR_MAX_ZOOM)
    expect(layer(NEARBY_TRAIL_CASING_LAYER_ID).minzoom).toBe(CORRIDOR_MAX_ZOOM)
    expect(layer(BLAZE_LAYER_ID).minzoom).toBeUndefined()
    expect(layer(TRAIL_CASING_LAYER_ID).minzoom).toBeUndefined()
  })

  it('gives a long-term closed nearby trail the same barrier tape', () => {
    // features/NEARBY_TRAILS.md §3: one mark for "do not walk this",
    // whoever's trail it is. OPRHP publishes the status
    // (export_nearby_trails.py's `trail_status`) and lib/closureStyle.ts's
    // filter is what reads it.
    // ... and from the seam up (#1727): below it the sketch's own band is
    // the tape, and a band with no minzoom kept the tiles loading at the
    // corridor camera for nothing.
    expect(layer(NEARBY_LONG_TERM_CLOSURE_LAYER_ID)).toEqual({
      ...layer(LONG_TERM_CLOSURE_LAYER_ID),
      id: NEARBY_LONG_TERM_CLOSURE_LAYER_ID,
      source: NEARBY_TRAILS_SOURCE_ID,
      'source-layer': NETWORK_TILES_LAYER,
      minzoom: CORRIDOR_MAX_ZOOM,
    })
  })

  it('labels the network, and lets the chosen trail win a contested name', () => {
    // Placement runs top-down, so the LATER symbol layer has priority
    // (liveTopo.test.ts's finding). Where both names cannot be placed, the
    // one the map is about survives.
    const order = ids()
    expect(order.indexOf(NEARBY_TRAIL_LABEL_LAYER_ID)).toBeGreaterThan(-1)
    expect(order.indexOf(NEARBY_TRAIL_LABEL_LAYER_ID)).toBeLessThan(
      order.indexOf(TRAIL_LABEL_LAYER_ID),
    )
  })

  it('dims a nearby label with its own line, by the shared opacity rule', () => {
    // features/NEARBY_TRAILS.md §1: "labels dim with their lines". Not a copy
    // of the rule - the same expression object.
    expect(layer(NEARBY_TRAIL_LABEL_LAYER_ID).paint).toEqual(
      layer(TRAIL_LABEL_LAYER_ID).paint,
    )
  })
})

describe('the network overview sketch (#1135)', () => {
  it('partitions the zoom range in three, with no camera drawing two of them', () => {
    // The representations never overlap: the sketch file draws z0 to the
    // archive's cut, the sketch's own paint over the TILES draws the cut to
    // the seam (#1775), and the full network's layers draw from the seam up.
    // Every camera lands in exactly one band. The tape cap stays on the
    // sketch file's band, or closed ground would be taped twice.
    expect(layer(NETWORK_OVERVIEW_LAYER_ID).maxzoom).toBe(NETWORK_SKETCH_MAX_ZOOM)
    expect(layer(NETWORK_OVERVIEW_TILED_LAYER_ID).minzoom).toBe(NETWORK_SKETCH_MAX_ZOOM)
    expect(layer(NETWORK_OVERVIEW_TILED_LAYER_ID).maxzoom).toBe(CORRIDOR_MAX_ZOOM)
    expect(layer(NETWORK_OVERVIEW_CLOSURE_LAYER_ID).maxzoom).toBe(CORRIDOR_MAX_ZOOM)
    expect(layer(NEARBY_BLAZE_LAYER_ID).minzoom).toBe(CORRIDOR_MAX_ZOOM)

    // #1727's rule still holds for every layer on the tiles EXCEPT that
    // middle band, and the exception is what #1775 is: one visible layer
    // below the seam marks the source `used`, which is why the names and the
    // closure still start at CORRIDOR_MAX_ZOOM.
    //
    // WHAT CHANGED IS THE OPENING CAMERA, NOT THE ARGUMENT. #1727 measured
    // the cost against CORRIDOR_BOUNDS, where a laptop opened at z5.57 and a
    // tablet at z5.45 - both above the z5 cut, so those launches fetched z5
    // tiles (1.2-1.3 MB each along the A.T.) beside a sketch drawing the same
    // lines, and paid twice. #1544 moved the opening camera to
    // UNITED_STATES_BOUNDS, and MapLibre's own fitBounds arithmetic over that
    // box puts every common viewport BELOW the cut: z2.24 on a 390x844 phone,
    // z3.63 on a tablet, z4.39 on a 1728x1080 laptop, and lower again with
    // FIT_PADDING. So no launch reaches this band, nothing is paid twice, and
    // a hiker who zooms past the cut is asking for the detail they then get.
    //
    // THIS CASE IS THE GUARD ON THAT. If the opening camera is ever framed
    // tighter than z5 again, the band below starts costing launches tiles -
    // so the numbers above are re-derived in
    // 'the opening camera stays below the archive cut' rather than left in
    // this comment to rot.
    const sketchBand: readonly string[] = [
      NETWORK_OVERVIEW_TILED_LAYER_ID,
      NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID,
      NETWORK_OVERVIEW_TILED_CASING_LAYER_ID,
    ]
    for (const spec of style().layers) {
      if (!('source' in spec) || spec.source !== NEARBY_TRAILS_SOURCE_ID) continue
      const floor = sketchBand.includes(spec.id)
        ? NETWORK_SKETCH_MAX_ZOOM
        : CORRIDOR_MAX_ZOOM
      expect(spec.minzoom, `${spec.id} starts below its band`).toBeGreaterThanOrEqual(
        floor,
      )
    }
  })

  it('keeps the opening camera below the archive cut, so no launch fetches a network tile', () => {
    // The arithmetic the case above depends on, run rather than quoted -
    // MapLibre's fitBounds takes the SMALLER of the two scales so the whole
    // box fits, over 512 px tiles. If a future framing pushes any of these
    // to or past NETWORK_SKETCH_MAX_ZOOM, the tiled band starts costing every
    // launch the z5 tiles #1727 measured at 1.2-1.3 MB each.
    const R = 6378137
    const world = 2 * Math.PI * R
    const mercatorY = (lat: number) =>
      R * Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360))
    const fitZoom = (width: number, height: number): number => {
      const [[west, south], [east, north]] = UNITED_STATES_BOUNDS
      const spanX = (R * (east - west) * Math.PI) / 180
      const spanY = mercatorY(north) - mercatorY(south)
      return Math.min(
        Math.log2((width * world) / (512 * spanX)),
        Math.log2((height * world) / (512 * spanY)),
      )
    }
    // Phone, tablet, laptop - unpadded, which is the most generous case;
    // FIT_PADDING only pulls each further out.
    for (const [width, height] of [
      [390, 844],
      [1024, 1366],
      [1728, 1080],
    ]) {
      expect(fitZoom(width, height), `${width}x${height}`).toBeLessThan(
        NETWORK_SKETCH_MAX_ZOOM,
      )
    }
  })

  it('sits under everything the A.T. draws, its own sketch included', () => {
    // The full network's ordering argument, one zoom band earlier: a nearby
    // trail must never cover the trail the map is about, and below the seam
    // "the trail the map is about" is drawn by the A.T. sketch too.
    //
    // ITS CLOSURE BAND IS NO LONGER PART OF THAT CLAIM (#1599). The band
    // used to sit between this sketch and the A.T.'s, ordered against the
    // lines around it; every closure on the map is drawn in one group at
    // the top now, so what this case holds is the LINES' order. The band's
    // own case is "puts an outline under every closure band in the style"
    // above, and the group's height is asserted in the safety-marks case.
    const ids = style().layers.map((l) => l.id)

    expect(ids.indexOf(NETWORK_OVERVIEW_LAYER_ID)).toBeGreaterThan(-1)
    expect(ids.indexOf(NETWORK_OVERVIEW_LAYER_ID)).toBeLessThan(
      ids.indexOf(TRAIL_OVERVIEW_LAYER_ID),
    )
    expect(ids.indexOf(TRAIL_OVERVIEW_LAYER_ID)).toBeLessThan(
      ids.indexOf(TRAIL_CASING_LAYER_ID),
    )
    // And the band is above both, with the rest of the safety marks.
    expect(ids.indexOf(NETWORK_OVERVIEW_CLOSURE_LAYER_ID)).toBeGreaterThan(
      ids.indexOf(TRAIL_CASING_LAYER_ID),
    )
  })

  it('paints with the shared colour and ghost, and a width that lands on the seam', () => {
    // Colour and opacity are the A.T. sketch's own expressions - one
    // appearance, and the ghost is the whole reason these lines read as
    // context rather than as a second chosen trail. Width is the ONE
    // deliberate deviation (#1135): at the side-trail width the opening
    // camera's dense park clusters render as a cloud of coloured dots, so it
    // tapers - and what this pins is the handoff: the taper's seam-end stop
    // is the exact width the full network's layers draw these sources at, so
    // crossing z9 cannot restyle a line.
    const network = layer(NETWORK_OVERVIEW_LAYER_ID).paint as Record<string, unknown>
    const sketch = layer(TRAIL_OVERVIEW_LAYER_ID).paint as Record<string, unknown>

    // The haze's colour is the A.T. sketch's own; a through-route's feature
    // takes the cased rule over its casing instead (#1586, sketchLineColor).
    expect((network['line-color'] as unknown[])[3]).toEqual(sketch['line-color'])
    expect(network['line-opacity']).toEqual(sketch['line-opacity'])

    const taper = network['line-width'] as unknown[]
    const fullLines = layer(NEARBY_BLAZE_LAYER_ID).paint as Record<string, unknown>
    // The seam stop names CORRIDOR_MAX_ZOOM rather than the pins' floor
    // since #1585 split the two: a line's seam is where the sketch hands
    // over to the tiled network, which did not move when the pins did.
    expect(taper[taper.length - 2]).toBe(CORRIDOR_MAX_ZOOM)
    // The seam stop is the tier expression itself since #1586, so a park
    // trail lands on the side-trail width and the Long Path on the
    // through-route width - each exactly where its full lines start.
    expect(taper[taper.length - 1]).toEqual(TRAIL_WIDTH_EXPRESSION)
    expect(widthFor(taper[taper.length - 1], 'oprhp_trails')).toBe(
      DEFAULT_TRAIL_LINE_WIDTH,
    )
    expect(widthFor(taper[taper.length - 1], LONG_PATH_SOURCE)).toBe(PRIMARY_TRAIL_WIDTH)
    expect(widthFor(seamTier(fullLines['line-width']), 'oprhp_trails')).toBe(
      DEFAULT_TRAIL_LINE_WIDTH,
    )
  })

  it('carries its stewards own attribution, because the credit follows the lines', () => {
    // OPRHP's terms require credit whenever their lines are drawn, and below
    // the seam this source is the only drawing of them - an overview credited
    // like the A.T. would lapse the condition at exactly the camera every
    // launch opens on.
    const sources = style().sources as Record<string, { attribution?: string }>

    expect(sources[NETWORK_OVERVIEW_SOURCE_ID].attribution).toEqual(
      sources[NEARBY_TRAILS_SOURCE_ID].attribution,
    )
  })

  it('opens empty, so a launch with no artifact draws the A.T.-only map', () => {
    const source = style().sources[NETWORK_OVERVIEW_SOURCE_ID] as {
      data: { features: unknown[] }
    }

    expect(source.data.features).toEqual([])
  })
})

describe('a near-white blaze on paper is inked in the casing colour where it has no casing (#1283)', () => {
  // lib/blaze.ts measures White at 1.02:1 against the field sheet's paper.
  // What carries it is the casing, and every real line has one - so a white
  // blaze is white, with its dark edge, on every cased layer since
  // 2026-09-10 (the maintainer's "make it white"). The two corridor-view
  // sketches have no casing pair, and there a white line on a day sheet
  // takes the casing ink rather than vanishing into the paper. Dark sheets
  // ink nothing: on ink a white line has the surround it needs, and the
  // casing colour there is near-black.
  const colorSpec = latest.paint_line['line-color']
  const widthSpec = latest.paint_line['line-width']
  const white = { source: 'centerline', blaze_color: 'White' }
  const blue = { source: 'side_trails', blaze_color: 'Blue' }

  const DAY = [
    { name: 'field by day', options: { theme: 'light', mapStyle: 'field' } },
    { name: 'parchment by day', options: { theme: 'light', mapStyle: 'parchment' } },
  ] as const
  const NIGHT = [
    { name: 'the dark sheet', options: { theme: 'dark', mapStyle: 'field' } },
    { name: 'night hike', options: { theme: 'dark', mapStyle: 'night_hike' } },
  ] as const

  it('names White, and only White, as near-white today', () => {
    expect(NEAR_WHITE_BLAZES).toEqual(['White'])
  })

  it.each(DAY)(
    'inks a White line in the sheet’s casing colour — $name',
    ({ options }) => {
      const built = buildMapStyle({ ...STYLE_OPTIONS, ...options })
      expect(inksNearWhiteAsCasing(options)).toBe(true)
      // Both sketches: dark ink, because an uncased white line has no edge.
      expect(DARK_INKED_BLAZE_LAYER_IDS).toEqual([
        NETWORK_OVERVIEW_UNTAKEN_LAYER_ID,
        NETWORK_OVERVIEW_LAYER_ID,
        // Both bands of the network's sketch paint (#1775): the rule is about
        // a line with no casing under it, which is as true over the tiles as
        // over the sketch file.
        NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID,
        NETWORK_OVERVIEW_TILED_LAYER_ID,
        TRAIL_OVERVIEW_LAYER_ID,
      ])
      for (const id of DARK_INKED_BLAZE_LAYER_IDS) {
        // The network sketch never carries the centerline (the A.T. has a
        // sketch of its own), and since #1586 it inks dark on the haze
        // alone - a through-route's feature there is cased, and white
        // (sketchLineColor). So the haze is what this asks it about.
        const feature = NETWORK_OVERVIEW_LINE_LAYER_IDS.includes(id)
          ? { source: 'oprhp_trails', blaze_color: 'White' }
          : white
        expect(paintFor(built, id, 'line-color', colorSpec, feature), id).toBe(
          trailCasingColor(options),
        )
      }
      // Every cased line keeps the white blaze, taken or not, with the
      // casing that gives it an edge - the maintainer's call on the frame,
      // 2026-09-09 for the taken A.T. and 2026-09-10 for the rest.
      for (const id of BLAZE_LINE_LAYER_IDS) {
        if (DARK_INKED_BLAZE_LAYER_IDS.includes(id)) continue
        expect(paintFor(built, id, 'line-color', colorSpec, white), id).toBe('#fffdf7')
      }
      // And leaves a Blue one exactly as the shared match paints it.
      expect(paintFor(built, BLAZE_LAYER_ID, 'line-color', colorSpec, blue)).toBe(
        '#1f5fa8',
      )
    },
  )

  it.each(DAY)(
    'keeps the casing under a White line on every layer that has one — $name',
    ({ options }) => {
      // paintFor evaluates at zoom 12, above the seam, where the taper
      // (#1306) is already at the layer's own tier. The untaken casings went
      // to zero under White until 2026-09-10, when the dots they were the
      // rails of went; a casing is what lets the line stay white.
      const built = buildMapStyle({ ...STYLE_OPTIONS, ...options })
      for (const id of TRAIL_CASING_LAYER_IDS) {
        expect(paintFor(built, id, 'line-width', widthSpec, white), id).toBe(
          PRIMARY_TRAIL_WIDTH + CASING_OVERHANG * 2,
        )
        expect(paintFor(built, id, 'line-width', widthSpec, blue), id).toBe(
          SIDE_TRAIL_WIDTH + CASING_OVERHANG * 2,
        )
      }
    },
  )

  it.each(NIGHT)(
    'keeps a White line white, with its casing, on ink — $name',
    ({ options }) => {
      const built = buildMapStyle({ ...STYLE_OPTIONS, ...options })
      expect(inksNearWhiteAsCasing(options)).toBe(false)
      expect(paintFor(built, BLAZE_LAYER_ID, 'line-color', colorSpec, white)).toBe(
        '#fffdf7',
      )
      expect(paintFor(built, TRAIL_CASING_LAYER_ID, 'line-width', widthSpec, white)).toBe(
        PRIMARY_TRAIL_WIDTH + CASING_OVERHANG * 2,
      )
    },
  )

  it('takes red light as the dark half, where the blaze is red anyway', () => {
    const redLight = { theme: 'dark', mapStyle: 'night_hike', redLight: true } as const
    expect(inksNearWhiteAsCasing(redLight)).toBe(false)
    expect(blazeLineColor(redLight, false)).toBe(RED_LIGHT_BLAZE_COLOR)
    expect(blazeLineColor(redLight, true)).toBe(RED_LIGHT_BLAZE_COLOR)
  })
})

describe('attachMapAppearance repaints every trail line, not two of them (#1283)', () => {
  it('repaints both halves of both splits and both sketches', async () => {
    // The old repaint wrote two layers by name and left the nearby pair and
    // the sketches on the previous sheet's ink. A theme switch has to reach
    // every layer painting a blaze or a casing, or the untaken lines keep
    // the night sheet's colours on the way to day.
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, ...TRAIL_CASING_LAYER_IDS, ...BLAZE_LINE_LAYER_IDS]

    attachMapAppearance(m as never, { theme: 'dark' })

    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toEqual(
        blazeLineColor({ theme: 'dark' }, !DARK_INKED_BLAZE_LAYER_IDS.includes(id)),
      )
    }
    for (const id of TRAIL_CASING_LAYER_IDS) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toBe(
        trailCasingColor({ theme: 'dark' }),
      )
      // The width is not the appearance's to repaint since 2026-09-10: no
      // casing goes to zero under a near-white line any more, so a switch
      // that wrote it would only be a second copy of the style's own.
      expect(m.paintProperties.has(`${id}/line-width`), id).toBe(false)
    }
  })

  it('lists every blaze-coloured and every casing layer the style builds', () => {
    // The lists are what the repaint walks, so a layer in the style and not
    // in a list is a layer a theme switch leaves behind.
    const built = style()
    const blazePainted = built.layers
      .filter((l) => l.type === 'line' && JSON.stringify(l.paint).includes('blaze_color'))
      .map((l) => l.id)
      .filter((id) => !id.includes('closure') && !id.includes('corridor'))
    for (const id of blazePainted) {
      expect([...BLAZE_LINE_LAYER_IDS, ...TRAIL_CASING_LAYER_IDS]).toContain(id)
    }
    for (const id of [...BLAZE_LINE_LAYER_IDS, ...TRAIL_CASING_LAYER_IDS]) {
      expect(built.layers.map((l) => l.id)).toContain(id)
    }
  })

  it('swaps the badge’s plate and ink with the sheet', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, TRAIL_BADGE_LAYER_ID]

    attachMapAppearance(m as never, { theme: 'dark' })
    expect(m.layoutProperties.get(`${TRAIL_BADGE_LAYER_ID}/icon-image`)).toBe(
      TRAIL_BADGE_PLATE_NIGHT.id,
    )
    expect(m.paintProperties.get(`${TRAIL_BADGE_LAYER_ID}/text-color`)).toBe(
      TRAIL_BADGE_PLATE_NIGHT.text,
    )

    attachMapAppearance(m as never, { theme: 'light' })
    expect(m.layoutProperties.get(`${TRAIL_BADGE_LAYER_ID}/icon-image`)).toBe(
      TRAIL_BADGE_PLATE_DAY.id,
    )
    expect(m.paintProperties.get(`${TRAIL_BADGE_LAYER_ID}/text-color`)).toBe(
      TRAIL_BADGE_PLATE_DAY.text,
    )
  })
})

describe('the through-route badge (#1283)', () => {
  const ids = () => style().layers.map((l) => l.id)

  it('draws from its own point source, declared empty', () => {
    const source = style().sources[TRAIL_BADGE_SOURCE_ID] as {
      type: string
      data: { features: unknown[] }
    }
    expect(source.type).toBe('geojson')
    expect(source.data.features).toEqual([])
  })

  it('sits after both label layers and before every pin', () => {
    // Placement runs top-down, later winning: a badge beats an along-line
    // name for a contested spot and loses to anything a hiker acts on.
    const order = ids()
    expect(order.indexOf(TRAIL_BADGE_LAYER_ID)).toBeGreaterThan(
      order.indexOf(TRAIL_LABEL_LAYER_ID),
    )
    expect(order.indexOf(TRAIL_BADGE_LAYER_ID)).toBeGreaterThan(
      order.indexOf(NEARBY_TRAIL_LABEL_LAYER_ID),
    )
    // The badge sits AFTER the pins since 2026-09-20, because the waypoints
    // moved under the trail lines and the badge names one of those lines.
    // What the badge still loses to is the thing a hiker acts on - the
    // warning below - and what it still beats is an along-line name.
    expect(order.indexOf(TRAIL_BADGE_LAYER_ID)).toBeGreaterThan(
      order.indexOf(POI_LAYER_ID),
    )
    expect(order.indexOf(TRAIL_BADGE_LAYER_ID)).toBeLessThan(
      order.indexOf(WARNING_LAYER_ID),
    )
  })

  it('is one symbol: the plate fitted to a text that carries the mark and the name', () => {
    const badge = layer(TRAIL_BADGE_LAYER_ID)
    const layout = badge.layout as Record<string, unknown>
    expect(badge.type).toBe('symbol')
    expect(layout['symbol-placement']).toBe('point')
    expect(layout['icon-text-fit']).toBe('both')
    expect(layout['icon-image']).toBe(badgePlateImageId({ theme: 'light' }))
    // A `case` on the feature's fit - the full form or the mark alone
    // (trailBadges.ts's header) - and either branch is one `format`.
    const text = layout['text-field'] as unknown[]
    expect(text[0]).toBe('case')
    expect((text[2] as unknown[])[0]).toBe('format')
    expect((text[3] as unknown[])[0]).toBe('format')
    expect(JSON.stringify(text)).toContain('"image"')
    expect(JSON.stringify(text)).toContain('["get","name"]')
    // Both halves required: a plate with no name says nothing, and a name
    // with no plate is the along-line label this layer must differ from.
    expect(layout['icon-optional']).toBe(false)
    expect(layout['text-optional']).toBe(false)
  })

  it('sits where the placer put it, on the side the placer chose', () => {
    // The first preview frame's lesson was that one position is not
    // enough (pins are placed first, and a symbol whose only position
    // collides is dropped whole); the review of #1374's was that once the
    // layer is allowed to overlap, the engine's variable-anchor pass
    // accepts the first anchor on its list for every feature, so the
    // placer's choice has to reach the layer as data. The list stays the
    // placer's search order (trailBadges.ts's TRAIL_BADGE_ANCHORS).
    const layout = layer(TRAIL_BADGE_LAYER_ID).layout as Record<string, unknown>
    expect(layout['text-anchor']).toEqual(['get', BADGE_ANCHOR_PROPERTY])
    expect(layout['text-variable-anchor']).toBeUndefined()
    expect(TRAIL_BADGE_ANCHORS[0]).toBe('left')
    expect(TRAIL_BADGE_ANCHORS.length).toBeGreaterThanOrEqual(4)
    expect(layout['text-radial-offset']).toBe(TRAIL_BADGE_RADIAL_OFFSET)
  })

  it('ranks on the label ladder’s route-trail rung and dims with its line', () => {
    const badge = layer(TRAIL_BADGE_LAYER_ID)
    expect((badge.layout as Record<string, unknown>)['symbol-sort-key']).toBe(
      LABEL_TIER.routeTrail,
    )
    const paint = badge.paint as Record<string, unknown>
    expect(paint['icon-opacity']).toEqual(nearbyTrailOpacityExpression())
    expect(paint['text-opacity']).toEqual(nearbyTrailOpacityExpression())
    expect(paint['text-color']).toBe(badgeTextColor({ theme: 'light' }))
  })

  it('has no floor of its own, while the along-line names start at the overview band', () => {
    // The badge draws wherever the placer put one, and the placer only has
    // a vertex where a named line layer is drawing - so the line layers'
    // floors are the badge's (the review of #1374: the opening camera on a
    // laptop fits the corridor a shade under 4, and was nameless).
    expect(layer(TRAIL_BADGE_LAYER_ID).minzoom).toBeUndefined()
    expect(layer(TRAIL_LABEL_LAYER_ID).minzoom).toBe(TRAIL_LABEL_MIN_ZOOM)
  })

  it('validates with the badge in it, on both sheets', () => {
    for (const theme of ['light', 'dark'] as const) {
      expect(validateStyleMin(buildMapStyle({ ...STYLE_OPTIONS, theme }))).toEqual([])
    }
  })
})

describe('the network overview and the nearby network split like the trail source (#1283)', () => {
  it('draws the overview’s untaken half under its taken half, with the shared taper', () => {
    const ids = style().layers.map((l) => l.id)
    expect(ids.indexOf(NETWORK_OVERVIEW_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_LAYER_ID),
    )
    const untaken = layer(NETWORK_OVERVIEW_UNTAKEN_LAYER_ID)
    const taken = layer(NETWORK_OVERVIEW_LAYER_ID)
    // Solid on both halves since 2026-09-10 - SOLID_DASH per feature since
    // #1698 - and the halves differ in filter alone here, since the dash and
    // the sketch's taper are one expression each either side.
    expect((untaken.paint as Record<string, unknown>)['line-dasharray']).toEqual(
      solidDashExpression(),
    )
    expect((untaken.paint as Record<string, unknown>)['line-dasharray']).toEqual(
      (taken.paint as Record<string, unknown>)['line-dasharray'],
    )
    expect((untaken.paint as Record<string, unknown>)['line-width']).toEqual(
      (taken.paint as Record<string, unknown>)['line-width'],
    )
    expect((untaken as { filter?: unknown }).filter).toEqual(nearbyTrailFilter())
    expect((taken as { filter?: unknown }).filter).toEqual(chosenSystemFilter())
    expect(untaken.maxzoom).toBe(NETWORK_SKETCH_MAX_ZOOM)

    // The tiled band splits the same way, and its two halves are the sketch's
    // two halves in everything but source and band (#1775): a split that
    // agreed on one side of the cut and not the other would draw a system
    // admitted to the chosen list as untaken at z6 and taken at z4.
    const tiledUntaken = layer(NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID)
    const tiledTaken = layer(NETWORK_OVERVIEW_TILED_LAYER_ID)
    expect(ids.indexOf(NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_TILED_LAYER_ID),
    )
    expect(tiledUntaken.paint).toEqual(untaken.paint)
    expect(tiledTaken.paint).toEqual(taken.paint)
    expect((tiledUntaken as { filter?: unknown }).filter).toEqual(nearbyTrailFilter())
    expect((tiledTaken as { filter?: unknown }).filter).toEqual(chosenSystemFilter())
  })

  it('gives the nearby network the same untaken pair, above the seam, in the tiles’ layer', () => {
    expect(layer(NEARBY_BLAZE_UNTAKEN_LAYER_ID)).toEqual({
      ...layer(BLAZE_UNTAKEN_LAYER_ID),
      id: NEARBY_BLAZE_UNTAKEN_LAYER_ID,
      source: NEARBY_TRAILS_SOURCE_ID,
      'source-layer': NETWORK_TILES_LAYER,
      minzoom: CORRIDOR_MAX_ZOOM,
    })
    expect(layer(NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID)).toEqual({
      ...layer(TRAIL_CASING_UNTAKEN_LAYER_ID),
      id: NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID,
      source: NEARBY_TRAILS_SOURCE_ID,
      'source-layer': NETWORK_TILES_LAYER,
      minzoom: CORRIDOR_MAX_ZOOM,
    })
    const ids = style().layers.map((l) => l.id)
    expect(ids.indexOf(NEARBY_BLAZE_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(NEARBY_TRAIL_CASING_LAYER_ID),
    )
  })
})

describe('nothing taken (#1306)', () => {
  // First launch: `chosenTrailId` null, every line untaken, nothing ghosted.
  const untaken = buildMapStyle({ ...STYLE_OPTIONS, chosenTrailId: null })
  const taken = buildMapStyle(STYLE_OPTIONS)
  const layerIn = (style: { layers: Array<{ id: string }> }, id: string) =>
    style.layers.find((candidate) => candidate.id === id) as
      { filter?: unknown; paint?: Record<string, unknown> } | undefined

  it('puts every line on the untaken side and nothing on the taken one', () => {
    for (const [id, side] of CHOSEN_TRAIL_SPLIT_LAYERS) {
      expect(layerIn(untaken, id)?.filter, id).toEqual(
        side === 'chosen' ? chosenSystemFilter([]) : nearbyTrailFilter([]),
      )
    }
  })

  it('ghosts nothing - lines, sketches, labels and the badge alike', () => {
    for (const id of [
      BLAZE_UNTAKEN_LAYER_ID,
      NEARBY_BLAZE_UNTAKEN_LAYER_ID,
      NETWORK_OVERVIEW_UNTAKEN_LAYER_ID,
      TRAIL_OVERVIEW_LAYER_ID,
    ]) {
      expect(layerIn(untaken, id)?.paint?.['line-opacity'], id).toBe(CHOSEN_TRAIL_OPACITY)
    }
    expect(layerIn(untaken, TRAIL_LABEL_LAYER_ID)?.paint?.['text-opacity']).toBe(
      CHOSEN_TRAIL_OPACITY,
    )
    expect(layerIn(untaken, TRAIL_BADGE_LAYER_ID)?.paint?.['icon-opacity']).toBe(
      CHOSEN_TRAIL_OPACITY,
    )
  })

  it("draws the A.T.'s own sketch solid whether or not it is taken", () => {
    // It was dotted while untaken until 2026-09-10, to match the real line
    // it stands in for; that line is solid now, and so is this - spelled as
    // SOLID_DASH per feature rather than as no dash (#1698).
    for (const built of [untaken, taken]) {
      expect(layerIn(built, TRAIL_OVERVIEW_LAYER_ID)?.paint?.['line-dasharray']).toEqual(
        solidDashExpression(),
      )
    }
  })

  it('tapers every untaken line below the seam to the network’s weight, and no taken one', () => {
    // The A.T. folds inside a pixel at the corridor camera, so its tier
    // there is a rope; the handoff's frame 2a draws every untaken line at
    // one fine weight. The taken side keeps its own tier's taper.
    for (const id of [BLAZE_UNTAKEN_LAYER_ID, NEARBY_BLAZE_UNTAKEN_LAYER_ID]) {
      expect(layerIn(untaken, id)?.paint?.['line-width'], id).toEqual(
        untakenTrailWidthExpression(),
      )
    }
    // The solid side tapers too, by its own tier rather than flat: a TAKEN
    // A.T. at 4.5 px from Georgia to Maine is the same rope by another name
    // ("it looks like a black line", 2026-09-09).
    for (const id of [BLAZE_LAYER_ID, NEARBY_BLAZE_LAYER_ID]) {
      expect(layerIn(untaken, id)?.paint?.['line-width'], id).toEqual(
        solidTrailWidthExpression(),
      )
    }
    // And the scale is derived, not picked: a side trail's far end IS the
    // network overview's own far width, so the two agree where they meet.
    expect(
      widthFor(
        (solidTrailWidthExpression() as unknown[])[4],
        Object.keys(TRAIL_LINE_WIDTHS).find(
          (source) => !PRIMARY_TRAIL_SOURCES.includes(source),
        ) as string,
      ),
    ).toBeCloseTo(NETWORK_OVERVIEW_FAR_WIDTH)
    // Both stops land on the layer's own tier at the seam and on the
    // network overview's weight at the far end, so the three tapers agree
    // to the pixel where they meet.
    const width = untakenTrailWidthExpression() as unknown[]
    expect(width[3]).toBe(OVERVIEW_FAR_ZOOM)
    expect(width[4]).toBe(NETWORK_OVERVIEW_FAR_WIDTH)
    expect(width[5]).toBe(CORRIDOR_MAX_ZOOM)
    expect(width[6]).toEqual(TRAIL_WIDTH_EXPRESSION)
  })

  it('keeps the hairline under a tapered untaken line, on every sheet', () => {
    // The casing takes the same taper plus the same overhang at both stops,
    // so the hairline is a hairline at 1.5 px and at 4.5 px alike. It no
    // longer reads the appearance: the zero-under-near-white case went with
    // the dot rhythm on 2026-09-10, and a white line keeps its edge here.
    expect(untakenTrailCasingWidthExpression()).toEqual([
      'interpolate',
      ['linear'],
      ['zoom'],
      OVERVIEW_FAR_ZOOM,
      NETWORK_OVERVIEW_FAR_WIDTH + CASING_OVERHANG * 2,
      CORRIDOR_MAX_ZOOM,
      TRAIL_CASING_WIDTH_EXPRESSION,
    ])
    for (const id of [
      TRAIL_CASING_UNTAKEN_LAYER_ID,
      NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID,
    ]) {
      expect(layerIn(untaken, id)?.paint?.['line-width'], id).toEqual(
        untakenTrailCasingWidthExpression(),
      )
    }
  })

  it("draws the untaken sketch at the network's weight, its own tier only once taken", () => {
    // 4.5 px dots on a 51,068-vertex line at z4 fill their own gaps and read
    // as a black rope (the eleventh preview build); the handoff's frame 2a
    // draws every untaken line at 1.5 px at the `us` scope. Taken, the
    // sketch is the real line's width at every zoom, as before #1306.
    expect(layerIn(untaken, TRAIL_OVERVIEW_LAYER_ID)?.paint?.['line-width']).toEqual([
      'interpolate',
      ['linear'],
      ['zoom'],
      4,
      NETWORK_OVERVIEW_FAR_WIDTH,
      CORRIDOR_MAX_ZOOM,
      TRAIL_WIDTH_EXPRESSION,
    ])
    expect(layerIn(taken, TRAIL_OVERVIEW_LAYER_ID)?.paint?.['line-width']).toEqual(
      solidTrailWidthExpression(),
    )
    expect(sketchWidthExpression([])).toEqual(
      layerIn(untaken, TRAIL_OVERVIEW_LAYER_ID)?.paint?.['line-width'],
    )
  })

  it('names every line layer that reads the chosen system, so a new split cannot be left behind', () => {
    // attachChosenTrail re-points the layers in CHOSEN_TRAIL_SPLIT_LAYERS on a
    // live map; this holds that list equal to the style's own set of layers
    // filtering on the chosen system, in either direction.
    const takenSide = JSON.stringify(chosenSystemFilter())
    const untakenSide = JSON.stringify(nearbyTrailFilter())
    const readers = taken.layers
      .filter((candidate) => {
        const filter = JSON.stringify((candidate as { filter?: unknown }).filter ?? null)
        return filter === takenSide || filter === untakenSide
      })
      .map((candidate) => candidate.id)
      .sort()
    expect([...CHOSEN_TRAIL_SPLIT_LAYERS].map(([id]) => id).sort()).toEqual(readers)
  })

  it('ghosts the shared-ground halves with the system, which attachChosenTrail has to re-point (#1384)', () => {
    // The halves read the chosen system through their PAINT, never their
    // filter - theirs is SHARED_GROUND_FILTER - so the ledger test above
    // cannot see them, and that is exactly how they came to be left out of
    // attachChosenTrail: built with nothing taken and then taking the A.T.
    // left a shared stretch's untaken half at full strength beside a network
    // that had just ghosted, and the reverse left both halves at 0.45 while
    // everything else went full.
    //
    // Held against the network's own blaze rather than against a spelled-out
    // expression, because the claim is "the same ghosting as every other
    // line" - a hardcoded opacity would satisfy a literal and fail this.
    for (const built of [taken, untaken]) {
      expect(
        layerIn(built, SHARED_GROUND_BLAZE_LAYER_ID)?.paint?.['line-opacity'],
      ).toEqual(layerIn(built, NEARBY_BLAZE_LAYER_ID)?.paint?.['line-opacity'])
    }

    // NOT in CHOSEN_TRAIL_SPLIT_LAYERS, and this is the half that has to stay
    // true: that loop also writes setFilter, which would replace
    // SHARED_GROUND_FILTER with the chosen-system filter and hand every pair
    // feature back to the plain layers - the duplicate centred line the
    // exclusion exists to prevent. attachChosenTrail carries its own block.
    expect([...CHOSEN_TRAIL_SPLIT_LAYERS].map(([id]) => id)).not.toContain(
      SHARED_GROUND_BLAZE_LAYER_ID,
    )

    // The casing does not ghost with anything: it is the opaque mask over the
    // two lines still drawing beneath the stretch.
    for (const built of [taken, untaken]) {
      expect(layerIn(built, SHARED_GROUND_CASING_LAYER_ID)?.paint?.['line-opacity']).toBe(
        1,
      )
    }
  })

  it('re-points the shared-ground halves when the taken trail changes (#1384)', () => {
    // The test above holds what buildMapStyle SPELLS; this holds what
    // attachChosenTrail WRITES, and only the second one fails against the
    // defect - the halves were painted correctly at build time and then never
    // updated again, so a style built before the hiker took anything kept
    // first launch's ghosting for the life of the map.
    const map = new MockMap({ style: buildMapStyle(STYLE_OPTIONS) })
    attachChosenTrail(map as never, TRAILS.AT.id)

    const written = map.paintProperties.get(
      `${SHARED_GROUND_BLAZE_LAYER_ID}/line-opacity`,
    )
    expect(written).toEqual(
      map.paintProperties.get(`${NEARBY_BLAZE_LAYER_ID}/line-opacity`),
    )
    expect(written).not.toBeUndefined()

    // And the filter is left alone, which is the other half of why this layer
    // gets its own block instead of a row in CHOSEN_TRAIL_SPLIT_LAYERS: that
    // loop would have written the chosen-system filter over
    // SHARED_GROUND_FILTER and put the pairs back in the plain layers' hands.
    expect(map.filters.get(SHARED_GROUND_BLAZE_LAYER_ID)).toBeUndefined()
    expect(map.filters.get(SHARED_GROUND_CASING_LAYER_ID)).toBeUndefined()
  })

  it("opens the network's lines at the prototype's weight, not a sub-pixel haze", () => {
    // 0.8 px dots at 45% were the tenth preview build's faint speckle over
    // New York - the maintainer read the opening camera as the A.T. alone.
    // The dots are gone (2026-09-10); the weight they were given stays.
    // The prototype draws every untaken line at 1.5 px at the `us` scope
    // (Opening Map Options.html, frame 2a).
    expect(NETWORK_OVERVIEW_FAR_WIDTH).toBe(1.5)
    // The far stop is data-driven since #1307 - see the next test - so this
    // checks the generic branch's own value rather than the stop itself.
    expect(NETWORK_OVERVIEW_WIDTH_EXPRESSION[4]).toEqual(
      NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION,
    )
    expect(widthFor(NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION, 'oprhp_trails')).toBe(
      NETWORK_OVERVIEW_FAR_WIDTH,
    )
  })

  it('gives a named long-distance trail its own weight below the seam, and a badged one the A.T.’s (#1307, #1586)', () => {
    // export_nearby_trails.py's write_overview sets `through_route: true`
    // only on a feature that cleared NAMED_TRAIL_THRESHOLD_MILES - a
    // long-distance trail, not a park loop. Twice the generic haze's far
    // width, still nested inside overviewTaper's `far` stop rather than
    // wrapped around it: a zoom expression inside a `case` is a style error.
    // A through-route's feature (the Long Path's) is exempt since #1586: it
    // takes the plain far width under its casing - the next block - because
    // a doubled line inside the casing's hairline would have no edge.
    expect(NETWORK_OVERVIEW_THROUGH_ROUTE_FAR_WIDTH).toBe(NETWORK_OVERVIEW_FAR_WIDTH * 2)
    expect(NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION).toEqual([
      'case',
      THROUGH_ROUTE_SOURCE_CONDITION,
      NETWORK_OVERVIEW_FAR_WIDTH,
      ['==', ['get', 'through_route'], true],
      NETWORK_OVERVIEW_THROUGH_ROUTE_FAR_WIDTH,
      NETWORK_OVERVIEW_FAR_WIDTH,
    ])
    expect(
      widthFor(NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION, 'oprhp_trails', {
        through_route: true,
      }),
    ).toBe(NETWORK_OVERVIEW_THROUGH_ROUTE_FAR_WIDTH)
    expect(
      widthFor(NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION, LONG_PATH_SOURCE, {
        through_route: true,
      }),
    ).toBe(NETWORK_OVERVIEW_FAR_WIDTH)
    expect(NETWORK_OVERVIEW_WIDTH_EXPRESSION[0]).toBe('interpolate')
    expect(NETWORK_OVERVIEW_WIDTH_EXPRESSION[4]).toEqual(
      NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION,
    )
  })
})

describe("every badged trail at the A.T.'s prominence (#1586)", () => {
  // "Hey its weird that the AT is more prominent than the LongPath. Can you
  // make sure that all long distance trails get the same prominence as what
  // the AT has now?" - and, asked which: "Long trails are those named with
  // pills showing. Right now the AT and LP" (the maintainer, 2026-09-17 and
  // 2026-09-18). Below the seam the untaken A.T. is a 1.5 px line inside a
  // dark casing; the Long Path's sketch line was a 3 px bare thread. This
  // block is the casing under the sketch's through-routes, and the seam
  // handoff at their own tier.
  const widthSpec = latest.paint_line['line-width']
  const colorSpec = latest.paint_line['line-color']
  const longPath = { source: LONG_PATH_SOURCE, through_route: true }
  const park = { source: 'oprhp_trails' }
  const flaggedPark = { source: 'oprhp_trails', through_route: true }
  const built = buildMapStyle(STYLE_OPTIONS)
  const layerIn = (id: string) =>
    built.layers.find((candidate) => candidate.id === id) as
      | {
          filter?: unknown
          paint?: Record<string, unknown>
          minzoom?: number
          maxzoom?: number
        }
      | undefined

  it('names the through-routes once, as the sort key’s own membership test', () => {
    expect(THROUGH_ROUTE_SOURCE_CONDITION).toEqual([
      'in',
      ['get', 'source'],
      ['literal', [...PRIMARY_TRAIL_SOURCES]],
    ])
    expect(sortKeyFor(BLAZE_LAYER_ID, LONG_PATH_SOURCE)).toBeGreaterThan(
      sortKeyFor(BLAZE_LAYER_ID, 'oprhp_trails'),
    )
  })

  it('hands the sketch off at the line’s own tier, the Long Path at the A.T.’s far weight', () => {
    const at = (zoom: number, properties: Record<string, unknown>) => {
      const compiled = createExpression(
        NETWORK_OVERVIEW_WIDTH_EXPRESSION as never,
        widthSpec as never,
      )
      if (compiled.result === 'error') throw new Error('sketch width is not valid')
      return compiled.value.evaluate({ zoom }, { properties } as never) as number
    }
    expect(at(CORRIDOR_MAX_ZOOM, longPath)).toBe(PRIMARY_TRAIL_WIDTH)
    expect(at(CORRIDOR_MAX_ZOOM, park)).toBe(SIDE_TRAIL_WIDTH)
    expect(at(CORRIDOR_MAX_ZOOM, flaggedPark)).toBe(SIDE_TRAIL_WIDTH)
    // The far end: the A.T.'s own weight for the Long Path, the casing
    // carrying its prominence; #1307's doubled weight for a flagged name.
    expect(at(OVERVIEW_FAR_ZOOM, longPath)).toBe(NETWORK_OVERVIEW_FAR_WIDTH)
    expect(at(OVERVIEW_FAR_ZOOM, park)).toBe(NETWORK_OVERVIEW_FAR_WIDTH)
    expect(at(OVERVIEW_FAR_ZOOM, flaggedPark)).toBe(
      NETWORK_OVERVIEW_THROUGH_ROUTE_FAR_WIDTH,
    )
    for (const id of NETWORK_OVERVIEW_LINE_LAYER_IDS) {
      expect(layerIn(id)?.paint?.['line-width'], id).toEqual(
        NETWORK_OVERVIEW_WIDTH_EXPRESSION,
      )
    }
  })

  it('cases the sketch under its through-routes only, under both sides of the split, on both sides of the cut', () => {
    const casing = layerIn(NETWORK_OVERVIEW_CASING_LAYER_ID)
    expect(casing).toBeDefined()
    expect(casing?.filter).toEqual(THROUGH_ROUTE_SOURCE_CONDITION)
    expect(casing?.maxzoom).toBe(NETWORK_SKETCH_MAX_ZOOM)
    // THE SAME CASING AGAIN OVER THE TILES (#1775), or the Long Path would
    // lose its dark edge at the cut and read as the bare thread the rest of
    // the network is - the exact thing #1586 gave it this casing to stop.
    // Same filter, same paint; only the source and the band differ.
    const tiled = layerIn(NETWORK_OVERVIEW_TILED_CASING_LAYER_ID)
    expect(tiled).toBeDefined()
    expect(tiled?.filter).toEqual(casing?.filter)
    expect(tiled?.paint).toEqual(casing?.paint)
    expect(tiled?.minzoom).toBe(NETWORK_SKETCH_MAX_ZOOM)
    expect(tiled?.maxzoom).toBe(CORRIDOR_MAX_ZOOM)
    // The untaken casing taper - the same hairline around 1.5 px at the far
    // end and around the tier at the seam as the real untaken A.T.'s - in
    // the same ink and at the same softness as every other untaken casing.
    expect(casing?.paint?.['line-width']).toEqual(untakenTrailCasingWidthExpression())
    expect(casing?.paint?.['line-color']).toBe(
      layerIn(NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID)?.paint?.['line-color'],
    )
    expect(casing?.paint?.['line-opacity']).toEqual(
      layerIn(NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID)?.paint?.['line-opacity'],
    )
    const ids = built.layers.map((candidate) => candidate.id)
    expect(ids.indexOf(NETWORK_OVERVIEW_CASING_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_UNTAKEN_LAYER_ID),
    )
    expect(ids.indexOf(NETWORK_OVERVIEW_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_LAYER_ID),
    )
    // The tiled band keeps the same three-deep order among itself, and sits
    // above the sketch's: a band that draws at a higher zoom draws later.
    expect(ids.indexOf(NETWORK_OVERVIEW_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_TILED_CASING_LAYER_ID),
    )
    expect(ids.indexOf(NETWORK_OVERVIEW_TILED_CASING_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID),
    )
    expect(ids.indexOf(NETWORK_OVERVIEW_TILED_UNTAKEN_LAYER_ID)).toBeLessThan(
      ids.indexOf(NETWORK_OVERVIEW_TILED_LAYER_ID),
    )
    // Filtered on the source list and not on the chosen system, nor on the
    // data's flag: the Long Path passes, a flagged park name does not.
    const passes = (properties: Record<string, unknown>) =>
      featureFilter(casing?.filter as never, 'layers[0].filter').filter(
        { zoom: 5 } as never,
        { properties, type: 2 } as never,
      )
    expect(passes(longPath)).toBe(true)
    expect(passes({ source: LONG_PATH_SOURCE })).toBe(true)
    expect(passes(park)).toBe(false)
    expect(passes(flaggedPark)).toBe(false)
  })

  it('repaints the sketch casing with every other casing on a sheet change, and ghosts it on a take without touching its filter', () => {
    expect(TRAIL_CASING_LAYER_IDS).toContain(NETWORK_OVERVIEW_CASING_LAYER_ID)
    expect([...CHOSEN_TRAIL_SPLIT_LAYERS].map(([id]) => id)).not.toContain(
      NETWORK_OVERVIEW_CASING_LAYER_ID,
    )
    const map = new MockMap({ style: built })
    attachChosenTrail(map as never, null)
    const written = map.paintProperties.get(
      `${NETWORK_OVERVIEW_CASING_LAYER_ID}/line-opacity`,
    )
    expect(written).not.toBeUndefined()
    expect(written).toEqual(
      map.paintProperties.get(`${NEARBY_TRAIL_CASING_UNTAKEN_LAYER_ID}/line-opacity`),
    )
    expect(map.filters.get(NETWORK_OVERVIEW_CASING_LAYER_ID)).toBeUndefined()

    const night = { theme: 'dark', mapStyle: 'night_hike' } as const
    attachMapAppearance(map as never, night)
    expect(
      map.paintProperties.get(`${NETWORK_OVERVIEW_CASING_LAYER_ID}/line-color`),
    ).toBe(trailCasingColor(night))
  })

  it('inks a White through-route’s sketch line white inside its casing on a day sheet, and the haze dark', () => {
    // The sketch's colour was the layer's - dark ink for a near-white blaze,
    // since it had no casing - and the source list is the feature's: under
    // one rule a White through-route would draw dark inside a dark edge.
    const day = { theme: 'light', mapStyle: 'field', blazeColorsShown: true } as const
    const onPaper = buildMapStyle({ ...STYLE_OPTIONS, ...day })
    const white = { blaze_color: 'White' }
    for (const id of NETWORK_OVERVIEW_LINE_LAYER_IDS) {
      expect(
        paintFor(onPaper, id, 'line-color', colorSpec, { ...longPath, ...white }),
        id,
      ).toBe(
        paintFor(onPaper, NEARBY_BLAZE_UNTAKEN_LAYER_ID, 'line-color', colorSpec, {
          ...park,
          ...white,
        }),
      )
      expect(
        paintFor(onPaper, id, 'line-color', colorSpec, { ...park, ...white }),
        id,
      ).toBe(trailCasingColor(day))
    }
    // Where the cased and uncased rules agree the case collapses: with the
    // hues off - the shipped default - one red for the haze and the Long
    // Path alike, and on a dark sheet the blaze's own hex for both.
    expect(sketchLineColor({ theme: 'light', blazeColorsShown: false })).toEqual(
      plainLineColor({ theme: 'light', blazeColorsShown: false }),
    )
    expect(sketchLineColor({ theme: 'dark', blazeColorsShown: true })).toEqual(
      blazeLineColor({ theme: 'dark', blazeColorsShown: true }, false),
    )
    expect(sketchLineColor(day)).toEqual([
      'case',
      THROUGH_ROUTE_SOURCE_CONDITION,
      blazeLineColor(day, true),
      blazeLineColor(day, false),
    ])
    // And a sheet change writes the same per-feature rule back.
    const map = new MockMap({ style: built })
    attachMapAppearance(map as never, day)
    for (const id of NETWORK_OVERVIEW_LINE_LAYER_IDS) {
      expect(map.paintProperties.get(`${id}/line-color`), id).toEqual(
        sketchLineColor(day),
      )
    }
  })
})

describe('one red line for every trail while blaze colours are off (#1575)', () => {
  const OFF = { theme: 'light', blazeColorsShown: false } as const
  const LIVE = { ...STYLE_OPTIONS, background: 'hiking_topo_live' as const }

  it('paintsBlazeHues reads an absent field as the hues and false as the one red', () => {
    // Absent means what every caller drew before the switch existed;
    // MapView always passes the preference, so the shipped default is
    // lib/userPreferences.ts's and not this function's.
    expect(paintsBlazeHues({ theme: 'light' })).toBe(true)
    expect(paintsBlazeHues({ theme: 'light', blazeColorsShown: true })).toBe(true)
    expect(paintsBlazeHues(OFF)).toBe(false)
  })

  it('blazeLineColor answers PLAIN_TRAIL_COLOR on every sheet, cased or not, while the hues are off', () => {
    // Cased or not: the near-white swap exists because a white line has no
    // edge on white paper, and the red has its own edge on both sheets
    // (lib/blaze.ts's contrast figures), so the sketches take the same
    // answer as the lines. One flat colour rather than the `case` #1588
    // needed for the context tint: #1597 took the tint off, so a park's
    // trail and the A.T. are the same red and differ by width and dash.
    for (const cased of [true, false]) {
      for (const appearance of [
        OFF,
        { theme: 'dark', blazeColorsShown: false } as const,
        { mapStyle: 'night_hike', blazeColorsShown: false } as const,
        { mapStyle: 'parchment', blazeColorsShown: false } as const,
      ]) {
        expect(blazeLineColor(appearance, cased)).toEqual(plainLineColor(appearance))
        expect(blazeLineColor(appearance, cased)).toBe(PLAIN_TRAIL_COLOR)
      }
    }
  })

  it('lets red light win over the switch, whichever way it is set', () => {
    // The legend disables the switch under red light and says why; the
    // order here is what makes that sentence true.
    for (const blazeColorsShown of [true, false]) {
      for (const cased of [true, false]) {
        expect(
          blazeLineColor(
            { mapStyle: 'night_hike', redLight: true, blazeColorsShown },
            cased,
          ),
        ).toBe(RED_LIGHT_BLAZE_COLOR)
      }
    }
  })

  it('seeds a cold start with the default’s red in its first frame, on every blaze layer', () => {
    const built = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    const paintOf = (id: string) =>
      (built.layers.find((l) => l.id === id)?.paint ?? {}) as Record<string, unknown>
    const colorSpec = latest.paint_line['line-color']

    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(paintOf(id)['line-color'], id).toEqual(plainLineColor({ theme: 'light' }))
      // Through the engine: the A.T.'s feature and a park's take the same
      // red, which is what #1597 asked for - "the same color red as the AT".
      for (const source of ['centerline', 'oprhp_trails']) {
        expect(
          paintFor(built, id, 'line-color', colorSpec, { source }),
          `${id} / ${source}`,
        ).toBe(PLAIN_TRAIL_COLOR)
      }
    }
    expect(validateStyleMin(built, latest)).toEqual([])
  })

  it('changes the lines’ ink, width and dash on the blaze layers, the casings’ visibility, and nothing else in the built style', () => {
    // "Changing the color option should only affect the map itself, not the
    // other options" (the maintainer, 2026-09-17) - and on the map itself,
    // only the trail lines. Since #1588 the switch selects a vocabulary
    // rather than an ink alone (this file's header, rule 2): a blaze
    // layer's colour, width and dash differ between the two builds and its
    // casing is hidden under the default; the closure tape, the day hike
    // route, the badge, every other layer and every source are identical.
    const hues = buildMapStyle({ ...LIVE, blazeColorsShown: true })
    const red = buildMapStyle({ ...LIVE, blazeColorsShown: false })

    expect(red.layers.map((l) => l.id)).toEqual(hues.layers.map((l) => l.id))
    expect(red.sources).toEqual(hues.sources)
    for (const [at, layer] of hues.layers.entries()) {
      const other = red.layers[at]
      if (BLAZE_LINE_LAYER_IDS.includes(layer.id)) {
        const {
          'line-color': hueInk,
          'line-width': hueWidth,
          'line-dasharray': hueDash,
          ...restHues
        } = (layer.paint ?? {}) as Record<string, unknown>
        const {
          'line-color': redInk,
          'line-width': redWidth,
          'line-dasharray': redDash,
          ...restRed
        } = (other.paint ?? {}) as Record<string, unknown>
        expect(redInk, layer.id).toEqual(plainLineColor({ theme: 'light' }))
        expect(hueInk, layer.id).not.toEqual(redInk)
        expect(hueDash, layer.id).toEqual(solidDashExpression())
        expect(redDash, layer.id).toEqual(contextDashExpression())
        // The width moves on the layers whose tier the mode changes; the
        // A.T.'s sketch and the shared halves keep theirs.
        if (blazeWidthExpressionFor(layer.id, OFF) === undefined) {
          expect(redWidth, layer.id).toEqual(hueWidth)
        } else {
          expect(redWidth, layer.id).toEqual(blazeWidthExpressionFor(layer.id, OFF))
          expect(redWidth, layer.id).not.toEqual(hueWidth)
        }
        expect(restRed, layer.id).toEqual(restHues)
        expect({ ...other, paint: undefined }, layer.id).toEqual({
          ...layer,
          paint: undefined,
        })
      } else if (TRAIL_CASING_LAYER_IDS.includes(layer.id)) {
        const { visibility: hueVisibility, ...restHues } = (layer.layout ?? {}) as Record<
          string,
          unknown
        >
        const { visibility: redVisibility, ...restRed } = (other.layout ?? {}) as Record<
          string,
          unknown
        >
        expect(hueVisibility, layer.id).toBe('visible')
        expect(redVisibility, layer.id).toBe('none')
        expect(restRed, layer.id).toEqual(restHues)
        expect({ ...other, layout: undefined }, layer.id).toEqual({
          ...layer,
          layout: undefined,
        })
      } else {
        expect(other, layer.id).toEqual(layer)
      }
    }
  })

  it('repaints every blaze layer to the one red in place, and back to its hue', async () => {
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, ...TRAIL_CASING_LAYER_IDS, ...BLAZE_LINE_LAYER_IDS]

    attachMapAppearance(m as never, OFF)
    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toEqual(plainLineColor(OFF))
      // And the default's whole vocabulary with it (#1588): the context
      // dash, and the mode's tiers where the mode has any.
      expect(m.paintProperties.get(`${id}/line-dasharray`), id).toEqual(
        contextDashExpression(),
      )
      const width = blazeWidthExpressionFor(id, OFF)
      if (width !== undefined) {
        expect(m.paintProperties.get(`${id}/line-width`), id).toEqual(width)
      }
    }
    // The casing keeps the sheet's ink either way - and under the default
    // it is hidden, the maintainer's "solid, no casing" (#1588).
    for (const id of TRAIL_CASING_LAYER_IDS) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toBe(
        trailCasingColor({ theme: 'light' }),
      )
      expect(m.layoutProperties.get(`${id}/visibility`), id).toBe('none')
    }

    // Back on is a true restore: every layer takes exactly what buildMapStyle
    // spells for it, the sketches' dark ink included, the dash solid on
    // every feature (never absent - #1698), and every casing shown again.
    attachMapAppearance(m as never, { theme: 'light', blazeColorsShown: true })
    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(m.paintProperties.get(`${id}/line-color`), id).toEqual(
        NETWORK_OVERVIEW_LINE_LAYER_IDS.includes(id)
          ? sketchLineColor({ theme: 'light' })
          : blazeLineColor({ theme: 'light' }, !DARK_INKED_BLAZE_LAYER_IDS.includes(id)),
      )
      expect(m.paintProperties.get(`${id}/line-dasharray`), id).toEqual(
        solidDashExpression(),
      )
      const width = blazeWidthExpressionFor(id, { theme: 'light' })
      if (width !== undefined) {
        expect(m.paintProperties.get(`${id}/line-width`), id).toEqual(width)
      }
    }
    for (const id of TRAIL_CASING_LAYER_IDS) {
      expect(m.layoutProperties.get(`${id}/visibility`), id).toBe('visible')
    }
    expect(m.styles).toEqual([])
  })
})

describe('the default sheet: light dashed context trails, plain solid through-routes (#1588)', () => {
  // "Ok Im not so convinced about these strong redlines. could you show what
  // these would look like as light dashed?" - the maintainer, 2026-09-18, on
  // the frames of #1577; shown six treatments and then six ways to draw the
  // badged trails over the pick: light dashed red for every trail without a
  // pill, "solid, no casing" for the A.T. and the Long Path, at every zoom.
  const OFF = { theme: 'light', blazeColorsShown: false } as const
  const LIVE = { ...STYLE_OPTIONS, background: 'hiking_topo_live' as const }
  const widthSpec = latest.paint_line['line-width']
  const dashSpec = latest.paint_line['line-dasharray']
  const dashFor = (
    built: ReturnType<typeof buildMapStyle>,
    id: string,
    properties: Record<string, unknown>,
  ): unknown => {
    const found = built.layers.find((l) => l.id === id)
    const compiled = createExpression(
      (found?.paint as Record<string, unknown>)['line-dasharray'] as never,
      'paint.line-dasharray',
      dashSpec as never,
    )
    if (compiled.result === 'error')
      throw new Error(`line-dasharray on ${id} is not valid`)
    const value = compiled.value.evaluate({ zoom: 12 }, { properties } as never)
    return Array.isArray(value) ? [...value] : value
  }

  it('is in force with the hues off and red light not, and only then', () => {
    expect(plainRedActive(OFF)).toBe(true)
    expect(plainRedActive({ theme: 'dark', blazeColorsShown: false })).toBe(true)
    expect(plainRedActive({ theme: 'light' })).toBe(false)
    expect(plainRedActive({ theme: 'light', blazeColorsShown: true })).toBe(false)
    // Red light keeps its own one-hue rule and its cased solid lines.
    expect(
      plainRedActive({ mapStyle: 'night_hike', redLight: true, blazeColorsShown: false }),
    ).toBe(false)
  })

  it('gives a context trail the A.T.’s own red on every sheet, and leaves the width and the dash to separate them', () => {
    // #1597. The tint that used to sit here made a context line `#dca39a`
    // on the field day sheet's white - the pink the maintainer read off a
    // Hudson Highlands frame, 2026-09-20. The colour channel now says
    // nothing at all about which trail a line is, on any sheet, which is
    // why the other two are asserted in the same test: they are the whole
    // distinction now, and a change that quietly dropped one of them would
    // leave the A.T. and a park's trails indistinguishable.
    //
    // #1590 answered the same complaint from another session by raising the
    // tint to 0.8 - '#c15b4c', red a shade back - rather than removing it.
    // What this asserts instead is that the hue channel carries NOTHING: the
    // instruction here was "the same color red as the AT", and
    // blazeGovernance.test.ts has the contrast figures that decided between
    // the two.
    for (const appearance of [
      { theme: 'light' } as const,
      { theme: 'dark' } as const,
      { mapStyle: 'parchment' } as const,
    ]) {
      expect(plainLineColor(appearance)).toBe(PLAIN_TRAIL_COLOR)
    }
    expect(CONTEXT_TRAIL_WIDTH_SCALE).toBe(0.8)
    expect(CONTEXT_TRAIL_DASH).toEqual([3, 2.5])
    // Long, not [1, 0]: a round-capped dash pinches the line's edges once a
    // pattern, and at one width a pattern that took a tenth of a thin
    // line's ink (#1700; SOLID_DASH has the measurement).
    expect(SOLID_DASH).toEqual([1000, 0])
  })

  it('draws the same dash at every zoom, on every blaze layer, both kinds of line', () => {
    // THE MAINTAINER, 2026-09-20: "Make sure the dashes are working at all
    // zoom levels. Add a test for this config too."
    //
    // The test above this one is the reason the ask was fair: it checks the
    // dash on every layer and every source, and it does it at ONE zoom,
    // because `dashFor` hard-codes 12. A dash that vanished at the seam or
    // went solid on a continental view would have passed it.
    //
    // WHAT MAKES "EVERY ZOOM" PROVABLE RATHER THAN SAMPLED: the dasharray is
    // a `case` on the feature's source (contextDashExpression) with no zoom
    // term anywhere in it, so it cannot vary with the camera. The ladder
    // below is the belt, and the no-zoom-term assertion at the end is the
    // braces - the same pair that works for poiFilter.
    const built = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    const LADDER = [0, 2, 4.9, 6, 6.9, 7, 7.1, 8, 9, 10, 12, 14, 16, 18, 20, 22]
    const at = (
      id: string,
      zoom: number,
      properties: Record<string, unknown>,
    ): unknown => {
      const found = built.layers.find((l) => l.id === id)
      const compiled = createExpression(
        (found?.paint as Record<string, unknown>)['line-dasharray'] as never,
        dashSpec as never,
      )
      if (compiled.result === 'error')
        throw new Error(`line-dasharray on ${id} is not valid`)
      const value = compiled.value.evaluate({ zoom }, { properties } as never)
      return Array.isArray(value) ? [...value] : value
    }

    for (const id of BLAZE_LINE_LAYER_IDS) {
      for (const zoom of LADDER) {
        // A through-route stays solid at every zoom - the maintainer's own
        // #1588 pick, and the reason the dash means anything at all.
        expect({ id, zoom, dash: at(id, zoom, { source: 'centerline' }) }).toEqual({
          id,
          zoom,
          dash: [...SOLID_DASH],
        })
        // And a context trail is dashed at every zoom, including the two
        // either side of the waypoint seam, where a reader might reasonably
        // expect the style to change its mind.
        expect({ id, zoom, dash: at(id, zoom, { source: 'oprhp_trails' }) }).toEqual({
          id,
          zoom,
          dash: [...CONTEXT_TRAIL_DASH],
        })
      }
      // The braces: no zoom term in the expression at all, so there is no
      // zoom between the rungs where this could differ.
      const found = built.layers.find((l) => l.id === id)
      expect(
        JSON.stringify((found?.paint as Record<string, unknown>)['line-dasharray']),
        id,
      ).not.toContain('zoom')
    }
  })

  it('dashes every context feature and none of a through-route’s, on every blaze layer, and the style validates', () => {
    const built = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    expect(validateStyleMin(built, latest)).toEqual([])
    expect(blazeDashArray(OFF)).toEqual(contextDashExpression())
    expect(blazeDashArray({ theme: 'light' })).toEqual(solidDashExpression())
    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(dashFor(built, id, { source: 'centerline' }), id).toEqual([...SOLID_DASH])
      expect(dashFor(built, id, { source: LONG_PATH_SOURCE }), id).toEqual([
        ...SOLID_DASH,
      ])
      expect(dashFor(built, id, { source: 'side_trails' }), id).toEqual([
        ...CONTEXT_TRAIL_DASH,
      ])
      expect(dashFor(built, id, { source: 'oprhp_trails' }), id).toEqual([
        ...CONTEXT_TRAIL_DASH,
      ])
    }
  })

  it('draws a context trail thinner and a through-route at its own width, above the seam and below it', () => {
    const built = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    const at = (id: string, zoom: number, properties: Record<string, unknown>) => {
      const found = built.layers.find((l) => l.id === id)
      const compiled = createExpression(
        (found?.paint as Record<string, unknown>)['line-width'] as never,
        widthSpec as never,
      )
      if (compiled.result === 'error') throw new Error(`line-width on ${id} is not valid`)
      return compiled.value.evaluate({ zoom }, { properties } as never) as number
    }
    const context = SIDE_TRAIL_WIDTH * CONTEXT_TRAIL_WIDTH_SCALE
    // Above the seam: the tiles' own tiers, the context one scaled.
    for (const id of [BLAZE_LAYER_ID, BLAZE_UNTAKEN_LAYER_ID]) {
      expect(at(id, 12, { source: 'centerline' }), id).toBe(PRIMARY_TRAIL_WIDTH)
      expect(at(id, 12, { source: 'side_trails' }), id).toBe(context)
    }
    for (const id of [NEARBY_BLAZE_LAYER_ID, NEARBY_BLAZE_UNTAKEN_LAYER_ID]) {
      expect(at(id, 12, { source: LONG_PATH_SOURCE }), id).toBe(PRIMARY_TRAIL_WIDTH)
      expect(at(id, 12, { source: 'oprhp_trails' }), id).toBe(context)
    }
    // Below it: the through-route at the A.T.'s far weight, the context
    // trails at the scaled one - #1307's heavier named-trail weight goes
    // with the casing it stood in for - and each at its tier at the seam.
    for (const id of NETWORK_OVERVIEW_LINE_LAYER_IDS) {
      expect(at(id, OVERVIEW_FAR_ZOOM, { source: LONG_PATH_SOURCE }), id).toBe(
        NETWORK_OVERVIEW_FAR_WIDTH,
      )
      expect(
        at(id, OVERVIEW_FAR_ZOOM, { source: 'oprhp_trails', through_route: true }),
        id,
      ).toBeCloseTo(NETWORK_OVERVIEW_FAR_WIDTH * CONTEXT_TRAIL_WIDTH_SCALE)
      expect(at(id, CORRIDOR_MAX_ZOOM, { source: LONG_PATH_SOURCE }), id).toBe(
        PRIMARY_TRAIL_WIDTH,
      )
      expect(at(id, CORRIDOR_MAX_ZOOM, { source: 'oprhp_trails' }), id).toBe(context)
    }
    // The hues' widths are untouched: every helper defaults to them.
    expect(untakenTrailWidthExpression()).toEqual(
      untakenTrailWidthExpression({ theme: 'light' }),
    )
    expect(solidTrailWidthExpression()).toEqual(
      solidTrailWidthExpression({ theme: 'light' }),
    )
    expect(blazeWidthExpressionFor(TRAIL_OVERVIEW_LAYER_ID, OFF)).toBeUndefined()
    expect(blazeWidthExpressionFor(SHARED_GROUND_BLAZE_LAYER_ID, OFF)).toBeUndefined()
  })

  it('hides every casing under the default and shows every one under the hues and under red light', () => {
    expect(casingVisibility(OFF)).toBe('none')
    expect(casingVisibility({ theme: 'light' })).toBe('visible')
    expect(
      casingVisibility({
        mapStyle: 'night_hike',
        redLight: true,
        blazeColorsShown: false,
      }),
    ).toBe('visible')
    const layoutOf = (built: ReturnType<typeof buildMapStyle>, id: string) =>
      (built.layers.find((l) => l.id === id)?.layout ?? {}) as Record<string, unknown>
    const red = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    const redLight = buildMapStyle({
      ...LIVE,
      mapStyle: 'night_hike',
      redLight: true,
      blazeColorsShown: false,
    })
    for (const id of TRAIL_CASING_LAYER_IDS) {
      expect(layoutOf(red, id).visibility, id).toBe('none')
      expect(layoutOf(redLight, id).visibility, id).toBe('visible')
    }
    // Red light dashes nothing either: one hue, solid, cased, as before -
    // with the solid spelled per feature, since red light coming on from the
    // default is the same change of kind that drew the grey (#1698).
    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(
        (redLight.layers.find((l) => l.id === id)?.paint as Record<string, unknown>)[
          'line-dasharray'
        ],
        id,
      ).toEqual(solidDashExpression())
    }
  })
})

describe('a closure lies on the sheet\u2019s paper, in the sheet\u2019s ink (#1575, #1677)', () => {
  const LIVE = { ...STYLE_OPTIONS, background: 'hiking_topo_live' as const }
  const paintOf = (
    built: { layers: Array<{ id: string; paint?: unknown }> },
    id: string,
  ) => (built.layers.find((l) => l.id === id)?.paint ?? {}) as Record<string, unknown>
  const FEEDS = [...CLOSURE_BAND_IDS, ATC_UPDATE_LAYER_ID]

  it('knocks every closure out to the paper closureTapeGround picks for the appearance', () => {
    // Four closure feeds and the ATC's, all on one paper. Since 2026-09-18
    // the night paper is the day sheet's white, not the sheet's ink
    // (closureTapeGround), and the crosses' halo is that same paper.
    const night = buildMapStyle({ ...LIVE, theme: 'dark' })
    const ground = closureTapeGround({ theme: 'dark' })

    for (const id of FEEDS) {
      expect(paintOf(night, id)['line-color'], id).toBe(ground)
      expect(paintOf(night, closureMarkId(id))['icon-halo-color'], id).toBe(ground)
    }
    expect(ground).toBe(MAP_BACKDROP.light)
    expect(ground).not.toBe(mapBackdrop({ theme: 'dark' }))
    // And parchment's closure is on parchment: the day sheets keep their own.
    const parchment = buildMapStyle({ ...LIVE, mapStyle: 'parchment' })
    expect(paintOf(parchment, CLOSURE_LAYER_ID)['line-color']).toBe(
      mapBackdrop({ mapStyle: 'parchment' }),
    )
  })

  it('inks the mark in the closure ink, and in red light\u2019s one hue under red light', () => {
    const redLight = { mapStyle: 'night_hike', redLight: true } as const
    expect(closureInk({ theme: 'light' })).toBe(CLOSURE_INK)
    expect(closureInk({ theme: 'dark' })).toBe(CLOSURE_INK)
    expect(closureInk(redLight)).toBe(RED_LIGHT_BLAZE_COLOR)

    const built = buildMapStyle({ ...LIVE, ...redLight })
    for (const id of FEEDS) {
      expect(paintOf(built, closureTraceId(id))['line-color'], id).toBe(
        RED_LIGHT_BLAZE_COLOR,
      )
      expect(paintOf(built, closureMarkId(id))['icon-color'], id).toBe(
        RED_LIGHT_BLAZE_COLOR,
      )
    }
  })

  it('repaints every closure\u2019s paper, trace and crosses on a sheet change', async () => {
    // The paper and the ink are per sheet, so a sheet switch that left a
    // closure on the previous one would keep a day mark on a night map. The
    // crosses are a distance-field image (map/closureCross.ts), so they are
    // repainted rather than swapped, like the lines.
    const { MockMap } = await import('../test/mocks/maplibre-gl')
    const m = new MockMap({})
    m.layerIds = [BACKDROP_LAYER_ID, ...FEEDS.flatMap(closureLayerIds)]

    for (const appearance of [
      { theme: 'dark' } as const,
      { mapStyle: 'parchment' } as const,
      { mapStyle: 'night_hike', redLight: true } as const,
    ]) {
      attachMapAppearance(m as never, appearance)
      const ground = closureTapeGround(appearance)
      const ink = closureInk(appearance)
      for (const id of FEEDS) {
        expect(m.paintProperties.get(`${id}/line-color`), id).toBe(ground)
        expect(m.paintProperties.get(`${closureTraceId(id)}/line-color`), id).toBe(ink)
        for (const symbol of [closureCrossesId(id), closureMarkId(id)]) {
          expect(m.paintProperties.get(`${symbol}/icon-color`), symbol).toBe(ink)
          expect(m.paintProperties.get(`${symbol}/icon-halo-color`), symbol).toBe(ground)
        }
      }
    }
    expect(m.styles).toEqual([])
  })
})

describe("the hiker's mark, over everything (#1581)", () => {
  it('draws its accuracy ring under the closure bands and the mark over the warning pins', () => {
    // Every other layer draws a place or a claim about one; this draws the
    // viewer, and a viewer under a place is a hiker who cannot find
    // themselves. The one thing above it is the ATC's notices, whose "nothing
    // on this map can cover one" was the rule first
    // (src/test/atcAlertProminence.test.ts) - and the mark is hollow, so a
    // notice over it hides its centre and nothing else.
    const ids = buildMapStyle(STYLE_OPTIONS).layers.map((layer) => layer.id)
    const mark = ids.indexOf(POSITION_LAYER_ID)

    const ring = ids.indexOf(POSITION_ACCURACY_LAYER_ID)
    // THE MARK OVER THE WARNING PINS, THE RING UNDER THE BANDS (v1.3.2
    // release review, chosen by the maintainer from drawn frames). #1599's
    // argument below - the mark is hollow, so what a safety mark covers is
    // its centre - holds for a band and not for a warning pin: the pin is
    // a 44 px filled disc over a 36 px mark, and covered all of it. So the
    // mark moved above the pins; the ring, a wash hundreds of pixels wide,
    // stayed where it was, under the bands, where it cannot tint them.
    expect(ids[mark - 1]).toBe(WARNING_LAYER_ID)
    expect(ids.slice(mark + 1)).toEqual([
      ...ATC_UPDATE_BAND_LAYER_IDS,
      ATC_UPDATE_POINT_LAYER_ID,
    ])
    // UNDER THE SAFETY MARKS SINCE #1599, where it used to be under the
    // ATC's notices alone: the maintainer asked for closures and warnings on
    // top, and #1581's own argument for letting a notice cover this mark -
    // it is hollow, so what is covered is its centre and not the ring or
    // the ticks - holds for a closure band and a warning pin unchanged.
    const bandLayers = (bandId: string) => closureLayerIds(bandId)
    expect(ids.slice(ring + 1).filter((id) => id !== POSITION_LAYER_ID)).toEqual([
      ...bandLayers(NETWORK_OVERVIEW_CLOSURE_LAYER_ID).filter(
        (id) => id !== closureCrossesId(NETWORK_OVERVIEW_CLOSURE_LAYER_ID),
      ),
      ...bandLayers(NEARBY_LONG_TERM_CLOSURE_LAYER_ID),
      ...bandLayers(CLOSURE_LAYER_ID),
      ...bandLayers(LONG_TERM_CLOSURE_LAYER_ID),
      ...bandLayers(CLUB_CLOSURE_LAYER_ID),
      CLUB_CLOSURE_POINT_LAYER_ID,
      CLUB_CLOSURE_FAR_LAYER_ID,
      WARNING_LAYER_ID,
      ...bandLayers(ATC_UPDATE_LAYER_ID),
      ATC_UPDATE_POINT_LAYER_ID,
    ])
    // Over every PLACE, still, which is what #1581 was about: the waypoint
    // pins, the workdays and the walk's own marks. What sits above it now is
    // the hazards, and only those.
    expect(ring).toBeGreaterThan(ids.indexOf(POI_LAYER_ID))
    expect(mark).toBeGreaterThan(ids.indexOf(POI_LAYER_ID))
    expect(ring).toBeLessThan(ids.indexOf(WARNING_LAYER_ID))
  })

  it('declares an empty position source for the shell to fill', () => {
    expect(buildMapStyle(STYLE_OPTIONS).sources[POSITION_SOURCE_ID]).toMatchObject({
      type: 'geojson',
    })
  })

  it('inks the mark for the sheet family the style is built in', () => {
    const inkOf = (theme: 'light' | 'dark') =>
      (
        buildMapStyle({ ...STYLE_OPTIONS, theme }).layers.find(
          (l) => l.id === POSITION_LAYER_ID,
        )?.paint as Record<string, unknown>
      )['text-color']

    expect(inkOf('light')).toBe(POSITION_INKS.day.ink)
    expect(inkOf('dark')).toBe(POSITION_INKS.night.ink)
  })
})

describe('afterTrailLineDrawn (#1727)', () => {
  it('attaches when the trails source reports loaded, and not before', () => {
    const m = new MockMap({})
    m.sourceIds = [TRAILS_SOURCE_ID]
    const detachInner = vi.fn()
    const attach = vi.fn(() => detachInner)

    afterTrailLineDrawn(m as never, true, attach)
    expect(attach).not.toHaveBeenCalled()

    m.loadedSources.add(TRAILS_SOURCE_ID)
    m.emit('sourcedata', { sourceId: TRAILS_SOURCE_ID })
    expect(attach).toHaveBeenCalledTimes(1)
    // And stops listening: a later sourcedata is not a second attach.
    m.emit('sourcedata', { sourceId: TRAILS_SOURCE_ID })
    expect(attach).toHaveBeenCalledTimes(1)
    expect(m.listenerCount('sourcedata')).toBe(0)
    expect(m.listenerCount('idle')).toBe(0)
  })

  it('never waits on the same map twice', () => {
    const m = new MockMap({})
    m.sourceIds = [TRAILS_SOURCE_ID]
    m.loadedSources.add(TRAILS_SOURCE_ID)
    afterTrailLineDrawn(m as never, true, () => () => {})
    // The line's tiles load again after a pan, and a second attach - a
    // legend tap - must not wait for them.
    m.loadedSources.delete(TRAILS_SOURCE_ID)

    const attach = vi.fn(() => () => {})
    afterTrailLineDrawn(m as never, true, attach)
    expect(attach).toHaveBeenCalledTimes(1)
  })

  it('attaches anyway once TRAIL_LINE_WAIT_MS has passed, so a line that never reports cannot hold the pins off the map', () => {
    vi.useFakeTimers()
    try {
      const m = new MockMap({})
      m.sourceIds = [TRAILS_SOURCE_ID]
      const attach = vi.fn(() => () => {})
      afterTrailLineDrawn(m as never, true, attach)

      vi.advanceTimersByTime(TRAIL_LINE_WAIT_MS - 1)
      expect(attach).not.toHaveBeenCalled()
      vi.advanceTimersByTime(1)
      expect(attach).toHaveBeenCalledTimes(1)
      expect(m.listenerCount('sourcedata')).toBe(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('detaches the inner attach, and the wait, whichever is in progress', () => {
    vi.useFakeTimers()
    try {
      const waiting = new MockMap({})
      waiting.sourceIds = [TRAILS_SOURCE_ID]
      const attach = vi.fn(() => () => {})
      const detach = afterTrailLineDrawn(waiting as never, true, attach)
      detach()
      vi.advanceTimersByTime(TRAIL_LINE_WAIT_MS)
      expect(attach).not.toHaveBeenCalled()
      expect(waiting.listenerCount('sourcedata')).toBe(0)

      const drawn = new MockMap({})
      drawn.sourceIds = [TRAILS_SOURCE_ID]
      drawn.loadedSources.add(TRAILS_SOURCE_ID)
      const detachInner = vi.fn()
      afterTrailLineDrawn(drawn as never, true, () => detachInner)()
      expect(detachInner).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('the Highlands Trail as a main trail (#2104)', () => {
  // **#2104 — Draw the Highlands Trail as a main trail, beside the A.T. and
  // the Long Path**, decided by the maintainer's poll of 2026-12-12. A main
  // trail is a source in PRIMARY_TRAIL_SOURCES, so this block asks the built
  // style what that gives one feature of NYNJTC's Highlands feed, shaped as
  // production release 2026-10-17-2 publishes it (read 2026-12-12): source
  // `nynjtc_highlands_trail`, blaze_color "Unknown" - the layer has no blaze
  // field - and name "Highlands".
  const LIVE = { ...STYLE_OPTIONS, background: 'hiking_topo_live' as const }
  const highlands = {
    source: HIGHLANDS_TRAIL_SOURCE,
    blaze_color: 'Unknown',
    name: 'Highlands',
  }
  const park = { source: 'oprhp_trails', blaze_color: 'Unknown' }
  const colorSpec = latest.paint_line['line-color']
  const widthSpec = latest.paint_line['line-width']
  const dashSpec = latest.paint_line['line-dasharray']
  const evaluate = (
    built: ReturnType<typeof buildMapStyle>,
    id: string,
    property: 'line-width' | 'line-dasharray',
    properties: Record<string, unknown>,
    zoom = 12,
  ): unknown => {
    const found = built.layers.find((l) => l.id === id)
    if (!found) throw new Error(`no layer ${id} in the built style`)
    const compiled = createExpression(
      (found.paint as Record<string, unknown>)[property] as never,
      (property === 'line-width' ? widthSpec : dashSpec) as never,
    )
    if (compiled.result === 'error') throw new Error(`${property} on ${id} is not valid`)
    const value = compiled.value.evaluate({ zoom }, { properties } as never)
    return Array.isArray(value) ? [...value] : value
  }

  it('lists nynjtc_highlands_trail third in PRIMARY_TRAIL_SOURCES, after the A.T. and the Long Path', () => {
    expect(HIGHLANDS_TRAIL_SOURCE).toBe('nynjtc_highlands_trail')
    expect(PRIMARY_TRAIL_SOURCES).toEqual([
      CENTERLINE_SOURCE,
      LONG_PATH_SOURCE,
      HIGHLANDS_TRAIL_SOURCE,
    ])
    expect(TRAIL_LINE_WIDTHS[HIGHLANDS_TRAIL_SOURCE]).toBe(PRIMARY_TRAIL_WIDTH)
  })

  it('draws a Highlands Trail line at PRIMARY_TRAIL_WIDTH and sorts it with the A.T., over a park trail', () => {
    const paint = layer(BLAZE_LAYER_ID).paint as Record<string, unknown>
    expect(widthFor(seamTier(paint['line-width']), HIGHLANDS_TRAIL_SOURCE)).toBe(
      PRIMARY_TRAIL_WIDTH,
    )
    expect(sortKeyFor(BLAZE_LAYER_ID, HIGHLANDS_TRAIL_SOURCE)).toBe(
      sortKeyFor(BLAZE_LAYER_ID, CENTERLINE_SOURCE),
    )
    expect(sortKeyFor(BLAZE_LAYER_ID, HIGHLANDS_TRAIL_SOURCE)).toBeGreaterThan(
      sortKeyFor(BLAZE_LAYER_ID, 'oprhp_trails'),
    )
    // And on the nearby network's own layers, where its lines actually
    // arrive, with blaze colours on and off alike.
    for (const blazeColorsShown of [true, false]) {
      const built = buildMapStyle({ ...LIVE, blazeColorsShown })
      for (const id of [NEARBY_BLAZE_LAYER_ID, NEARBY_BLAZE_UNTAKEN_LAYER_ID]) {
        expect(
          evaluate(built, id, 'line-width', highlands),
          `${id} ${blazeColorsShown}`,
        ).toBe(PRIMARY_TRAIL_WIDTH)
      }
    }
  })

  it('keeps a Highlands Trail line solid with blaze colours off, where a park trail is dashed', () => {
    const built = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    for (const id of BLAZE_LINE_LAYER_IDS) {
      expect(evaluate(built, id, 'line-dasharray', highlands), id).toEqual([
        ...SOLID_DASH,
      ])
      expect(evaluate(built, id, 'line-dasharray', park), id).toEqual([
        ...CONTEXT_TRAIL_DASH,
      ])
    }
  })

  it('inks a Highlands Trail line the neutral grey with blaze colours on and PLAIN_TRAIL_COLOR with them off', () => {
    // No blaze is published, so the hues give it the colour every unrecorded
    // blaze gets - never a teal this project would have had to guess.
    const on = buildMapStyle({ ...LIVE, blazeColorsShown: true })
    const off = buildMapStyle({ ...LIVE, blazeColorsShown: false })
    for (const id of [NEARBY_BLAZE_LAYER_ID, NEARBY_BLAZE_UNTAKEN_LAYER_ID]) {
      expect(paintFor(on, id, 'line-color', colorSpec, highlands), id).toBe(
        paintFor(on, id, 'line-color', colorSpec, park),
      )
      expect(paintFor(on, id, 'line-color', colorSpec, highlands), id).toBe(
        NEUTRAL_BLAZE_COLOR,
      )
      expect(paintFor(off, id, 'line-color', colorSpec, highlands), id).toBe(
        PLAIN_TRAIL_COLOR,
      )
    }
  })

  it('draws the Highlands Trail sketch below the seam at the A.T.’s far weight and inside its casing', () => {
    expect(
      widthFor(NETWORK_OVERVIEW_FAR_WIDTH_EXPRESSION, HIGHLANDS_TRAIL_SOURCE, {
        through_route: true,
      }),
    ).toBe(NETWORK_OVERVIEW_FAR_WIDTH)
    const built = buildMapStyle(STYLE_OPTIONS)
    const casing = built.layers.find((l) => l.id === NETWORK_OVERVIEW_CASING_LAYER_ID) as
      { filter?: unknown } | undefined
    const passes = (properties: Record<string, unknown>) =>
      featureFilter(casing?.filter as never, 'layers[0].filter').filter(
        { zoom: 5 } as never,
        { properties, type: 2 } as never,
      )
    expect(passes(highlands)).toBe(true)
    expect(passes(park)).toBe(false)
  })
})
