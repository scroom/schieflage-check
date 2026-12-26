// A replica of YouTube's result page, so that tests never touch YouTube. It has what
// makes the real one difficult: cookie banner, advertising, channel card, carousel,
// Shorts with "Show more", community post, and tiles that are only drawn on scrolling.
//
//   node tests/test_page.js PORT      environment variable FAULT=captcha|network|empty
//
// GET /expected returns the ranking a correct measurement must produce.
const crypto = require('crypto');
const http = require('http');

const fault = process.env.FAULT || '';
const videoId = (number) => `video${String(number).padStart(6, '0')}`;
const range = (from, count) => [...Array(count)].map((_, index) => from + index);
const isShort = (number) => number === 2 || number >= 200 && number < 300 || number >= 5 && number < 25 && (number - 5) % 3 === 0;
const address = (number) => (isShort(number) ? `/shorts/${videoId(number)}` : `/watch?v=${videoId(number)}`);

// Channel card, two videos, three of nine carousel tiles, two videos, five of ten Shorts, list
const EXPECTED = [null, 1, 2, 100, 101, 102, 3, 4, ...range(200, 5), ...range(5, 7)].map((number) => number && videoId(number));

/** Session ID like YouTube's: Protobuf with a time stamp in field 5. */
function sessionId() {
  const bytes = [0x0a, 11, ...Buffer.from(crypto.randomBytes(6).toString('hex').slice(0, 11)), 0x28];
  let time = Math.floor(Date.now() / 1000);
  while (time > 127) { bytes.push((time % 128) | 128); time = Math.floor(time / 128); }
  return encodeURIComponent(Buffer.from([...bytes, time]).toString('base64url'));
}

function pageData(term) {
  const text = (content) => ({ runs: [{ text: content }] });
  const video = (number) => ({ videoRenderer: { videoId: videoId(number), title: text(`Video ${number}`), ownerText: { runs: [{
    text: `Channel ${number % 5}`, navigationEndpoint: { browseEndpoint: { browseId: `UC${number % 5}` } } }] } } });
  const short = (number) => ({ shortsLockupViewModel: { overlayMetadata: { primaryText: { content: `Short ${number}` } },
    onTap: { innertubeCommand: { reelWatchEndpoint: { videoId: videoId(number) } } } } });
  const contents = [
    { adSlotRenderer: { content: video(900) } },
    { channelRenderer: { channelId: 'UCx', title: { simpleText: 'Test channel' } } },
    video(1), video(2),
    { shelfRenderer: { title: { simpleText: 'Top news' }, content: { horizontalListRenderer: {
      items: range(100, 9).map((number) => ({ gridVideoRenderer: video(number).videoRenderer })) } } } },
    video(3), video(4),
    { gridShelfViewModel: { header: {}, contents: range(200, 10).map(short) } },
    ...range(5, 20).map(video),
  ];
  return {
    responseContext: { webResponseContextExtensionData: { ytConfigData: { visitorData: sessionId() } } },
    header: { searchHeaderRenderer: { filter: { searchEndpoint: { query: term } } } },
    contents: { sectionListRenderer: { contents: [{ itemSectionRenderer: { contents } }] } },
  };
}

const STYLE = `body{margin:0;font:15px sans-serif}#contents>*{display:block;margin:10px 40px}
ytd-video-renderer,ytd-channel-renderer,ytd-ad-slot-renderer{height:210px;background:#eef}
.carousel{display:flex;overflow:hidden;width:840px}ytd-grid-video-renderer{flex:0 0 280px;height:180px}
.grid{display:grid;grid-template-columns:repeat(5,1fr)}ytm-shorts-lockup-view-model{height:240px;background:#fee}
ytd-consent-bump-v2-lightbox{position:fixed;inset:0;background:#000a;display:grid;place-items:center}
[hidden]{display:none!important}@media(prefers-color-scheme:dark){body{background:#111;color:#fff}}`;

const BANNER = `<ytd-consent-bump-v2-lightbox><div style="background:#fff;padding:40px">Before you continue
<button aria-label="Verwendung von Cookies für die beschriebenen Zwecke ablehnen"
 onclick="document.cookie='choice=no';this.closest('ytd-consent-bump-v2-lightbox').remove()"><span>Alle ablehnen</span></button>
<button>Alle akzeptieren</button></div></ytd-consent-bump-v2-lightbox>`;

