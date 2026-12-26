// One search: load the result page, reject cookies, measure, take a screenshot.
const { openBrowser, takeScreenshot } = require('./browser');
const { HAS_RESULTS, PAGE_DATA, VISIBILITY, SHORTS, RENDER_EVERYTHING, loadPictures, rejectButton } = require('./page_scripts');
const { localIso, wait } = require('./time');

const YOUTUBE = 'https://www.youtube.com';
const LOAD_SECONDS = 30;
const BANNER_SECONDS = 8;
const SEARCH_SECONDS = 120;
const SCREENSHOT_HEIGHT = 7000;  // pixels; enough for the first 20 results
const SCREENSHOT_QUALITY = 55;

/** YouTube shows a security check. It is never bypassed; the run ends here. */
class SecurityCheck extends Error {}

function resultAddress(site, term, market) {
  const words = encodeURIComponent(term).replace(/%20/g, '+');
  return `${site}/results?search_query=${words}&hl=${market.language}&gl=${market.country}`;
}

function refuseSecurityCheck(page) {
  if (page.getURL().includes('/sorry/')) throw new SecurityCheck(page.getURL());
}

async function loadPage(page, address, signal) {
  const ready = new Promise((resolve, reject) => {
    page.once('dom-ready', resolve);
    page.once('did-fail-load', (_event, code, text, _url, isMainFrame) => {
      if (isMainFrame !== false) reject(new Error(`Page not reachable (${text || code})`));
    });
  });
  page.loadURL(address).catch(() => {});  // failures arrive through did-fail-load
  await Promise.race([ready, wait(LOAD_SECONDS * 1000, signal).then(() => { throw new Error('Loading took too long'); })]);
  for (let attempt = 0; attempt < 60; attempt++) {
    refuseSecurityCheck(page);
    if (await page.executeJavaScript(HAS_RESULTS).catch(() => false)) return;
    await wait(250, signal);
  }
  throw new Error('The page contains no result data (ytInitialData)');
}

/** Returns 'none' (no banner appeared), 'rejected' or 'failed'. */
async function rejectCookies(page, market, signal) {
  const find = () => page.executeJavaScript(rejectButton(market, false)).catch(() => null);
  const deadline = Date.now() + BANNER_SECONDS * 1000;
  while (!await find()) {
    if (Date.now() > deadline) return 'none';
    await wait(400, signal);
  }
  await page.executeJavaScript(rejectButton(market, true));
  for (let attempt = 0; attempt < 40; attempt++) {
    await wait(200, signal);
    const place = await find();
    if (!place) return 'rejected';
    if (attempt === 10) {  // second way: a real mouse click in the same place
      page.sendInputEvent({ type: 'mouseDown', button: 'left', clickCount: 1, ...place });
      page.sendInputEvent({ type: 'mouseUp', button: 'left', clickCount: 1, ...place });
    }
  }
  return 'failed';
}

/** Loads the page and leaves it in the state "cookies rejected". */
async function openResultPage(page, address, market, signal) {
  await loadPage(page, address, signal);
  const consent = await rejectCookies(page, market, signal);
  if (consent !== 'rejected') return consent;
  await loadPage(page, address, signal);
  return await page.executeJavaScript(rejectButton(market, false)) ? 'reappeared' : 'rejected';
}

function statusOf(consent, visible, minResults) {
  if (consent === 'failed' || consent === 'reappeared') return `consent_${consent}`;
  return visible >= minResults ? 'ok' : 'few_results';
}

/** options: { term, mode, market, limits, userAgent, signal, site, position, onFrame }
 *  Returns { search, raw }. search describes what happened, raw holds the measured
 *  data ({ page, visibility, screenshot }) or is null. Errors are part of search,
 *  they are never thrown. */
async function measureSearch({ term, mode, market, limits, userAgent, signal, site = YOUTUBE, position, onFrame }) {
  const search = {
    term, mode, time: localIso(market.timezone), status: 'error', consent: null, url: null, visible: 0, shorts: [], error: null,
  };
  let raw = null;
  let browser = null;

  const measure = async () => {
    browser = await openBrowser({ mode, title: `Schieflage-Check: ${term}`, market, userAgent, position, onFrame });
    const { page } = browser;
    const stop = AbortSignal.any([signal, browser.closed]);
    search.consent = await openResultPage(page, resultAddress(site, term, market), market, stop);
    search.url = page.getURL();

    await page.executeJavaScript(RENDER_EVERYTHING);
    raw = {
      page: await page.executeJavaScript(PAGE_DATA), visibility: await page.executeJavaScript(VISIBILITY), screenshot: null,
    };
    search.shorts = await page.executeJavaScript(SHORTS);
    search.visible = Math.min(raw.visibility.tiles.filter(([, visible]) => visible).length, limits.top_n);
    search.status = statusOf(search.consent, search.visible, limits.min_results);

    try {
      await page.executeJavaScript(loadPictures(SCREENSHOT_HEIGHT));
      raw.screenshot = await takeScreenshot(page, SCREENSHOT_HEIGHT, SCREENSHOT_QUALITY);
    } catch (error) {
      search.error = `Note: no screenshot (${error.message})`;
    }
  };

  const limit = new AbortController();
  try {
    await Promise.race([measure(),
      wait(SEARCH_SECONDS * 1000, AbortSignal.any([signal, limit.signal])).then(() => { throw new Error('The search took too long'); })]);
  } catch (error) {
    search.status = error instanceof SecurityCheck ? 'captcha' : 'error';
    if (error instanceof SecurityCheck) search.url = error.message;
    else search.error = String(error.message || error).slice(0, 500);
    raw = null;
  } finally {
    limit.abort();
    browser?.close();
  }
  return { search, raw };
}

module.exports = { measureSearch };
