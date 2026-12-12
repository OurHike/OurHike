import { describe, it, expect } from 'vitest'
import {
  buildLineDetail,
  CHOSEN_SYSTEM_SOURCES,
  THROUGH_ROUTE_SOURCES,
  type TappedLineFacts,
  type TrailSourceTable,
} from './lineDetail'
import { PRIMARY_TRAIL_SOURCES } from '../map/style'
import { CHOSEN_SYSTEM_SOURCES as MAP_CHOSEN_SYSTEM_SOURCES } from '../map/nearbyTrails'
import { TRAILS } from './trails'
import type { SpurRecord } from './spurDestination'
import type { StoredPoi } from './trailData'
import type { LineClimb } from './lineClimb'
import { STANDARD_PACE } from './pace'

// What the line-detail sheet says (#134), decided as strings so the
// decisions are testable without a canvas. The fixture spur is the one
// SPUR_TRAILS.md §3 sketches: blue-blazed, 0.2 mi to Rocky Run Shelter,
// joining the AT at mi 1,043.2.

const ROCKY_RUN: StoredPoi = {
  id: 'atc_shelters:rocky-run',
  type: 'shelter',
  name: 'Rocky Run Shelter',
  lat: 39.4,
  lon: -77.6,
  confidence: 'high',
}

const SPUR_LINE: TappedLineFacts = {
  id: 'side_trails:abc',
  source: 'side_trails',
  name: 'Rocky Run Spur Trail',
  blazeColor: 'Blue',
}

function spur(overrides: Partial<SpurRecord> = {}): Record<string, SpurRecord> {
  return {
    'side_trails:abc': {
      name: 'Rocky Run Spur Trail',
      length_ft: 1056, // 0.2 mi
      destination_poi_id: 'atc_shelters:rocky-run',
      destination_distance_m: 1,
      junction_mile: 1043.2,
      ...overrides,
    },
  }
}

describe('a spur', () => {
  it('says everything SPUR_TRAILS.md sketches, in its words', () => {
    const detail = buildLineDetail(SPUR_LINE, spur(), [ROCKY_RUN])

    expect(detail.heading).toBe('Blue blaze · spur')
    expect(detail.name).toBe('Rocky Run Spur Trail')
    expect(detail.destinationLine).toBe('To Rocky Run Shelter — 0.2 mi each way')
    expect(detail.roundTripLine).toMatch(/there and back$/)
    expect(detail.junctionLine).toBe('Joins the AT at mi 1,043.2')
    expect(detail.sourceLine).toBe(
      'From the Appalachian Trail Conservancy’s side trails data.',
    )
  })

  it('shows the distance alone when no destination resolved - never "Unknown destination"', () => {
    const detail = buildLineDetail(
      SPUR_LINE,
      spur({ destination_poi_id: null, destination_distance_m: null }),
      [ROCKY_RUN],
    )

    expect(detail.destinationLine).toBe('0.2 mi each way')
  })

  it('does not name a destination this phone cannot resolve to a name', () => {
    // A release skew case: the spur record points at a POI id the stored
    // POIs do not hold. "To atc_shelters:rocky-run" would be worse than the
    // distance alone.
    const detail = buildLineDetail(SPUR_LINE, spur(), [])

    expect(detail.destinationLine).toBe('0.2 mi each way')
  })

  it('leaves the destination unnamed when the match is not confident', () => {
    // describeSpur's own 50 m bar: a wrongly-named destination sends
    // someone downhill expecting water that is somewhere else.
    const detail = buildLineDetail(SPUR_LINE, spur({ destination_distance_m: 140 }), [
      ROCKY_RUN,
    ])

    expect(detail.destinationLine).toBe('0.2 mi each way')
  })

  it('omits the junction line when the pipeline published null', () => {
    // Null means the spur's two ends could not be told apart (#136), and a
    // sheet must not guess a mile the pipeline refused to.
    const detail = buildLineDetail(SPUR_LINE, spur({ junction_mile: null }), [ROCKY_RUN])

    expect(detail.junctionLine).toBeNull()
  })

  it('omits the junction line for a release that predates the field', () => {
    const detail = buildLineDetail(SPUR_LINE, spur({ junction_mile: undefined }), [
      ROCKY_RUN,
    ])

    expect(detail.junctionLine).toBeNull()
  })

  it('states the numbers on a long spur as readily as a short one', () => {
    // No length threshold at either end: the 4.53 mi outlier is a nine-mile
    // round trip, which is precisely the case a hiker most needs told.
    const detail = buildLineDetail(SPUR_LINE, spur({ length_ft: 23_918 }), [ROCKY_RUN])

    expect(detail.destinationLine).toBe('To Rocky Run Shelter — 4.5 mi each way')
    expect(detail.roundTripLine).toMatch(/there and back$/)
  })
})

