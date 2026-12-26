// Scripts that run inside the result page. Each one is a text for executeJavaScript.
const fs = require('fs');
const { sharedFile } = require('./files');

const HAS_RESULTS = '!!window.ytInitialData';
const PAGE_DATA = 'JSON.stringify(window.ytInitialData)';
const VISIBILITY = `(${fs.readFileSync(sharedFile('schieflage/core', 'visibility.js'), 'utf8')}\n)()`;

// Shorts also appear in the normal result list, where they look like videos. The
// target of their link gives them away.
const SHORTS = `[...new Set([...document.querySelectorAll('a[href*="/shorts/"]')]
  .map((link) => (link.getAttribute('href').match(/\\/shorts\\/([\\w-]+)/) || [])[1]).filter(Boolean))]`;

// Tiles are only drawn when they come near the screen: scroll down once.
const RENDER_EVERYTHING = `(async () => {
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  let height = document.documentElement.scrollHeight;
  for (let place = 700; place < height + 700; place += 700) {
    window.scrollTo(0, place); await pause(150);
    height = Math.min(document.documentElement.scrollHeight, 20000);
  }
  window.scrollTo(0, 0); await pause(800);
})()`;

/** Wait until the preview pictures are there. Runs after the measurement and only
 *  for the screenshot. */
const loadPictures = (maxHeight) => `(async () => {
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));
  const loading = () => [...document.images].some((picture) => {
    const box = picture.getBoundingClientRect();
    return box.width > 40 && box.bottom > 0 && box.top < innerHeight && !(picture.currentSrc && picture.complete);
  });
  const height = Math.min(document.documentElement.scrollHeight, ${maxHeight});
  for (let place = 0; place < height; place += 700) {
    window.scrollTo(0, place); await pause(120);
    for (let i = 0; i < 15 && loading(); i++) await pause(100);
  }
  window.scrollTo(0, 0); await pause(400);
})()`;

/** The cookie banner lies over the result page. Its buttons show a short text
 *  ("Reject all") but have a whole sentence as accessible name. Returns the middle
 *  of the reject button, or null. With click = true the button is pressed as well. */
const rejectButton = (market, click) => `(() => {
  const labels = ${JSON.stringify(market.reject_labels.map((label) => label.toLowerCase()))};
  const words = ${JSON.stringify(market.reject_words.map((word) => word.toLowerCase()))};
  const banners = document.querySelectorAll(
    "ytd-consent-bump-v2-lightbox, tp-yt-paper-dialog, form[action*='consent']");
  const buttons = [...banners].flatMap((banner) => [...banner.querySelectorAll('button, [role=button]')])
    .filter((button) => { const box = button.getBoundingClientRect();
      return box.width > 1 && box.height > 1 && button.checkVisibility(); });
  const button = buttons.find((b) => labels.includes(b.textContent.trim().toLowerCase()))
    || buttons.find((b) => words.some((word) => (b.getAttribute('aria-label') || '').toLowerCase().includes(word)));
  if (!button) return null;
  const box = button.getBoundingClientRect();
  if (${!!click}) button.click();
  return { x: Math.round(box.left + box.width / 2), y: Math.round(box.top + box.height / 2) };
})()`;

module.exports = { HAS_RESULTS, PAGE_DATA, VISIBILITY, SHORTS, RENDER_EVERYTHING, loadPictures, rejectButton };