/** Runs in the page: builds the tiles; each one gets its content when it is scrolled into view. */
function buildTiles(tiles) {
  const contents = document.getElementById('contents');
  const fill = (tile) => {
    tile.innerHTML = `<a href="${tile.dataset.address}">${tile.dataset.address}</a><img width="120" height="80">`;
    setTimeout(() => { tile.querySelector('img').src = `/picture.svg?${Math.random()}`; }, 400);
  };
  const observer = new IntersectionObserver((entries) => entries.filter((entry) => entry.isIntersecting).forEach(({ target }) => {
    observer.unobserve(target);
    requestAnimationFrame(() => fill(target));
  }));
  const add = (parent, tag, address, hidden) => {
    const tile = Object.assign(document.createElement(tag), { hidden: !!hidden });
    tile.dataset.address = address;
    parent.append(tile);
    observer.observe(tile);
  };
  const block = (html) => { contents.insertAdjacentHTML('beforeend', html); return contents.lastElementChild.querySelector('div'); };
  const { ad, first, carousel, middle, shorts, post, list } = tiles;
  add(contents, 'ytd-ad-slot-renderer', ad);
  contents.insertAdjacentHTML('beforeend', '<ytd-channel-renderer>Test channel</ytd-channel-renderer>');
  first.forEach((address) => add(contents, 'ytd-video-renderer', address));
  const row = block('<ytd-shelf-renderer><h2>Top news</h2><div class="carousel"></div></ytd-shelf-renderer>');
  carousel.forEach((address) => add(row, 'ytd-grid-video-renderer', address));
  middle.forEach((address) => add(contents, 'ytd-video-renderer', address));
  const grid = block('<grid-shelf-view-model><h2>Shorts</h2><div class="grid"></div></grid-shelf-view-model>');
  shorts.forEach((address, index) => add(grid, 'ytm-shorts-lockup-view-model', address, index > 4));
  contents.insertAdjacentHTML('beforeend', `<ytd-post-renderer><a href="${post}">Post</a></ytd-post-renderer>`);
  list.forEach((address) => add(contents, 'ytd-video-renderer', address));
}

const TILES = {
  ad: address(900), first: [1, 2].map(address), carousel: range(100, 9).map(address), middle: [3, 4].map(address),
  shorts: range(200, 10).map(address), post: address(950), list: range(5, 20).map(address),
};

const page = (term, cookiesRejected) => `<!doctype html><meta charset="utf-8"><title>Test</title><style>${STYLE}</style>
<ytd-search><ytd-item-section-renderer><div id="contents"></div></ytd-item-section-renderer></ytd-search>
${cookiesRejected ? '' : BANNER}
<script>var ytInitialData = ${JSON.stringify(fault === 'empty' ? {} : pageData(term))};
${fault === 'empty' ? '' : `(${buildTiles})(${JSON.stringify(TILES)});`}</script>`;

let requests = 0;
http.createServer((request, response) => {
  const url = new URL(request.url, 'http://test');
  const send = (type, content) => { response.setHeader('Content-Type', type); response.end(content); };
  if (url.pathname === '/expected') return send('application/json', JSON.stringify(EXPECTED));
  if (url.pathname === '/picture.svg') {
    return setTimeout(() => send('image/svg+xml', '<svg xmlns="http://www.w3.org/2000/svg"><rect width="999" height="999" fill="red"/></svg>'), 200);
  }
  if (url.pathname.startsWith('/sorry/')) return send('text/html', 'Unusual traffic');
  if (url.pathname !== '/results') { response.statusCode = 404; return response.end(); }
  requests++;
  console.log(requests, request.url, '|', request.headers['user-agent'], '|', request.headers['accept-language'], '|', request.headers.cookie || 'no cookie');
  if (fault === 'captcha' && requests > 2) { response.writeHead(302, { Location: '/sorry/index' }); return response.end(); }
  if (fault === 'network' && requests === 1) return request.socket.destroy();
  return send('text/html; charset=utf-8', page(url.searchParams.get('search_query'), (request.headers.cookie || '').includes('choice=no')));
}).listen(Number(process.argv[2]), '127.0.0.1');
