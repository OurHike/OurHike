import { describe, it, expect } from 'vitest'
import {
  buildTrailLabelLayer,
  CHOSEN_LABEL_SORT_KEY,
  NEARBY_LABEL_SORT_KEY,
  THROUGH_ROUTE_SOURCES,
  TRAIL_LABEL_FILTER,
  TRAIL_LABEL_LAYER_ID,
  TRAIL_LABEL_MAX_ANGLE,
  TRAIL_LABEL_MIN_ZOOM,
  TRAIL_LABEL_SORT_KEY_EXPRESSION,
  TRAIL_LABEL_SPACING_EXPRESSION,
} from './trailLabels'
import { nearbyTrailOpacityExpression, CHOSEN_SYSTEM_SOURCES } from './nearbyTrails'
import {
  BLAZE_LAYER_ID,
  PRIMARY_TRAIL_SORT_KEY,
  PRIMARY_TRAIL_SOURCES,
  SIDE_TRAIL_SORT_KEY,
  TRAILS_SOURCE_ID,
  buildMapStyle,
} from './style'
import { POI_LAYER_ID, POI_PIN_MIN_ZOOM } from './poiLayers'
import { WARNING_LAYER_ID } from './warningLayers'

const STYLE_OPTIONS = {
  topoArchiveUrl: 'pmtiles://archive.pmtiles',
  trailsUrl: 'blob:trails',
  background: 'usgs_topo_offline' as const,
}

const LABEL = buildTrailLabelLayer(
  TRAILS_SOURCE_ID,
  '#14130f',
  '#ffffff',
  POI_PIN_MIN_ZOOM,
)

function layerIds() {
  return buildMapStyle(STYLE_OPTIONS).layers.map((l) => l.id)
}

function layout(layer: { layout?: unknown }): Record<string, unknown> {
  return layer.layout as Record<string, unknown>
}

/** One built layer's paint, or a failure naming the layer - so a rename reads
 *  as "no layer" rather than as an undefined paint property. */
function paintOf(layerId: string): Record<string, unknown> {
  const found = buildMapStyle(STYLE_OPTIONS).layers.find((l) => l.id === layerId)
  if (found === undefined) throw new Error(`no layer "${layerId}" in the style`)
  return found.paint as Record<string, unknown>
}

describe('the trail-name label layer', () => {
  it('names a trail from the property the tap handler already reads', () => {
    // `name` is what map/lineTaps.ts pulls off a tapped feature for the sheet.
    // One property, so a trail the sheet can name is a trail the map can label.
    expect(layout(LABEL)['text-field']).toEqual(['get', 'name'])
  })

  it('draws the name along its line, not floating beside a point', () => {
    expect(layout(LABEL)['symbol-placement']).toBe('line')
  })

  it('carries the filter that decides what gets a name', () => {
    expect((LABEL as { filter?: unknown }).filter).toEqual(TRAIL_LABEL_FILTER)
  })

  it('lets a name that will not fit be dropped, rather than placing it off its trail', () => {
    // MapLibre's own behaviour for `symbol-placement: line`, kept by NOT
    // setting text-allow-overlap. A name printed where its trail is not is the
    // false statement at a junction this layer exists to prevent.
    expect(layout(LABEL)['text-allow-overlap']).toBeUndefined()
    expect(layout(LABEL)['text-ignore-placement']).toBeUndefined()
  })
})