describe('every other line', () => {
  it('names the through-route as the trail it is', () => {
    const detail = buildLineDetail(
      { id: 'centerline:chain:0', source: 'centerline', name: null, blazeColor: 'White' },
      {},
      [],
    )

    expect(detail.heading).toBe('White blaze · Appalachian Trail')
    expect(detail.name).toBeNull()
    expect(detail.destinationLine).toBeNull()
    expect(detail.sourceLine).toBe(
      'From the Appalachian Trail Conservancy’s trail centerline.',
    )
  })

  it('heads an untaken Long Path or Highlands Trail line that publishes no name with its blaze alone, never as the Appalachian Trail', () => {
    // An untaken through-route names itself from its own data. With no
    // `name` on the feature there is nothing to name it by, and the app's
    // own trailName ("Appalachian Trail", the default) is a different trail.
    // The sheet's other two name fields already omit here - `name` and
    // `trailMark` both read `line.name` - so the heading omits too.
    const longPath = buildLineDetail(
      {
        id: 'nynjtc_long_path:12',
        source: 'nynjtc_long_path',
        name: null,
        blazeColor: 'Aqua',
      },
      {},
      [],
    )
    expect(longPath.heading).toBe('Aqua blaze')
    expect(longPath.name).toBeNull()
    expect(longPath.trailMark).toBeNull()

    const highlands = buildLineDetail(
      {
        id: 'nynjtc_highlands_trail:324',
        source: 'nynjtc_highlands_trail',
        name: '  ',
        blazeColor: 'Unknown',
      },
      {},
      [],
    )
    expect(highlands.heading).toBe('Blaze not recorded')
    expect(highlands.name).toBeNull()
    expect(highlands.trailMark).toBeNull()
  })

  it('calls a side trail with no spur record a side trail', () => {
    // Access approaches and alternate routes are real side trails ATC
    // classifies as something other than a spur - and a spur record can
    // also simply be missing on an old release.
    const detail = buildLineDetail(
      {
        id: 'side_trails:xyz',
        source: 'side_trails',
        name: 'Approach Trail',
        blazeColor: 'Blue',
      },
      {},
      [],
    )

    expect(detail.heading).toBe('Blue blaze · side trail')
    expect(detail.name).toBe('Approach Trail')
  })

  it('says plainly when the blaze is unknown, and keeps unblazed apart from it', () => {
    // WIREFRAMES.md §3: "says plainly when it's unknown". The pipeline's
    // "None" is CONFIRMED unblazed while "Unknown" failed to decode -
    // different claims, and flattening them would assert something nobody
    // checked.
    const facts = (blazeColor: string | null): TappedLineFacts => ({
      id: 'side_trails:xyz',
      source: 'side_trails',
      name: null,
      blazeColor,
    })

    expect(buildLineDetail(facts('Unknown'), {}, []).heading).toBe(
      'Blaze not recorded · side trail',
    )
    expect(buildLineDetail(facts(null), {}, []).heading).toBe(
      'Blaze not recorded · side trail',
    )
    expect(buildLineDetail(facts('None'), {}, []).heading).toBe('Unblazed · side trail')
    expect(buildLineDetail(facts('Other'), {}, []).heading).toBe(
      'Other blaze · side trail',
    )
  })

  it('shows a future source id raw rather than nothing', () => {
    // The same call chrome/poiSources.ts makes: a raw id is a poor label
    // and still tells someone more than silence.
    const detail = buildLineDetail(
      { id: 'long_path:1', source: 'long_path', name: 'Long Path', blazeColor: 'Blue' },
      {},
      [],
    )

    expect(detail.sourceLine).toBe('From long_path.')
  })

  it('keeps its through-route list pinned to the map style’s', () => {
    // Restated rather than imported so lib/ stays free of the map layer -
    // which only holds if the two lists cannot drift apart silently.
    expect(THROUGH_ROUTE_SOURCES).toEqual(PRIMARY_TRAIL_SOURCES)
  })

  it('keeps its chosen-system list pinned to the map’s', () => {
    expect(CHOSEN_SYSTEM_SOURCES).toEqual(MAP_CHOSEN_SYSTEM_SOURCES)
  })
})

