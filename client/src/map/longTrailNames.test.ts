import { describe, it, expect } from 'vitest'
import {
  longTrailDisplayName,
  longTrailForLine,
  longTrailForName,
  longTrailHasMarker,
  neverShout,
  LONG_TRAIL_NAME_COUNT,
} from './longTrailNames'
import {
  badgeMarkImageId,
  BADGE_MARK_BY_SOURCE,
  BADGE_SOURCES,
  stewardMarkImageId,
} from './trailBadges'

// Which published line name is which long trail (#1543), and the two defects
// the table caught in the badge's own mark resolver.

describe('longTrailForName', () => {
  it('holds all 142 measured spellings and the 10 trail names they lack, so a dropped row goes red here', () => {
    // 33 until #1776, which added 94 usfs_trails spellings. The jump is one
    // trail's doing more than the other three's together: USFS publishes the
    // Pacific Crest Trail under 81 names - PCNST, PCT: MT HOOD, PCT SECTION
    // 2 through 38 and the rest - and the pipeline now folds them into one
    // identity before it decides what is a through route, so a spelling
    // missing from this table is a stretch of trail drawn as anonymous haze
    // rather than only a badge that does not draw.
    //
    // Then 15 more: the Florida, Ice Age and Mountains-to-Sea sections and the
    // Bartram and Benton MacKaye ranger-district spellings (2026-09-30). And
    // 10 rows' own trail names, which the sketch writes on a through route
    // and which no spelling of theirs equalled - "Benton MacKaye Trail",
    // "Pinhoti Trail" (the header above has the measurement).
    expect(LONG_TRAIL_NAME_COUNT).toBe(152)
  })

  it("resolves the trail name the sketch writes, not only the publisher's spelling", () => {
    // pipeline/export_nearby_trails.py names a through route by its row's
    // `trail`. UA release 2026-09-30-3 shipped these three that way, and none
    // of them resolved before.
    expect(longTrailForName('Benton MacKaye Trail')).toBe('bmt')
    expect(longTrailForName('Maah Daah Hey Trail')).toBe('mdh')
    expect(longTrailForName('Pinhoti Trail')).toBe('pinhoti')
    expect(longTrailForName('Mountains-to-Sea Trail')).toBe('mst')
  })

  it('resolves the Forest Service shout-case a hiker never sees', () => {
    // USFS publishes in capitals and the steward writes it in title case.
    // The whole point of the table is that both are the one trail.
    expect(longTrailForName('SHELTOWEE TRACE')).toBe('sheltowee')
    expect(longTrailForName('Sheltowee Trace')).toBe('sheltowee')
    expect(longTrailForName('OZARK HIGHLANDS TRAIL')).toBe('oht')
    expect(longTrailForName('MAAH DAAH HEY')).toBe('mdh')
  })

  it('resolves a trail its steward and the Forest Service name differently', () => {
    // The association calls it the Ouachita Trail; USFS calls it by its
    // National Recreation Trail designation. One trail, two spellings - and
    // since #1776 both resolve, because the sketch writes the row's own name
    // on a through route (the case below).
    expect(longTrailForName('OUACHITA NRT')).toBe('ouachita')
    expect(longTrailForName('Ouachita Trail')).toBe('ouachita')
  })

  it('folds five spellings of the Continental Divide onto one trail', () => {
    for (const spelling of [
      'CONTINENTAL DIVIDE',
      'CONTINENTAL DIVIDE NST',
      'CONTINENTAL DIVIDE TRAIL',
      'CONTINENTAL DIVIDE NAT SCENIC',
      'CONTINENTAL DIVIDE NATION SCEN',
    ]) {
      expect(longTrailForName(spelling)).toBe('cdt')
    }
  })

  it('resolves one trail three organizations each publish', () => {
    // The Finger Lakes Trail arrives from USFS, NY State Parks and NY DEC.
    for (const spelling of [
      'FINGER LAKES',
      'Finger Lakes Trail',
      '7 - Finger Lakes Trail',
    ]) {
      expect(longTrailForName(spelling)).toBe('flt')
    }
  })

  it('resolves the section spellings of the Florida, Ice Age and Mountains-to-Sea trails', () => {
    // The Forest Service publishes these three only as designation plus
    // section - "FNST - OSCEOLA SECTION", "ICE AGE NST-B", and "MST - PISGAH
    // RD", where RD is a ranger district - so no spelling is the bare trail
    // name and the name probe never found them. Added on the maintainer's
    // instruction, 2026-09-30.
    expect(longTrailForName('FNST - OSCEOLA SECTION')).toBe('fnst')
    expect(longTrailForName('FNST - APALACH SECTION')).toBe('fnst')
    expect(longTrailForName('ICE AGE NST-A')).toBe('iat')
    expect(longTrailForName('ICE AGE NST-C')).toBe('iat')
    expect(longTrailForName('MST - GRANDFATHER RD')).toBe('mst')
    expect(longTrailForName('MST - NANTAHALA RD')).toBe('mst')
  })

  it('resolves the Bartram and Benton MacKaye ranger-district spellings', () => {
    // Added on the maintainer's poll, 2026-09-30: 73 miles of the Bartram
    // Trail and 31 of the Benton MacKaye in North Carolina's Nantahala
    // National Forest, which had drawn as anonymous lines because the table
    // read RD as a road.
    expect(longTrailForName('BARTRAM NRT - NANTAHALA RD')).toBe('bartram')
    expect(longTrailForName('BARTRAM NRT - CHEOAH RD')).toBe('bartram')
    expect(longTrailForName('BENTON MACKAYE -CHEOAH RD')).toBe('bmt')
  })

  it('leaves a spur, a connector, a loop and an unreviewed section as ordinary lines', () => {
    // Exact after folding, never a prefix. Every one of these is published
    // by a layer this app draws, and none of them is in the reviewed join:
    // the first six are not the trail, and the last is a section of it
    // nobody has reviewed as a row. "BARTRAM NRT - CHEOAH RD" was listed here
    // as a road section until 2026-09-30; RD is a ranger district, and it is
    // a reviewed spelling now (the next case).
    for (const notATrail of [
      'Northville-Placid Trail Spur',
      'Finger Lakes Trail Spur',
      'SHELTOWEE CONNECTOR',
      'FNST - WESTERN CONNECTOR',
      'FNST - CAMEL LAKE SPUR',
      'ICE AGE LOOP',
      'ARIZONA TRAIL CANELO HILLS',
    ]) {
      expect(longTrailForName(notATrail)).toBeNull()
    }
  })

  it('refuses the sixteen look-alikes the geographic check rejected', () => {
    // Each of these is a real line in a layer this app draws, whose name
    // matches a long trail and whose location says it is a different trail:
    // a NY State Parks "Long Trail" 200 miles from Vermont, a "PALMETTO" in
    // California, a "CUMBERLAND" in Colorado, an "Ice Age Trail" in New
    // Jersey. The evidence is in
    // pipeline/reference/trail_name_aliases.json's `rejected` block.
    //
    // SIXTEEN UNTIL #1776, WHICH RESOLVED ONE RATHER THAN OVERTURNING IT.
    // 'CDNST - COLORADO' was refused as a COLORADO TRAIL candidate, and the
    // rejection said why: it is the Continental Divide trail in Colorado.
    // That is now where it is listed, so it resolves to `cdt` here and no
    // longer belongs in a list of things that resolve to nothing. Bare
    // 'COLORADO' stays, still unresolved and still refused. New Jersey's
    // 'Ice Age Trail' joined the list on 2026-09-30, so it is sixteen again.
    for (const lookAlike of [
      'Long Trail',
      'LONG',
      'PALMETTO',
      'CUMBERLAND',
      'BUCKEYE',
      'FOOTHILLS',
      'CATAMOUNT',
      'BAKER',
      'HOT SPRINGS',
      'SUPERIOR',
      'BACKBONE',
      'BLACK CANYON',
      'LONE STAR',
      'COLORADO',
      'JOHN MUIR NATIONAL RECREATION',
    ]) {
      expect(longTrailForName(lookAlike)).toBeNull()
    }
    // New Jersey's "Ice Age Trail" is the sixteenth, and the one a name
    // cannot refuse: it is spelled exactly as the `iat` row's own name, which
    // the table holds for the sketch. What refuses it is the box. Measured
    // 2026-09-30 at lon -74.66, lat 40.90, fifteen degrees east of the
    // Wisconsin segments.
    expect(longTrailForName('Ice Age Trail')).toBe('iat')
    expect(longTrailForLine('Ice Age Trail', [-74.66, 40.9])).toBeNull()
    // The one that moved, asserted rather than merely absent from the list
    // above - a name dropped from a refusal list and nowhere else is a name
    // nothing checks.
    expect(longTrailForName('CDNST - COLORADO')).toBe('cdt')
  })

  it('trims and folds, because a published name carries whatever it carries', () => {
    expect(longTrailForName('  sheltowee trace  ')).toBe('sheltowee')
    expect(longTrailForName('')).toBeNull()
  })
})