describe('what gets a name, and what deliberately does not', () => {
  /** MapLibre semantics for the three operators the filter uses: `to-string`
   *  renders a missing property as "", `all` is a conjunction, `in` is set
   *  membership. Interpreted rather than shape-asserted, for the reason
   *  nearbyTrails.test.ts gives - a structural check agrees with a bug. */
  function labelled(name: string | null, source: string | null): boolean {
    const [op, hasName, notThroughRoute] = TRAIL_LABEL_FILTER
    expect(op).toBe('all')

    const [neq, , empty] = hasName as unknown[]
    expect(neq).toBe('!=')
    const named = (name ?? '') !== (empty as string)

    const [not, inExpr] = notThroughRoute as unknown[]
    expect(not).toBe('!')
    const members = ((inExpr as unknown[])[2] as ['literal', string[]])[1]
    return named && !members.includes(source ?? '')
  }

  it('labels a named side trail, which nothing else on the screen names', () => {
    expect(labelled('Campbell Shelter Side Trail', 'side_trails')).toBe(true)
  })

  it('does NOT label the through-route, because the header already names it', () => {
    // Measured 2026-08-23 against the live bucket: all 3,025 centerline
    // segments carry "Appalachian National Scenic Trail", which at
    // symbol-spacing 250 would repeat down the whole corridor - the same fact
    // the header states, over and over, on the one line the screen is about.
    // lib/lineDetail.ts already refuses this repetition in the sheet.
    expect(labelled('Appalachian National Scenic Trail', 'centerline')).toBe(false)
  })

  it('does NOT label a Highlands Trail line along its length, because its badge names it (#2104)', () => {
    // nynjtc_highlands_trail joined the through-routes under #2104, so its
    // name moves from "Highlands" repeated along the line to the one badge
    // map/trailBadges.ts draws - a badge or an along-line name, never both.
    expect(labelled('Highlands', 'nynjtc_highlands_trail')).toBe(false)
    expect(labelled('Long Path', 'nynjtc_long_path')).toBe(false)
  })

  it('omits an unnamed trail rather than labelling it "Unnamed"', () => {
    // The restraint lib/lineDetail.ts applies to a spur with no resolved
    // destination. A label this map invented is a fact about somebody else's
    // data that nobody stands behind.
    expect(labelled(null, 'side_trails')).toBe(false)
    expect(labelled('', 'side_trails')).toBe(false)
  })

  it('labels a named line from a source it has never heard of', () => {
    // A nearby network's trail is exactly what this layer is for, and an
    // unrecognised source is not a through-route - so it gets its name.
    expect(labelled('Suffern–Bear Mountain Trail', 'oprhp_trails')).toBe(true)
  })

  it('keeps its through-route list pinned to the map style’s', () => {
    // Restated rather than imported, because style.ts imports THIS module and
    // the reverse would be a cycle. Only safe while the two cannot drift.
    expect(THROUGH_ROUTE_SOURCES).toEqual(PRIMARY_TRAIL_SOURCES)
  })
})

describe('labels dim with their lines', () => {
  it('takes the line’s own opacity expression, not a copy of the rule', () => {
    // features/NEARBY_TRAILS.md §1, and the half #783 could not build. One
    // expression shared with the blaze layer is what stops a label drifting
    // away from the line it names — a full-strength name on a ghosted line
    // points at the wrong thing.
    const paint = LABEL.paint as Record<string, unknown>
    expect(paint['text-opacity']).toEqual(nearbyTrailOpacityExpression())
  })

  it('is the same expression the blaze layer paints with, in the built style', () => {
    expect(paintOf(TRAIL_LABEL_LAYER_ID)['text-opacity']).toEqual(
      paintOf(BLAZE_LAYER_ID)['line-opacity'],
    )
  })
})

describe('the sort key, which runs the opposite way from the lines’', () => {
  // The trap this module was written around. `line-sort-key` HIGHER draws
  // later and therefore on top; `symbol-sort-key` LOWER is placed first and
  // therefore WINS. Copying the line expression would have given the chosen
  // trail's label the worst claim on space at a crowded junction — the one
  // place the feature exists to help.

  it('gives the chosen trail the LOWER key, so its label is placed first', () => {
    expect(CHOSEN_LABEL_SORT_KEY).toBeLessThan(NEARBY_LABEL_SORT_KEY)
  })

  it('is inverted relative to the line sort key, and that is the point', () => {
    // Asserted as a relationship rather than as two numbers: if somebody
    // "fixes" the labels to match the lines, this fails and says why.
    const linesFavourHigher = PRIMARY_TRAIL_SORT_KEY > SIDE_TRAIL_SORT_KEY
    const labelsFavourLower = CHOSEN_LABEL_SORT_KEY < NEARBY_LABEL_SORT_KEY

    expect(linesFavourHigher).toBe(true)
    expect(labelsFavourLower).toBe(true)
  })

  it('resolves the chosen system to the winning key and everything else to the loser', () => {
    const [op, condition, whenChosen, whenNearby] = TRAIL_LABEL_SORT_KEY_EXPRESSION
    expect(op).toBe('case')

    const members = ((condition as unknown[])[2] as ['literal', string[]])[1]
    expect(members).toEqual([...CHOSEN_SYSTEM_SOURCES])
    expect(whenChosen).toBe(CHOSEN_LABEL_SORT_KEY)
    expect(whenNearby).toBe(NEARBY_LABEL_SORT_KEY)
  })
})