// features/NEARBY_TRAILS.md §§2, 3 and 6 - what a line belonging to somebody
// else's network says, and what it refuses to offer (#783).

/** A nearby trail as the network artifact publishes it. */
const NEARBY_LINE: TappedLineFacts = {
  id: 'oprhp_trails:8812',
  source: 'oprhp_trails',
  name: 'Suffern–Bear Mountain Trail',
  blazeColor: 'Yellow',
  lengthMiles: 24,
  park: 'Harriman State Park',
  trailStatus: 'Open',
}

/** The published attribution for that source, verbatim from
 *  pipeline/sources.json's `oprhp_trails` record. */
const SOURCES: TrailSourceTable = {
  oprhp_trails: {
    attribution: 'New York State Office of Parks, Recreation and Historic Preservation',
    edited: '2026-08-04T12:00:00Z',
  },
}

describe('a club’s own line', () => {
  it('marks a club line so the sheet can say it is drawn and not routed', () => {
    expect(buildLineDetail({ ...NEARBY_LINE, lineKind: 'club' }, {}, []).isClubLine).toBe(
      true,
    )
  })

  it('marks no network line, and no line of a release that predates the mark', () => {
    expect(buildLineDetail(NEARBY_LINE, {}, []).isClubLine).toBe(false)
    expect(buildLineDetail({ ...NEARBY_LINE, lineKind: null }, {}, []).isClubLine).toBe(
      false,
    )
    expect(
      buildLineDetail({ ...NEARBY_LINE, lineKind: 'network' }, {}, []).isClubLine,
    ).toBe(false)
  })
})

describe('a nearby trail’s sheet', () => {
  it('names its length and its park on one line', () => {
    const detail = buildLineDetail(NEARBY_LINE, {}, [], 'imperial', 'Appalachian Trail')
    expect(detail.extentLine).toBe('24.0 mi · Harriman State Park')
  })

  it('keeps whichever half it has when the other is missing', () => {
    // OPRHP publishes Miles on every segment and a Unit on most, so a trail
    // with a length and no park is ordinary rather than an error - and
    // "24.0 mi · " with nothing after it would read as one.
    const noPark = buildLineDetail({ ...NEARBY_LINE, park: null }, {}, [])
    expect(noPark.extentLine).toBe('24.0 mi')

    const noLength = buildLineDetail({ ...NEARBY_LINE, lengthMiles: null }, {}, [])
    expect(noLength.extentLine).toBe('Harriman State Park')

    const neither = buildLineDetail(
      { ...NEARBY_LINE, lengthMiles: null, park: null },
      {},
      [],
    )
    expect(neither.extentLine).toBeNull()
  })

  it('takes its provenance from the published attribution, never from a table in this file', () => {
    // §6's prohibition. The wording is a licence condition, so it ships from
    // the steward's own record and this client only renders it.
    const detail = buildLineDetail(
      NEARBY_LINE,
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      SOURCES,
    )
    expect(detail.sourceLine).toBe(
      'From New York State Office of Parks, Recreation and Historic Preservation.',
    )
  })

  it('falls back to the raw source id when nothing published an attribution', () => {
    const detail = buildLineDetail(NEARBY_LINE, {}, [])
    expect(detail.sourceLine).toBe('From oprhp_trails.')
  })

  it('says a trail is not the chosen one, and where switching lives', () => {
    const detail = buildLineDetail(NEARBY_LINE, {}, [])
    expect(detail.switchNote).toBe(
      'Not the trail you chose. Switching happens in the picker.',
    )
  })

  it('says nothing about switching on the chosen trail’s own lines', () => {
    for (const source of CHOSEN_SYSTEM_SOURCES) {
      const detail = buildLineDetail(
        { id: 'x', source, name: null, blazeColor: 'White' },
        {},
        [],
      )
      expect(detail.switchNote).toBeNull()
    }
  })
})