describe('longTrailForLine', () => {
  // #1781. The same spelling can be two trails: USFS "BARTRAM" is the
  // Georgia-North Carolina Bartram Trail and Tuskegee National Forest's own
  // trail in Alabama. The badge asks this, not longTrailForName.

  it("refuses a name outside its trail's box", () => {
    // usfs_trails:8251537's first vertex, lon -85.65, lat 32.45, measured
    // 2026-09-30.
    expect(longTrailForLine('BARTRAM', [-85.65, 32.45])).toBeNull()
  })

  it('accepts the same name inside the box', () => {
    expect(longTrailForLine('BARTRAM', [-83.37, 34.86])).toBe('bartram')
    expect(longTrailForLine('BARTRAM NRT - NANTAHALA RD', [-83.5, 35.1])).toBe('bartram')
  })

  it('answers null with no vertex to check, rather than trusting the name', () => {
    expect(longTrailForLine('BARTRAM', undefined)).toBeNull()
  })

  it('answers null for a name the table does not hold, wherever it is', () => {
    expect(longTrailForLine('SOME CREEK', [-83.37, 34.86])).toBeNull()
  })
})

describe('badgeMarkImageId', () => {
  it('prefers the registry mark, so one trail never draws two different files', () => {
    // `centerline` is the A.T. and carries the marker the repo owner
    // supplied. A USFS segment spelled "APPALACHIAN TRAIL" resolves to the
    // same trail, and both must draw that one mark.
    const fromSource = badgeMarkImageId('centerline', null)
    expect(fromSource).not.toBeNull()
    expect(badgeMarkImageId('centerline', 'at')).toBe(fromSource)
  })

  it('draws a steward marker for a long trail the registry does not know', () => {
    expect(badgeMarkImageId('usfs_trails', 'sheltowee')).toBe(
      stewardMarkImageId('sheltowee'),
    )
  })

  it('draws NOTHING for a badged trail whose steward published no marker', () => {
    // THE DEFECT THIS TEST EXISTS FOR. The first version minted
    // `trail-mark-steward-<slug>` for any badged trail, so the Great Western
    // Trail asked the sprite for an image nothing registers. The slot still
    // looked right - an unavailable image is dropped - but the feature
    // claimed a mark, which frees the placer to fall back to the bare-mark
    // form, whose entire content is that missing image. A badge that draws
    // nothing at all, and only on a crowded map.
    expect(longTrailForName('GREAT WESTERN TRAIL')).toBe('gwt')
    expect(longTrailHasMarker('gwt')).toBe(false)
    expect(badgeMarkImageId('usfs_trails', 'gwt')).toBeNull()
  })

  it('treats a missing field as no marker rather than building an id from it', () => {
    // The other half of the same defect: `longTrail === null` let `undefined`
    // through and produced `trail-mark-steward-undefined`.
    expect(badgeMarkImageId('usfs_trails', undefined)).toBeNull()
    expect(badgeMarkImageId('usfs_trails', null)).toBeNull()
    expect(badgeMarkImageId('usfs_trails', '')).toBeNull()
  })

  it('still answers nothing for an ordinary line, which is most of the map', () => {
    expect(
      badgeMarkImageId('usfs_trails', longTrailForName('SHELTOWEE CONNECTOR')),
    ).toBeNull()
    expect(badgeMarkImageId('dec_hiking_trails', null)).toBeNull()
  })

  it('keeps the A.T. and the Long Path drawing their BADGE_MARK_BY_SOURCE marks exactly as before', () => {
    // Every source with a BADGE_MARK_BY_SOURCE row, not every BADGE_SOURCES
    // entry: since #2104 the third entry, nynjtc_highlands_trail, has no
    // row and must not gain a mark here (the next case).
    const marked = Object.keys(BADGE_MARK_BY_SOURCE)
    expect(marked).toEqual(['centerline', 'nynjtc_long_path'])
    for (const source of marked) {
      expect(BADGE_SOURCES).toContain(source)
      expect(badgeMarkImageId(source, null)).not.toBeNull()
    }
  })

  it('draws no mark for nynjtc_highlands_trail, the one BADGE_SOURCES entry with none (#2104)', () => {
    // No Highlands Trail mark is cleared to ship, and "Highlands" is not a
    // longTrailNames spelling either, so neither road to a mark answers -
    // the badge is the plate and the name.
    expect(BADGE_SOURCES).toContain('nynjtc_highlands_trail')
    expect(longTrailForName('Highlands')).toBeNull()
    expect(badgeMarkImageId('nynjtc_highlands_trail', null)).toBeNull()
    expect(
      badgeMarkImageId('nynjtc_highlands_trail', longTrailForName('Highlands')),
    ).toBeNull()
  })
})

