# Pula 2026

A single-page comparison of the Airbnb apartments shortlisted for **Pula, Croatia —
17–24 September 2026** (7 nights, 2 adults).

Same shape as [italy-2026](https://github.com/perfectlounge/italy-2026): a static
`index.html` that reads `data.json`, with no build step and no dependencies beyond
Leaflet from a CDN. The difference is that the data here is scraped rather than
hand-written, so it can be refreshed as prices move.

## What's on the page

- **Free-cancellation banner** — every apartment's free-cancellation deadline up front,
  latest first, with how many days before check-in that falls. Repeated as a green bar on
  each card and as a sortable column in the table.
- **September weather** — 10-year average for the same calendar days from the Open-Meteo
  archive. The trip is too far out for a real forecast, and the page says so.
- **Map** — numbered pins for the apartments (cheapest first), emoji pins for the Arena,
  the old town, the two main beaches, the airport and the Brijuni ferry.
- **Sortable comparison table** — price, €/night, rating, reviews, kitchen tier, A/C,
  parking, distance to the Arena, free-cancellation date.
- **Per-apartment cards** — sleeping arrangement, amenities, straight-line distances,
  Airbnb highlights, house rules, a derived "watch out for" list, category ratings and
  host details.
- **Takeaways** — computed from the data rather than written by hand, so they can't drift
  out of sync when the data is refreshed.

## Viewing it

The page fetches `data.json`, which browsers block over `file://`. Serve the folder:

```sh
python3 -m http.server 8000
# then open http://localhost:8000
```

On GitHub Pages it works as-is.

## Refreshing the data

`listings.json` is the only thing you edit by hand — the trip dates, the room IDs and
their short names, and the landmarks used for distances. Then:

```sh
python3 tools/fetch_listings.py                 # 1. listing details  -> raw/full-*.json
node    tools/fetch_prices.mjs                  # 2. live prices      -> raw/price-*.json
python3 tools/build_data.py                     # 3. combine          -> data.json
```

Step 1 needs nothing but Python's standard library. Step 2 needs
[Playwright](https://playwright.dev/) and a Chromium build; if it can't find the browser,
point it at one:

```sh
PW_CHROME=~/.cache/ms-playwright/chromium-1212/chrome-linux64/chrome node tools/fetch_prices.mjs
```

### Why two fetch steps

Airbnb server-renders a trimmed payload — most sections come back as empty stubs because
the page's own request sets its `includeGp*Fragment` flags to false. `fetch_listings.py`
reads those request variables out of the page, flips every flag on and replays the query,
which returns amenities, location, host, reviews and policies.

Prices are the exception: an anonymous request always returns a null
`structuredDisplayPrice`, no matter what dates you pass. Those only materialise for a
session that actually loads the page, so `fetch_prices.mjs` drives headless Chromium and
captures the response.

`raw/` is scraped output and is gitignored; the committed `data.json` is the artefact.

## Files

| Path | What it is |
|---|---|
| `index.html` | The whole page — markup, styles and rendering |
| `data.json` | Generated; the only thing the page reads |
| `listings.json` | Hand-edited input: trip, room IDs, landmarks |
| `sources.md` | The original Airbnb URLs, with their search parameters |
| `tools/` | The three-step refresh pipeline |

## Caveats

- Distances are straight-line, not walking distance.
- Prices were correct on the date in the page footer. Airbnb moves them.
- The search that produced this shortlist filtered for wifi, air conditioning and free
  parking — but only one of the six actually lists free parking on site, so verify
  anything that matters to you on the listing itself.
