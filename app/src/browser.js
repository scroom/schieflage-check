// The browser window a search runs in: empty, isolated and the same on every computer.
//
//   hidden   rendered without a window ("offscreen"). A normal window that is merely
//            hidden would be wrong: Chromium stops drawing in it, and tiles that are
//            loaded later would be missing from the measurement.
//   visible  a normal window, only for comparison runs
const { BrowserWindow, session } = require('electron');
const crypto = require('crypto');

const WIDTH = 1366;
const HEIGHT = 900;

/** User agent of the built-in Chromium without the app's additions. Like Chrome
 *  itself it names only the main version, so every station gets the page an
 *  ordinary desktop browser gets. */
function plainUserAgent(standard) {
  return standard.replace(/ schieflage-check\/\S+/i, '').replace(/ Electron\/\S+/, '')
    .replace(/Chrome\/(\d+)[\d.]*/, 'Chrome/$1.0.0.0');
}

/** A session that exists only in memory: no cookies, no history, no connection to
 *  the volunteer's own browser. */
function throwawaySession(userAgent, locale) {
  const name = `search-${crypto.randomUUID()}`;
  const isolated = session.fromPartition(name, { cache: false });
  isolated.setUserAgent(userAgent, locale);  // must be set before the window exists
  isolated.setSpellCheckerEnabled(false);    // otherwise Chromium downloads dictionaries
  isolated.setPermissionRequestHandler((_contents, _permission, answer) => answer(false));
  isolated.setPermissionCheckHandler(() => false);
  isolated.on('will-download', (event) => event.preventDefault());
  return { name, isolated };
}

/** Everything a page could ask the operating system for is set to the same value,
 *  so that stations do not differ in size of the screen, language or colours. */
async function setEqualConditions(page, market, userAgent) {
  const send = (command, values) => page.debugger.sendCommand(command, values);
  await send('Emulation.setDeviceMetricsOverride', { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
  await send('Emulation.setTimezoneOverride', { timezoneId: market.timezone });
  await send('Emulation.setLocaleOverride', { locale: market.locale });
  await send('Emulation.setEmulatedMedia', { features: [
    { name: 'prefers-color-scheme', value: 'light' }, { name: 'prefers-reduced-motion', value: 'no-preference' },
    { name: 'prefers-contrast', value: 'no-preference' }, { name: 'forced-colors', value: 'none' },
  ] });
  await send('Emulation.setUserAgentOverride', {
    userAgent, acceptLanguage: market.locale,
    // What this Chromium says about itself anyway; left out, it would be empty
    userAgentMetadata: {
      brands: [{ brand: 'Not:A-Brand', version: '8' }, { brand: 'Chromium', version: process.versions.chrome.split('.')[0] }],
      platform: { win32: 'Windows', darwin: 'macOS' }[process.platform] || 'Linux',
      platformVersion: '', architecture: '', model: '', mobile: false,
    },
  });
}

/** options: { mode, title, market, userAgent, position, onFrame }
 *  Returns { page, closed, close }; closed is an AbortSignal. */
async function openBrowser({ mode, title, market, userAgent, position, onFrame }) {
  const hidden = mode === 'hidden';
  const { name, isolated } = throwawaySession(userAgent, market.locale);
  const window = new BrowserWindow({
    width: WIDTH, height: HEIGHT, useContentSize: true, show: !hidden, focusable: !hidden, title, ...position,
    webPreferences: {
      partition: name, offscreen: hidden, backgroundThrottling: false, sandbox: true, contextIsolation: true,
      nodeIntegration: false, spellcheck: false, autoplayPolicy: 'user-gesture-required',
    },
  });
  window.setMenuBarVisibility(false);
  if (hidden) window.setContentSize(WIDTH, HEIGHT);  // small screens would shrink the window otherwise
  const page = window.webContents;
  page.setAudioMuted(true);
  page.setWindowOpenHandler(() => ({ action: 'deny' }));
  if (hidden && onFrame) {
    page.setFrameRate(10);
    page.on('paint', (_event, _area, frame) => {
      // Taking the screenshot briefly produces a very tall picture; leave it out
      if (Math.abs(frame.getAspectRatio() - WIDTH / HEIGHT) < 0.05) onFrame(frame);
    });
  }
  const closing = new AbortController();
  window.once('closed', () => closing.abort(new Error('The measuring window was closed')));
  const close = () => {
    if (!window.isDestroyed()) window.destroy();
    isolated.clearStorageData().catch(() => {});
  };
  try {
    await page.loadURL('about:blank');  // without a page Chromium does not answer the commands
    page.debugger.attach('1.3');
    await setEqualConditions(page, market, userAgent);
  } catch (error) {
    close();
    throw error;
  }
  return { page, closed: closing.signal, close };
}

async function takeScreenshot(page, maxHeight, quality) {
  const height = await page.executeJavaScript('document.documentElement.scrollHeight');
  const { data } = await page.debugger.sendCommand('Page.captureScreenshot', {
    format: 'jpeg', quality, captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: WIDTH, height: Math.min(height, maxHeight), scale: 1 },
  });
  return Buffer.from(data, 'base64');
}

module.exports = { openBrowser, takeScreenshot, plainUserAgent };