describe('what a badge prints', () => {
  // The Monadnock-Sunapee Greenway was here until 2026-09-30 and is not now:
  // the maintainer removed NH GRANIT outright (#1711) and the greenway was
  // reaching the map through it. Its row moved to `_removed` in
  // trail_name_aliases.json with the reason - the match was right, the layer
  // went.
  // The maintainer, on seeing the first frame: "Always proper case, not alll
  // caps". USFS publishes a GIS table's spelling and a hiker reads a trail's
  // name.

  it('gives every badged trail a name with no shouting in it', () => {
    // The guarantee, checked across the whole table rather than on the five
    // examples that prompted it.
    for (const slug of [
      'at',
      'pct',
      'cdt',
      'nct',
      'azt',
      'flt',
      'sht',
      'oht',
      'ouachita',
      'sheltowee',
      'pinhoti',
      'bmt',
      'bartram',
      'mdh',
      'tahoe-rim',
      'gwt',
      'bst',
      'jmt',
      'npt',
      'fnst',
      'iat',
      'mst',
    ]) {
      const printed = longTrailDisplayName(slug)
      expect(printed).not.toBeNull()
      expect(printed).not.toBe((printed as string).toUpperCase())
    }
  })

  it('keeps the capital letters a mechanical title case would lose', () => {
    // Why the curated name beats `neverShout`: it comes from the steward.
    expect(longTrailDisplayName('bmt')).toBe('Benton MacKaye Trail')
    expect(longTrailDisplayName('pinhoti')).toBe('Pinhoti Trail')
    expect(longTrailDisplayName('nct')).toBe('North Country Trail')
  })

  it('never shouts even for a name no curated spelling covers', () => {
    // The last resort, for a trail badged before it is catalogued.
    expect(neverShout('SOME NEW TRAIL')).toBe('Some New Trail')
    expect(neverShout('PINHOTI NRT')).toBe('Pinhoti Nrt')
  })

  it('leaves a considered spelling alone, because lower case means somebody chose it', () => {
    for (const name of [
      'Long Path',
      'Northville-Placid Trail',
      'Benton MacKaye Trail',
      "Devil's Path",
    ]) {
      expect(neverShout(name)).toBe(name)
    }
  })
})