describe('a long-term closed trail', () => {
  it('names the steward who closed it and the layer’s own edit date', () => {
    const detail = buildLineDetail(
      { ...NEARBY_LINE, trailStatus: 'Closed' },
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      SOURCES,
    )
    expect(detail.closureLine).toBe(
      'Closed by New York State Office of Parks, Recreation and Historic Preservation · layer edited 4 Aug 2026',
    )
  })

  it('drops the "by" clause rather than inventing an authority for the claim', () => {
    const detail = buildLineDetail({ ...NEARBY_LINE, trailStatus: 'Closed' }, {}, [])
    expect(detail.closureLine).toBe('Closed')
  })

  it('says nothing for a status that is not "closed"', () => {
    // §3 is explicit that Proposed and blank/Unknown never ship at all, so a
    // value arriving here that is neither is a fact the sheet has nothing to
    // say about - not one it should paraphrase.
    for (const status of ['Open', 'Proposed', 'Unknown', '', null, undefined]) {
      const detail = buildLineDetail({ ...NEARBY_LINE, trailStatus: status }, {}, [])
      expect(detail.closureLine).toBeNull()
    }
  })

  it('reads the status case-insensitively, because a steward’s casing is not a decision', () => {
    for (const status of ['closed', 'CLOSED', ' Closed ']) {
      const detail = buildLineDetail({ ...NEARBY_LINE, trailStatus: status }, {}, [])
      expect(detail.closureLine).toBe('Closed')
    }
  })
})

describe('a section an organization’s own notice closed', () => {
  // What dbt's int_trail_lines__network_section_closures ships: USFS drew the
  // line, PATC's notice named its section closed, and the reason is PATC's
  // own sentence, verbatim.
  const SECTION_CLOSED = {
    ...NEARBY_LINE,
    source: 'usfs_trails',
    name: 'TUSCARORA - DOLL RIDGE',
    trailStatus: 'closed',
    closureKind: 'section',
    closureReason:
      'The Tuscarora Trail section just west of Massanutten Mountain is closed due to loss of landowner permission.',
    closureSource: 'patc_tuscarora_updates',
  }

  it('says who closed it in their words, with no “temporarily” their notice did not say', () => {
    const detail = buildLineDetail(
      SECTION_CLOSED,
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      {
        ...SOURCES,
        usfs_trails: { attribution: 'USDA Forest Service' },
        patc_tuscarora_updates: {
          attribution: 'Potomac Appalachian Trail Club (Tuscarora Trail Committee)',
        },
      },
    )
    expect(detail.closureLine).toBe(
      'Closed by Potomac Appalachian Trail Club (Tuscarora Trail Committee) · The Tuscarora Trail section just west of Massanutten Mountain is closed due to loss of landowner permission.',
    )
  })
})

