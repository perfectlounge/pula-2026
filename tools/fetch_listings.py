#!/usr/bin/env python3
"""Step 1 — pull each Airbnb listing's full PDP section payload into raw/.

Airbnb server-renders a trimmed payload (most sections arrive as empty stubs because
the SSR request sets the `includeGp*Fragment` flags to false). We read that request's
own variables out of the page, flip every include flag on, and replay it against the
public GraphQL endpoint to get amenities, location, host, reviews and policies.

Prices are NOT available this way — anonymous requests come back with a null
structuredDisplayPrice. Those come from fetch_prices.mjs, which drives a real browser.

Usage: python3 tools/fetch_listings.py
"""
import json, os, re, sys, time, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'raw')
CFG = json.load(open(os.path.join(ROOT, 'listings.json'), encoding='utf-8'))

UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/140.0.0.0 Safari/537.36')
API_KEY = 'd306zoyjsyarp7ifhu67rjxn52tv0t20'   # Airbnb's public web key, embedded in every page
PDP_BUNDLE = re.compile(r'src="(https://[^"]+PdpPlatformRoute[^"]+\.js)"')


def get(url, headers=None):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9',
                                               **(headers or {})})
    return urllib.request.urlopen(req, timeout=60).read().decode('utf-8', 'ignore')


def listing_url(room_id):
    t = CFG['trip']
    return (f"https://www.airbnb.com/rooms/{room_id}?adults={t['adults']}"
            f"&check_in={t['checkIn']}&check_out={t['checkOut']}")


def query_hash(html):
    """The StaysPdpSections persisted-query id lives in the PDP route bundle and rotates."""
    m = PDP_BUNDLE.search(html)
    if not m:
        raise RuntimeError('PdpPlatformRoute bundle not found in page')
    js = get(m.group(1))
    m = re.search(r"name:'StaysPdpSections',type:'query',operationId:'([a-f0-9]{64})'", js)
    if not m:
        raise RuntimeError('StaysPdpSections operationId not found in bundle')
    return m.group(1)


def main():
    os.makedirs(RAW, exist_ok=True)
    cached_hash = None

    for room in CFG['rooms']:
        rid = room['roomId']
        html = get(listing_url(rid))

        m = re.search(r'<script id="data-deferred-state-0"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            print(f'{rid}: no deferred state (blocked?)', file=sys.stderr)
            continue
        deferred = json.loads(m.group(1))
        variables = json.loads(deferred['niobeClientData'][0][0].split(':', 1)[1])

        # ask for every section, not just the ones the SSR needed
        for k, v in list(variables.items()):
            if k.startswith('include') and isinstance(v, bool):
                variables[k] = True

        cached_hash = cached_hash or query_hash(html)
        qs = urllib.parse.urlencode({
            'operationName': 'StaysPdpSections',
            'locale': 'en',
            'currency': 'EUR',
            'variables': json.dumps(variables, separators=(',', ':')),
            'extensions': json.dumps(
                {'persistedQuery': {'version': 1, 'sha256Hash': cached_hash}}, separators=(',', ':')),
        })
        body = get(f'https://www.airbnb.com/api/v3/StaysPdpSections/{cached_hash}?{qs}',
                   {'X-Airbnb-API-Key': API_KEY, 'Accept': '*/*'})
        if '"errors"' in body[:80]:
            print(f'{rid}: GraphQL error — {body[:200]}', file=sys.stderr)
            continue

        with open(os.path.join(RAW, f'full-{rid}.json'), 'w', encoding='utf-8') as fh:
            fh.write(body)
        print(f'{rid}: {len(body):,} bytes')
        time.sleep(1.5)


if __name__ == '__main__':
    main()