describe('neverShout on names it must not mangle', () => {
  it('keeps a possessive inside its own word', () => {
    // The first version split on the apostrophe because it matched [A-Za-z]+,
    // so "DEVIL'S PATH" came back "Devil'S Path" - a name nobody writes, on a
    // real Catskills trail. trailsInView.ts runs every named line through this,
    // so it is not confined to badged trails.
    expect(neverShout("DEVIL'S PATH")).toBe("Devil's Path")
    expect(neverShout("MARY'S ROCK")).toBe("Mary's Rock")
  })

  it('folds accented capitals instead of skipping them', () => {
    // [A-Za-z]+ did not match N-tilde or E-acute, so the letter stayed upper
    // and the fold restarted after it. The Forest Service's Southwestern
    // Region publishes plenty of both.
    expect(neverShout('CAÑON DEL AGUA')).toBe(
      'Cañon del agua'.replace('del agua', 'Del Agua'),
    )
    expect(neverShout('LA CIÉNEGA')).toBe('La Ciénega')
  })

  it('still leaves a considered spelling alone', () => {
    // The guard is any lower-case letter, and it has to see a lower-case
    // accented letter as lower-case too.
    expect(neverShout('Northville-Placid Trail')).toBe('Northville-Placid Trail')
    expect(neverShout('Cañon del Agua')).toBe('Cañon del Agua')
  })
})