describe('a temporarily closed area on a trail (#1142)', () => {
  // What the exporter ships on an area-derived closed record: the closure
  // LAYER's own registry key and the closing org's reason, verbatim -
  // export_nearby_trails.apply_area_closures. The line itself can belong to
  // a different organization entirely, which is the case that matters.
  const AREA_CLOSED = {
    ...NEARBY_LINE,
    source: 'nynjtc_long_path',
    name: 'Long Path',
    trailStatus: 'closed',
    closureKind: 'area',
    closureReason: 'Closed Until 2027',
    closureSource: 'oprhp_trail_closures',
  }
  const WITH_CLOSURE_LAYER: TrailSourceTable = {
    ...SOURCES,
    nynjtc_long_path: { attribution: 'New York–New Jersey Trail Conference' },
    oprhp_trail_closures: {
      attribution: 'New York State Office of Parks, Recreation and Historic Preservation',
    },
  }

  it('speaks in the closing organization’s voice, not the line’s', () => {
    const detail = buildLineDetail(
      AREA_CLOSED,
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      WITH_CLOSURE_LAYER,
    )
    // NYNJTC drew this line; OPRHP closed the ground. The sentence is
    // OPRHP's - reading it in NYNJTC's name is the misattribution #1142
    // exists to prevent.
    expect(detail.closureLine).toBe(
      'Temporarily closed by New York State Office of Parks, Recreation and Historic Preservation · Closed Until 2027',
    )
  })

  it('shows no date, because the closure layer publishes none per feature', () => {
    // The trails LAYER's edit date is in the table (SOURCES carries one for
    // oprhp_trails) and must not leak into this sentence: it is a fact about
    // the wrong layer. apply_area_closures' own rule: nothing invented.
    const detail = buildLineDetail(
      { ...AREA_CLOSED, source: 'oprhp_trails' },
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      WITH_CLOSURE_LAYER,
    )
    expect(detail.closureLine).not.toContain('layer edited')
  })

  it('drops the by-clause rather than printing a registry key as an authority', () => {
    // No table entry for the closure layer: the reason still shows - it is
    // the safety payload - but "by oprhp_trail_closures" would read as a
    // malfunction on the one line a hiker is meant to obey.
    const detail = buildLineDetail(AREA_CLOSED, {}, [])
    expect(detail.closureLine).toBe('Temporarily closed · Closed Until 2027')
  })

  it('stands alone when the closing organization gave no reason', () => {
    const detail = buildLineDetail({ ...AREA_CLOSED, closureReason: null }, {}, [])
    expect(detail.closureLine).toBe('Temporarily closed')
  })

  it('keeps the long-term voice for a record with no kind at all', () => {
    // An artifact published before #964 split the feeds carries closed
    // records with no closure_kind - and in that world the long-term voice
    // was the only voice there was, so it is what that build meant.
    const detail = buildLineDetail(
      { ...NEARBY_LINE, trailStatus: 'Closed' },
      {},
      [],
      'imperial',
      'Appalachian Trail',
      undefined,
      SOURCES,
    )
    expect(detail.closureLine).toBe(
      'Closed by New York State Office of Parks, Recreation and Historic Preservation · layer edited 4 Aug 2026',
    )
  })
})

// The trail's own mark (#1288): resolved by name from lib/trails.ts, and null
// for every line that registry does not know - null rendered as nothing, never
// a placeholder, the rule the header already keeps for its own trail logo.
describe('the trail mark', () => {
  it('is the Long Path’s on a nearby line NYNJTC names Long Path', () => {
    const detail = buildLineDetail(
      {
        id: 'nynjtc_long_path:12',
        source: 'nynjtc_long_path',
        name: 'Long Path',
        blazeColor: 'Aqua',
      },
      {},
      [],
    )
    expect(detail.trailMark).toBe(TRAILS.LP.logo)
    expect(detail.name).toBe('Long Path')
  })

  it('is absent on a Highlands Trail line, whose sheet names it "Highlands Trail" as the badge does (#2104)', () => {
    // NYNJTC's feed publishes "Highlands" (production release 2026-10-17-2,
    // read 2026-12-12); the sheet and the badge both print the steward's own
    // "Highlands Trail" through lib/trails.ts's displayTrailName. No mark is
    // cleared to ship, so none is drawn - null, never a stand-in.
    const detail = buildLineDetail(
      {
        id: 'nynjtc_highlands_trail:324',
        source: 'nynjtc_highlands_trail',
        name: 'Highlands',
        blazeColor: 'Unknown',
      },
      {},
      [],
    )
    expect(detail.trailMark).toBeNull()
    expect(detail.name).toBe('Highlands Trail')
    expect(detail.heading).toBe('Blaze not recorded · Highlands Trail')
  })

  it('is the A.T.’s on the through-route, whose heading is the trail', () => {
    const detail = buildLineDetail(
      { id: 'centerline:chain:0', source: 'centerline', name: null, blazeColor: 'White' },
      {},
      [],
    )
    expect(detail.trailMark).toBe(TRAILS.AT.logo)
    expect(detail.name).toBeNull()
  })

  it('is null for a trail the registry does not know, and for a spur', () => {
    expect(buildLineDetail(NEARBY_LINE, {}, []).trailMark).toBeNull()
    expect(buildLineDetail(SPUR_LINE, spur(), [ROCKY_RUN]).trailMark).toBeNull()
  })
})

