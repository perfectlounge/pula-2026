#!/usr/bin/env python3
"""Step 3 — turn everything in raw/ into the data.json the page reads.

Usage: python3 tools/build_data.py
"""
import datetime, json, math, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'raw')
CFG = json.load(open(os.path.join(ROOT, 'listings.json'), encoding='utf-8'))
TRIP = CFG['trip']

CHECK_IN, CHECK_OUT = TRIP['checkIn'], TRIP['checkOut']
NIGHTS = (datetime.date.fromisoformat(CHECK_OUT) - datetime.date.fromisoformat(CHECK_IN)).days
ADULTS = TRIP['adults']
YEAR = int(CHECK_IN[:4])
SHORT = {r['roomId']: r['shortName'] for r in CFG['rooms']}
ROOMS = {r['roomId']: r for r in CFG['rooms']}

MONTHS = {m: i + 1 for i, m in enumerate(
    ['January', 'February', 'March', 'April', 'May', 'June', 'July',
     'August', 'September', 'October', 'November', 'December'])}

# Amenity flags we care about, matched case-insensitively against amenity titles.
WANTED = [
    ('ac',          [r'air condition', r'^ac\b', r'\bac -']),
    ('wifi',        [r'^wifi', r'^fast wifi']),
    ('freeParking', [r'^free .*parking', r'free residential garage']),
    ('paidParking', [r'paid parking']),
    ('washer',      [r'^washer', r'washing machine']),
    ('dryer',       [r'^dryer']),
    ('dishwasher',  [r'^dishwasher']),
    ('tv',          [r'^tv', r'^hdtv']),
    ('pool',        [r'\bpool\b']),
    ('seaView',     [r'sea view', r'ocean view', r'harbou?r view', r'beach view']),
    ('balcony',     [r'balcony', r'patio', r'terrace']),
    ('elevator',    [r'^elevator']),
    ('workspace',   [r'dedicated workspace']),
    ('selfCheckin', [r'self check-in']),
]

# What to surface on a card, in display order.
PICK = [
    ('ac', 'Air conditioning'), ('wifi', 'Wifi'), ('washer', 'Washer'),
    ('dishwasher', 'Dishwasher'), ('tv', 'TV'), ('balcony', 'Balcony / terrace'),
    ('seaView', 'Sea view'), ('elevator', 'Elevator'), ('workspace', 'Workspace'),
    ('selfCheckin', 'Self check-in'),
]

EXTRA_GROUPS = ('Scenic views', 'Location features', 'Parking and facilities', 'Family')


