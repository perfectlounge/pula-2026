/**
 * Step 2 — grab the priced booking panel for each listing.
 *
 * Airbnb only prices a stay for a session that actually loads the page, so this drives
 * headless Chromium, opens each listing with the trip dates, and captures the
 * StaysPdpSections response that carries structuredDisplayPrice. The rendered text is
 * saved too, as a fallback source for the free-cancellation line.
 *
 *   node tools/fetch_prices.mjs
 *
 * Needs `playwright` plus a Chromium build. If Playwright can't find its browser, point
 * PW_CHROME at one, e.g.
 *   PW_CHROME=~/.cache/ms-playwright/chromium-1212/chrome-linux64/chrome node tools/fetch_prices.mjs
 */
import { chromium } from 'playwright';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const RAW = path.join(ROOT, 'raw');
const cfg = JSON.parse(fs.readFileSync(path.join(ROOT, 'listings.json'), 'utf8'));
const { checkIn, checkOut, adults } = cfg.trip;

fs.mkdirSync(RAW, { recursive: true });

const launchOpts = {
  headless: process.env.HEADFUL !== '1',
  args: ['--disable-blink-features=AutomationControlled'],
};
if (process.env.PW_CHROME) launchOpts.executablePath = process.env.PW_CHROME;

const browser = await chromium.launch(launchOpts);
const ctx = await browser.newContext({
  locale: 'en-US',
  timezoneId: 'Europe/Zagreb',
  viewport: { width: 1400, height: 1000 },
  userAgent:
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
});
await ctx.addInitScript(() => {
  Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
});

for (const { roomId } of cfg.rooms) {
  const page = await ctx.newPage();
  const captured = [];

  page.on('response', async (res) => {
    if (!res.url().includes('/api/v3/')) return;
    try {
      const body = await res.text();
      if (body.includes('structuredDisplayPrice')) {
        captured.push({ url: res.url().split('?')[0], body });
      }
    } catch {
      /* response body already discarded — ignore */
    }
  });

  const url =
    `https://www.airbnb.com/rooms/${roomId}?adults=${adults}` +
    `&check_in=${checkIn}&check_out=${checkOut}&currency=EUR`;

  try {
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(9000);
    await page.evaluate(() => window.scrollBy(0, 1200));
    await page.waitForTimeout(4000);
  } catch (e) {
    console.error(`${roomId}: navigation problem — ${e.message}`);
  }

  const text = await page.evaluate(() => document.body.innerText).catch(() => '');
  fs.writeFileSync(path.join(RAW, `text-${roomId}.txt`), text);
  fs.writeFileSync(path.join(RAW, `price-${roomId}.json`), JSON.stringify(captured, null, 1));

  const price = text.match(/€[\d.,]+\s*(?:for\s*\d+\s*nights?)?/) || ['—'];
  console.error(`${roomId}: ${captured.length} priced response(s), page shows ${price[0]}`);
  await page.close();
}

await browser.close();