describe('where it sits in the stack', () => {
  it('is placed before every pin, so a trail name can never suppress a waypoint', () => {
    // The safety rule, and the one an earlier draft of this layer broke.
    // Placement runs TOP-DOWN — liveTopo.test.ts's pins-last case establishes
    // that from MapLibre's own PauseablePlacement, which starts at
    // `order.length - 1` and decrements — so a LATER symbol layer wins. A
    // trail name is the lowest-priority symbol on this map, so it must come
    // first and lose.
    const ids = layerIds()

    expect(ids.indexOf(TRAIL_LABEL_LAYER_ID)).toBeGreaterThan(-1)
    // THE PIN CLAUSE WENT ON 2026-09-20, and the safety rule it stood for did
    // not. The waypoints moved below the trail lines so the line draws over
    // them, which puts this label after the pins rather than before. A trail
    // name still cannot suppress a waypoint - poiLayers.ts allows overlap and
    // ignores placement, so no symbol can suppress one - and that is now
    // asserted where the mechanism is, in liveTopo.test.ts.
    expect(ids.indexOf(TRAIL_LABEL_LAYER_ID)).toBeGreaterThan(ids.indexOf(POI_LAYER_ID))
    expect(ids.indexOf(TRAIL_LABEL_LAYER_ID)).toBeLessThan(ids.indexOf(WARNING_LAYER_ID))
  })

  it('draws over the line it names', () => {
    const ids = layerIds()
    expect(ids.indexOf(BLAZE_LAYER_ID)).toBeLessThan(ids.indexOf(TRAIL_LABEL_LAYER_ID))
  })

  it('ships on the offline sheet, not only the live one', () => {
    // The trails draw on both, so their names do too — and it is why the
    // offline style had to start declaring a glyph endpoint.
    expect(layerIds()).toContain(TRAIL_LABEL_LAYER_ID)
    expect(buildMapStyle(STYLE_OPTIONS).glyphs).toBeDefined()
  })

  it('starts at the overview band, below the pin seam (#1283)', () => {
    // This used to borrow the pins' z9, which kept every name off exactly
    // the screen the complaint was about - the opening camera. The floor is
    // the overview band now; what stages the labels above it is the ladder.
    const label = buildMapStyle(STYLE_OPTIONS).layers.find(
      (l) => l.id === TRAIL_LABEL_LAYER_ID,
    )
    expect((label as { minzoom?: number }).minzoom).toBe(TRAIL_LABEL_MIN_ZOOM)
    expect(TRAIL_LABEL_MIN_ZOOM).toBeLessThan(POI_PIN_MIN_ZOOM)
  })

  it('names sparser at the overview than at hiking zooms, and drops a bent name', () => {
    // Both measured on the handoff prototype's four cameras: 250 px between
    // repeats is right on a park and seven copies across a state.
    expect(layout(LABEL)['symbol-spacing']).toEqual(TRAIL_LABEL_SPACING_EXPRESSION)
    const spacing = TRAIL_LABEL_SPACING_EXPRESSION
    expect(spacing[0]).toBe('interpolate')
    expect(spacing[3]).toBe(TRAIL_LABEL_MIN_ZOOM)
    expect(spacing[4] as number).toBeGreaterThan(spacing[6] as number)
    expect(spacing[6]).toBe(250)
    expect(layout(LABEL)['text-max-angle']).toBe(TRAIL_LABEL_MAX_ANGLE)
    expect(TRAIL_LABEL_MAX_ANGLE).toBeLessThan(45)
  })
})