def haversine(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def load_sections(room_id):
    path = os.path.join(RAW, f'full-{room_id}.json')
    if not os.path.exists(path):
        raise SystemExit(f'missing {path} — run tools/fetch_listings.py first')
    data = json.load(open(path, encoding='utf-8'))
    node = data['data']['presentation']['stayProductDetailPage']['sections']
    return {s.get('sectionId'): (s.get('section') or {}) for s in node['sections']}, node['metadata']


def structured_price(room_id):
    """Dig structuredDisplayPrice out of the browser-captured GraphQL responses."""
    path = os.path.join(RAW, f'price-{room_id}.json')
    if not os.path.exists(path):
        return {}

    def walk(o):
        if isinstance(o, dict):
            if o.get('__typename') == 'StructuredDisplayPrice':
                yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    def to_number(s):
        s = re.sub(r'[^\d.,]', '', s or '').replace(',', '')
        return float(s) if s else None

    for capture in json.load(open(path, encoding='utf-8')):
        try:
            payload = json.loads(capture['body'])
        except ValueError:
            continue
        for sdp in walk(payload):
            line = sdp.get('primaryLine') or {}
            total = line.get('discountedPrice') or line.get('price')
            if not total:
                continue
            out = {
                'priceTotal': to_number(total),
                'priceOriginal': to_number(line.get('originalPrice')),
            }
            for group in (sdp.get('explanationData') or {}).get('priceDetails') or []:
                for item in group.get('items') or []:
                    out.setdefault('priceNote', item.get('description'))
            return out
    return {}


def cancellation(room_id, metadata):
    text = name = None
    for policy in (metadata.get('bookingPrefetchData') or {}).get('cancellationPolicies') or []:
        text = policy.get('book_it_module_tooltip') or text
        name = policy.get('localized_cancellation_policy_name') or name

    fallback = os.path.join(RAW, f'text-{room_id}.txt')
    if not text and os.path.exists(fallback):
        m = re.search(r'Free cancellation[^\n]*', open(fallback, encoding='utf-8').read())
        text = m.group(0) if m else None

    deadline = days = None
    if text:
        m = re.search(r'Free cancellation before ([A-Z][a-z]+) (\d{1,2})', text)
        if m:
            deadline = f'{YEAR}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}'
            days = (datetime.date.fromisoformat(CHECK_IN) - datetime.date.fromisoformat(deadline)).days
    return {'freeCancellationUntil': deadline, 'freeCancellationDaysBeforeCheckIn': days,
            'cancellationPolicy': name, 'cancellationText': text}


def bed_counts(share_title):
    """'Rental unit in Pula · ★4.92 · 1 bedroom · 2 beds · 1 bath' -> counts."""
    out = {'bedrooms': None, 'beds': None, 'bathrooms': None}
    if not share_title:
        return out
    m = re.search(r'(\d+(?:\.\d+)?)\s*bedroom', share_title)
    if m:
        out['bedrooms'] = float(m.group(1))
    elif re.search(r'\bstudio\b', share_title, re.I):
        out['bedrooms'] = 0
    m = re.search(r'(\d+(?:\.\d+)?)\s*beds?\b', share_title)
    if m:
        out['beds'] = float(m.group(1))
    m = re.search(r'(\d+(?:\.\d+)?)\s*(?:shared |private )?bath', share_title)
    if m:
        out['bathrooms'] = float(m.group(1))
    elif re.search(r'half-bath', share_title, re.I):
        out['bathrooms'] = 0.5
    return {k: int(v) if isinstance(v, float) and v == int(v) else v for k, v in out.items()}


def kitchen_tier(groups):
    """Airbnb tags only some listings with a literal 'Kitchen' amenity, so infer the tier."""
    items = [i.lower() for g in groups if 'Kitchen' in (g['title'] or '') for i in g['items']]
    if any(i == 'kitchen' for i in items):
        return 'Full kitchen'
    if any('kitchenette' in i for i in items):
        return 'Kitchenette'
    if any('stove' in i or 'oven' in i or 'cooking basics' in i for i in items):
        return 'Cooking facilities'
    return 'No kitchen'


PET_WORDS = re.compile(r'\bpets?\b|\bdogs?\b|\bcats?\b|furry friends|service animal', re.I)


def is_pet_line(*parts):
    """Pets are irrelevant to this trip — keep them out of the rules and highlights."""
    return any(PET_WORDS.search(p) for p in parts if p)


def has_twin_beds(sleeping):
    """True when at least two single beds are listed, False when the layout rules them out,
    None when Airbnb gave no sleeping arrangement at all. We want separate beds, so a lone
    single alongside a queen does not count."""
    if not sleeping:
        return None
    singles = 0
    for entry in sleeping:
        for count, kind in re.findall(r'(\d+)\s+(single|twin|double|queen|king|sofa|bunk)\s+bed', entry.lower()):
            if kind in ('single', 'twin'):
                singles += int(count)
    return singles >= 2


def warnings_for(p, flags, unavailable):
    w = []
    unav = [u.lower() for u in unavailable]
    if not flags['ac']:
        w.append('No air conditioning')
    if not flags['freeParking']:
        w.append('Paid parking off premises' if flags['paidParking'] else 'No parking listed')
    if 'washer' in unav:
        w.append('No washing machine')
    if p['kitchen'] == 'No kitchen':
        w.append('No kitchen — only a mini fridge and kettle')
    if any('Smoking is allowed' in r for r in p['houseRules']):
        w.append('Smoking is allowed in the unit')
    if 'smoke alarm' in unav:
        w.append('No smoke alarm listed')
    if 'carbon monoxide alarm' in unav:
        w.append('No carbon monoxide alarm listed')
    if p['twinBeds'] is False:
        w.append('No twin beds — ' + (p['bedNote'] or ', '.join(p['sleeping']).lower() or 'a shared double instead'))
    elif p['twinBeds'] is None:
        w.append('Bed layout not listed — confirm twin beds with the host')
    if p['reviewCount'] is not None and p['reviewCount'] < 10:
        w.append(f"Only {p['reviewCount']} review" + ('s' if p['reviewCount'] != 1 else ''))
    if 'room in' in (p['propertyType'] or '').lower() or 'Shared' in (p['propertyType'] or ''):
        w.append('Private room, not a whole place')
    return w


def build(room_id):
    by, metadata = load_sections(room_id)
    share = metadata.get('sharingConfig') or {}
    loc = by.get('LOCATION_DEFAULT') or {}
    reviews = by.get('REVIEWS_DEFAULT') or {}
    host = (by.get('MEET_YOUR_HOST') or {}).get('cardData') or {}
    policies = by.get('POLICIES_DEFAULT') or {}

    amen_groups = ((by.get('AMENITIES_DEFAULT') or {}).get('seeAllAmenitiesGroups')
                   or (by.get('AMENITIES_DEFAULT') or {}).get('previewAmenitiesGroups') or [])
    available, unavailable = [], []
    for g in amen_groups:
        for a in g.get('amenities') or []:
            (available if a.get('available') else unavailable).append(a.get('title') or '')
    groups = [{'title': g.get('title'), 'items': [a['title'] for a in g.get('amenities') or [] if a.get('available')]}
              for g in amen_groups]
    groups = [g for g in groups if g['items']]

    lowered = [a.lower() for a in available]
    flags = {key: any(any(re.search(p, t) for p in pats) for t in lowered) for key, pats in WANTED}

    amenities = [label for key, label in PICK if flags.get(key)]
    seen = {a.lower() for a in amenities}
    for g in groups:
        if g['title'] in EXTRA_GROUPS:
            for item in g['items']:
                if item.lower() not in seen:
                    amenities.append(item)
                    seen.add(item.lower())

    lat, lng = loc.get('lat'), loc.get('lng')
    distances = ([{'name': l['name'], 'km': round(haversine(lat, lng, l['lat'], l['lng']), 1)}
                  for l in CFG['landmarks']] if lat and lng else [])
    by_name = {d['name']: d['km'] for d in distances}
    beaches = [d['km'] for d in distances if 'beach' in d['name'].lower()]

    description = re.sub(r'<[^>]+>', ' ',
                         ((by.get('DESCRIPTION_DEFAULT') or {}).get('htmlDescription') or {}).get('htmlText') or '')
    stats = {s.get('type'): s.get('value') for s in host.get('stats') or []}

    p = {
        'roomId': room_id,
        'name': re.sub(r'\s+', ' ', (by.get('TITLE_DEFAULT') or {}).get('title') or share.get('title') or '').strip().strip('"').strip(),
        'shortName': SHORT[room_id],
        'propertyType': share.get('propertyType'),
        'location': (loc.get('subtitle') or '').split(',')[0] or None,
        'region': loc.get('subtitle'),
        'lat': lat, 'lng': lng,
        'url': f'https://www.airbnb.com/rooms/{room_id}?adults={ADULTS}&check_in={CHECK_IN}&check_out={CHECK_OUT}',
        'image': share.get('imageUrl'),
        'images': [i.get('baseUrl') for i in (by.get('HERO_DEFAULT') or {}).get('previewImages') or []][:5],
        'guests': share.get('personCapacity'),
        'rating': reviews.get('overallRating') or share.get('starRating'),
        'reviewCount': reviews.get('overallCount') or share.get('reviewCount'),
        'isGuestFavorite': bool(reviews.get('isGuestFavorite')),
        'categoryRatings': {(c.get('categoryType') or '').lower(): float(c['localizedRating'])
                            for c in reviews.get('ratings') or [] if c.get('localizedRating')},
        'ac': flags['ac'],
        'wifi': flags['wifi'],
        'kitchen': kitchen_tier(groups),
        'parking': 'Free' if flags['freeParking'] else ('Paid (off-site)' if flags['paidParking'] else None),
        'kmToArena': by_name.get('Pula Arena'),
        'kmToBeach': min(beaches) if beaches else None,
        'distances': distances,
        'sleeping': [f"{r.get('title')}: {r.get('subtitle')}"
                     for r in (by.get('SLEEPING_ARRANGEMENT_WITH_IMAGES') or {}).get('arrangementDetails') or []],
        'amenities': amenities[:12],
        'highlights': [{'title': h.get('title'), 'subtitle': h.get('subtitle')}
                       for h in (by.get('HIGHLIGHTS_DEFAULT') or {}).get('highlights') or []
                       if not is_pet_line(h.get('title'), h.get('subtitle'))],
        'houseRules': [i.get('title') for s in policies.get('houseRulesSections') or []
                       for i in s.get('items') or []
                       if i.get('title') and i.get('title') != 'Additional rules'
                       and not is_pet_line(i.get('title'))],
        'host': {
            'name': host.get('name'),
            'isSuperhost': bool(host.get('isSuperhost')),
            'reviews': stats.get('REVIEW_COUNT'),
            'rating': stats.get('RATING') or stats.get('AVERAGE_RATING'),
            'yearsHosting': stats.get('TIME_AS_HOST') or stats.get('YEARS_HOSTING'),
        },
        'description': re.sub(r'\s+', ' ', description).strip()[:600],
    }
    p.update(bed_counts(share.get('title')))
    p.update(structured_price(room_id))
    p.update(cancellation(room_id, metadata))
    if p.get('priceTotal'):
        p['perNight'] = round(p['priceTotal'] / NIGHTS)
    # A hand-checked verdict from the listing photos beats the payload, which omits the
    # sleeping arrangement entirely on some listings.
    room = ROOMS[room_id]
    p['bedNote'] = room.get('bedNote')
    p['twinBeds'] = room.get('twinBeds', has_twin_beds(p['sleeping']))
    p['warnings'] = warnings_for(p, flags, unavailable)
    return p


def takeaways_for(props):
    def ref(p):
        return f"#{p['id']} {p['shortName']}"

    def top(fn, rev=False):
        got = sorted([p for p in props if fn(p) is not None], key=fn, reverse=rev)
        return got[0] if got else None

    PROVEN = 10
    cheapest = top(lambda p: p['priceTotal'])
    best = top(lambda p: p['rating'] if (p['reviewCount'] or 0) >= PROVEN else None, rev=True)
    thin = [p for p in props if p['reviewCount'] is not None and p['reviewCount'] < PROVEN]
    most_reviewed = top(lambda p: p['reviewCount'], rev=True)
    nearest_arena = top(lambda p: p['kmToArena'])
    nearest_beach = top(lambda p: p['kmToBeach'])
    latest = top(lambda p: p['freeCancellationUntil'], rev=True)
    free_park = [p for p in props if p['parking'] == 'Free']
    paid_park = [p for p in props if p['parking'] == 'Paid (off-site)']
    favourites = [p for p in props if p['isGuestFavorite']]
    discounted = [p for p in props if p.get('priceOriginal')]
    twin = [p for p in props if p['twinBeds'] is True]
    no_twin = [p for p in props if p['twinBeds'] is False]
    unknown_beds = [p for p in props if p['twinBeds'] is None]
    priced = [p for p in props if p['priceTotal']]
    spread = max(p['priceTotal'] for p in priced) - min(p['priceTotal'] for p in priced) if priced else 0

    out = []
    if cheapest:
        out.append({'label': 'Cheapest', 'text':
            f"{ref(cheapest)} — €{cheapest['priceTotal']:.0f} total (€{cheapest['perNight']}/night), "
            f"rated {cheapest['rating']} over {cheapest['reviewCount']} reviews"})
    if best:
        note = ''
        if thin:
            note = ' (' + ', '.join(
                f"{ref(p)} shows {p['rating']}/5 but off only {p['reviewCount']} review"
                + ('s' if p['reviewCount'] != 1 else '') for p in thin) + ' — too thin to rank)'
        out.append({'label': 'Highest rated', 'text':
            f"{ref(best)} — {best['rating']}/5 from {best['reviewCount']} reviews, "
            f"€{best['priceTotal']:.0f} total{note}"})
    if most_reviewed:
        out.append({'label': 'Most reviewed', 'text':
            f"{ref(most_reviewed)} — {most_reviewed['reviewCount']} reviews at {most_reviewed['rating']}/5, "
            "the longest track record here"})
    if latest:
        by_date = sorted([p for p in props if p['freeCancellationUntil']],
                         key=lambda p: p['freeCancellationUntil'])
        tied = [p for p in props if p['freeCancellationUntil'] == latest['freeCancellationUntil']]
        out.append({'label': 'Free cancellation', 'text':
            f"All {len(by_date)} are cancellable free of charge, but the deadlines differ: "
            + ', '.join(f"{ref(p)} until {p['freeCancellationUntil'][5:]}" for p in by_date)
            + ' — ' + ', '.join(ref(p) for p in tied)
            + f" leave it latest ({latest['freeCancellationDaysBeforeCheckIn']} day"
            + ('s' if latest['freeCancellationDaysBeforeCheckIn'] != 1 else '') + ' before check-in)'})
    if free_park or paid_park:
        bits = []
        if free_park:
            bits.append(', '.join(ref(p) for p in free_park) + ' has free parking on site')
        if paid_park:
            bits.append(', '.join(ref(p) for p in paid_park) + ' has paid parking off premises')
        none_park = [p for p in props if not p['parking']]
        if none_park:
            bits.append(', '.join(ref(p) for p in none_park) + ' list none at all')
        out.append({'label': 'Parking', 'text': '; '.join(bits) +
            ' — worth checking if you are driving, since the search filter asked for free parking'})
    if nearest_arena:
        furthest = max(p['kmToArena'] for p in props if p['kmToArena'] is not None)
        out.append({'label': 'Closest to the Arena', 'text':
            f"{ref(nearest_arena)} — {nearest_arena['kmToArena']} km straight-line; all of them are within "
            f"{furthest} km, so the old town is walkable from every one"})
    if nearest_beach:
        out.append({'label': 'Closest to a beach', 'text':
            f"{ref(nearest_beach)} — {nearest_beach['kmToBeach']} km to Valkane/Verudela "
            "(straight-line; none are beachfront)"})
    if favourites:
        out.append({'label': 'Guest favourites', 'text':
            ', '.join(ref(p) for p in favourites) + " carry Airbnb's Guest Favourite badge"})
    if priced:
        out.append({'label': 'Price spread', 'text':
            f"€{spread:.0f} between cheapest and dearest for the same {NIGHTS} nights"
            + (' — ' + ', '.join(ref(p) for p in discounted) + ' are currently discounted off their original price'
               if discounted else '')})
    out.append({'label': 'Kitchen', 'text':
        ', '.join(f"{ref(p)}: {p['kitchen'].lower()}" for p in props)
        + f' — matters over {NIGHTS} nights if you plan to cook'})
    if twin or no_twin or unknown_beds:
        bits = []
        if twin:
            bits.append(', '.join(ref(p) for p in twin) + ' list two single beds')
        if no_twin:
            bits.append(', '.join(ref(p) for p in no_twin) + ' do not — the layout is a double or king')
        if unknown_beds:
            bits.append(', '.join(ref(p) for p in unknown_beds) + ' publish no sleeping arrangement, so ask the host')
        out.append({'label': 'Twin beds', 'text': '; '.join(bits)})
    return out


def main():
    props = [build(r['roomId']) for r in CFG['rooms']]
    props.sort(key=lambda p: p['priceTotal'] if p['priceTotal'] else float('inf'))
    for i, p in enumerate(props, 1):
        p['id'] = i

    data = {
        'trip': dict(TRIP, nights=NIGHTS),
        'landmarks': CFG['landmarks'],
        'properties': props,
        'takeaways': takeaways_for(props),
        'scrapedAt': datetime.date.today().isoformat(),
    }
    out = os.path.join(ROOT, 'data.json')
    with open(out, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write('\n')

    print(f'{len(props)} properties -> {os.path.relpath(out, ROOT)}')
    missing = [p['shortName'] for p in props if not p['priceTotal']]
    if missing:
        print('  no price captured for: ' + ', '.join(missing), file=sys.stderr)
    for p in props:
        print(f"  {p['id']}. {p['shortName']:<16} €{p['priceTotal'] or 0:>6.0f}  "
              f"€{p.get('perNight') or 0:>3}/n  {p['rating']}★ / {p['reviewCount']:<4} "
              f"free-cancel {p['freeCancellationUntil']}  parking={p['parking'] or 'none'}")


if __name__ == '__main__':
    main()