describe('two trails on one treadway (#1384)', () => {
  it('says which other trail shares the stretch, in the map’s own voice', () => {
    const detail = buildLineDetail(
      {
        id: 'oprhp:rd~shared~centerline:9~0',
        source: 'oprhp_trails',
        name: 'Ramapo-Dunderberg',
        blazeColor: 'Red',
        sharedWith: 'Appalachian National Scenic Trail',
      },
      {},
      [],
    )

    // The A.T. by the name this build calls it, not the published one.
    expect(detail.sharedLine).toBe('Shares this stretch with the Appalachian Trail.')
  })

  it('names a park trail with "the" and leaves an article it already has alone', () => {
    const at = buildLineDetail(
      {
        id: 'centerline:9~shared~oprhp:rd~0',
        source: 'centerline',
        name: 'Appalachian National Scenic Trail',
        blazeColor: 'White',
        sharedWith: 'Ramapo-Dunderberg',
      },
      {},
      [],
    )
    expect(at.sharedLine).toBe('Shares this stretch with the Ramapo-Dunderberg.')

    const already = buildLineDetail(
      {
        id: 'x',
        source: 'oprhp_trails',
        name: 'Escarpment Trail',
        blazeColor: 'Blue',
        sharedWith: 'The Long Path',
      },
      {},
      [],
    )
    expect(already.sharedLine).toBe('Shares this stretch with The Long Path.')
  })

  it('says nothing about sharing on a plain line, or on a half whose partner is blank', () => {
    const plain = buildLineDetail(
      {
        id: 'oprhp:1',
        source: 'oprhp_trails',
        name: 'Ramapo-Dunderberg',
        blazeColor: 'Red',
      },
      {},
      [],
    )
    expect(plain.sharedLine).toBeNull()

    const blank = buildLineDetail(
      {
        id: 'oprhp:1',
        source: 'oprhp_trails',
        name: 'Ramapo-Dunderberg',
        blazeColor: 'Red',
        sharedWith: '  ',
      },
      {},
      [],
    )
    expect(blank.sharedLine).toBeNull()
  })
})

describe('what the sheet says about climb (#1476)', () => {
  const LINE: TappedLineFacts = {
    id: 'nynjtc:ramapo-dunderberg',
    source: 'nynjtc_trails',
    name: 'Ramapo–Dunderberg',
    blazeColor: 'Red',
    lengthMiles: 19.1,
  }

  function detail(climb: LineClimb, units: 'imperial' | 'metric' = 'imperial') {
    return buildLineDetail(
      LINE,
      {},
      [],
      units,
      'Appalachian Trail',
      STANDARD_PACE,
      {},
      climb,
    )
  }

  it('shows an unverified climb with the extent it was summed over (#1516)', () => {
    // The figure is not withheld - it is real for the distance it covers, and
    // dropping it would lose the climb on every line published before the
    // exporter carried a length. What changes is the sentence under it: a
    // scope, not a hedge. "Measured" is the word this phone has not earned
    // when it cannot tell whether it holds the whole trail.
    const { climbLine, climbNote } = detail({
      kind: 'unverified',
      gainFt: 1100,
      lossFt: 900,
      miles: 3.4,
    })

    expect(climbLine).toBe('+1,100 ft / −900 ft')
    expect(climbNote).toBe(
      'Climb over the 3.4 mi of this trail on this phone, which may not be all of it.',
    )
    // The estimate disclosure belongs to `measured` alone; two sentences
    // about the same number is how a hiker stops reading either.
    expect(climbNote).not.toContain('expect other sources to differ')
  })

  it('prints gain and loss in DayHikeCard’s own vocabulary', () => {
    // One fact, two screens, one way of writing it: a hiker meeting +4,900 ft
    // on the card and something else here would have to translate.
    const { climbLine } = detail({
      kind: 'measured',
      gainFt: 4900,
      lossFt: 4870,
      miles: 19.1,
    })

    expect(climbLine).toBe('+4,900 ft / −4,870 ft')
  })

  it('never prints a figure without the sentence saying it is an estimate', () => {
    // The maintainer's decision of 2026-08-25: ship the figure AND frame it.
    // The pipeline's own check reads +18.8% against a maintaining club on
    // rolling ground, and the junction chopping pulls the other way; nobody
    // has measured the net.
    const { climbNote } = detail({
      kind: 'measured',
      gainFt: 4900,
      lossFt: 4870,
      miles: 19.1,
    })

    expect(climbNote).toMatch(/estimate/)
  })

  it('follows the hiker’s units', () => {
    const { climbLine } = detail(
      { kind: 'measured', gainFt: 4900, lossFt: 4870, miles: 19.1 },
      'metric',
    )

    expect(climbLine).toBe('+1,494 m / −1,484 m')
  })

  it('refuses a total over a DEM hole, and says how much of the trail it is', () => {
    const { climbLine, climbNote } = detail({
      kind: 'unmeasured',
      measuredMiles: 17.1,
      unmeasuredMiles: 2,
    })

    expect(climbLine).toBeNull()
    expect(climbNote).toBe(
      'Climb is not measured on 2.0 mi of this trail, so no total is shown.',
    )
  })

  it('points a partly-downloaded line at the download rather than at the data', () => {
    // The one absence a hiker can act on, and it must not be worded like the
    // one they cannot.
    const { climbLine, climbNote } = detail({
      kind: 'partial',
      heldMiles: 4.2,
      publishedMiles: 19.1,
    })

    expect(climbLine).toBeNull()
    expect(climbNote).toBe(
      'Only 4.2 mi of this trail is downloaded, so its climb would be low.',
    )
  })

  it('says nothing at all where there are no figures on this phone', () => {
    // A permanent "climb unknown" on every line is the caveat-on-every-line
    // that buries the two a hiker's safety turns on.
    const { climbLine, climbNote } = detail({ kind: 'none' })

    expect(climbLine).toBeNull()
    expect(climbNote).toBeNull()
  })

  it('renders exactly as it always did for a caller that passes no climb', () => {
    const before = buildLineDetail(LINE, {}, [])

    expect(before.climbLine).toBeNull()
    expect(before.climbNote).toBeNull()
  })
})

describe('the paper map (#1574)', () => {
  const LINE = {
    lead: 'This spot is on sheet 119 of the New York-New Jersey Trail Conference’s',
    title: 'Harriman-Bear Mountain Trails Map',
    url: 'https://store.nynjtc.org/products/harriman-bear-mountain-trails-map?utm_source=ourhike',
  }

  it('carries each resolved line through untouched - lead, product title and store url', () => {
    const detail = buildLineDetail(
      SPUR_LINE,
      spur(),
      [ROCKY_RUN],
      'imperial',
      'Appalachian Trail',
      STANDARD_PACE,
      {},
      { kind: 'none' },
      [LINE],
    )

    expect(detail.paperMaps).toEqual([LINE])
  })

  it('carries no paper map by default, as every caller written before it', () => {
    expect(buildLineDetail(SPUR_LINE, spur(), [ROCKY_RUN]).paperMaps).toEqual([])
  })
})
