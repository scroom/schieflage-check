// Nachgebaute Trefferseite für Tests ohne YouTube. Baut wie das Vorbild:
// Cookie-Hinweis, Werbung, Kanal, Top-News-Karussell, Shorts-Reihe mit
// "Mehr anzeigen", Community-Beitrag, erst beim Scrollen gezeichnete Kacheln.
//   node tests/testseite.js [port]   Umgebungsvariable STOERUNG=captcha|netz|leer
const http = require('http');
const stoerung = process.env.STOERUNG || '';
let zaehler = 0;
const id = (n) => `video${String(n).padStart(6, '0')}`;
const text = (t) => ({ runs: [{ text: t }] });
const video = (n, short) => ({ videoRenderer: { videoId: id(n), title: text(`Video ${n}`), ownerText: { runs: [{ text: `Kanal ${n % 5}`, navigationEndpoint: { browseEndpoint: { browseId: `UC${n % 5}` } } }] },
  navigationEndpoint: { commandMetadata: { webCommandMetadata: { url: short ? `/shorts/${id(n)}` : `/watch?v=${id(n)}` } } } } });

// Sitzungskennung wie bei YouTube: Protobuf mit Zeitstempel in Feld 5
function kennung() {
  const teile = [0x0a, 11, ...require('crypto').randomBytes(6).toString('hex').slice(0, 11)].map((z) => (typeof z === 'string' ? z.charCodeAt(0) : z));
  let zeit = Math.floor(Date.now() / 1000);
  teile.push(0x28);
  while (zeit > 127) { teile.push((zeit % 128) | 128); zeit = Math.floor(zeit / 128); }
  teile.push(zeit);
  return encodeURIComponent(Buffer.from(teile).toString('base64url'));
}

function daten(begriff) {
  const news = [...Array(9)].map((_, i) => ({ gridVideoRenderer: video(100 + i).videoRenderer }));
  const shorts = [...Array(10)].map((_, i) => ({ shortsLockupViewModel: { entityId: `shorts-shelf-item-${id(200 + i)}`, overlayMetadata: { primaryText: { content: `Short ${i}` } }, onTap: { innertubeCommand: { reelWatchEndpoint: { videoId: id(200 + i) } } } } }));
  return { responseContext: { visitorData: kennung() }, header: { searchHeaderRenderer: { a: { searchEndpoint: { query: begriff } } } }, contents: { sectionListRenderer: { contents: [{ itemSectionRenderer: { contents: [
    { adSlotRenderer: { inhalt: video(900) } },
    { channelRenderer: { channelId: 'UCx', title: { simpleText: 'Testkanal' } } },
    video(1), video(2, true),
    { shelfRenderer: { title: { simpleText: 'Top-News' }, content: { horizontalListRenderer: { items: news } } } },
    video(3), video(4),
    { gridShelfViewModel: { header: { gridShelfHeaderViewModel: { title: { content: 'Shorts' } } }, contents: shorts } },
    ...[...Array(20)].map((_, i) => video(5 + i, i % 3 === 0)),
  ] } }] } } };
}

const seite = (cookie, begriff) => `<!doctype html><meta charset=utf-8><title>Test</title><style>
body{margin:0;font:15px sans-serif}#contents>*{display:block;margin:10px 40px}
ytd-video-renderer,ytd-channel-renderer,ytd-ad-slot-renderer{height:210px;background:#eef}
.karussell{display:flex;overflow:hidden;width:840px}ytd-grid-video-renderer{flex:0 0 280px;height:180px}
.reihe{display:grid;grid-template-columns:repeat(5,1fr)}ytm-shorts-lockup-view-model{height:240px;background:#fee}
ytd-consent-bump-v2-lightbox{position:fixed;inset:0;background:#000a;display:grid;place-items:center}[hidden]{display:none!important}
@media (prefers-color-scheme:dark){body{background:#111;color:#fff}}</style>
<ytd-search><ytd-item-section-renderer><div id=contents></div></ytd-item-section-renderer></ytd-search>
${cookie ? '' : `<ytd-consent-bump-v2-lightbox><div style="background:#fff;padding:40px">Bevor Sie zu YouTube weitergehen
<button aria-label="Verwendung von Cookies für die beschriebenen Zwecke ablehnen" onclick="document.cookie='wahl=nein';this.closest('ytd-consent-bump-v2-lightbox').remove()"><span>Alle ablehnen</span></button><button>Alle akzeptieren</button></div></ytd-consent-bump-v2-lightbox>`}
<script>var ytInitialData=${JSON.stringify(stoerung === 'leer' ? {} : daten(begriff))};
const c=document.getElementById('contents'),id=n=>'video'+String(n).padStart(6,'0');
const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting){io.unobserve(e.target);requestAnimationFrame(()=>{e.target.innerHTML='<a href="'+e.target.dataset.ziel+'">'+e.target.dataset.ziel+'</a><img width=120 height=80>';
setTimeout(()=>{const b=e.target.querySelector('img');if(b)b.src='/bild.svg?'+Math.random()},400)})}}));
function k(p,t,ziel){const e=document.createElement(t);e.dataset.ziel=ziel;p.append(e);io.observe(e);return e}
const w=n=>'/watch?v='+id(n),s=n=>'/shorts/'+id(n);
if(${stoerung !== 'leer'}){k(c,'ytd-ad-slot-renderer',w(900));c.insertAdjacentHTML('beforeend','<ytd-channel-renderer>Testkanal</ytd-channel-renderer>');
k(c,'ytd-video-renderer',w(1));k(c,'ytd-video-renderer',s(2));
c.insertAdjacentHTML('beforeend','<ytd-shelf-renderer><h2>Top-News</h2><div class=karussell></div></ytd-shelf-renderer>');
for(let i=0;i<9;i++)k(c.lastElementChild.querySelector('.karussell'),'ytd-grid-video-renderer',w(100+i));
k(c,'ytd-video-renderer',w(3));k(c,'ytd-video-renderer',w(4));
c.insertAdjacentHTML('beforeend','<grid-shelf-view-model><h2>Shorts</h2><div class=reihe></div></grid-shelf-view-model>');
for(let i=0;i<10;i++){const e=k(c.lastElementChild.querySelector('.reihe'),'ytm-shorts-lockup-view-model',s(200+i));if(i>4)e.hidden=true}
c.insertAdjacentHTML('beforeend','<ytd-post-renderer><a href="'+w(950)+'">Beitrag</a></ytd-post-renderer>');
for(let i=0;i<20;i++)k(c,'ytd-video-renderer',i%3===0?s(5+i):w(5+i));}
</script>`;

http.createServer((anfrage, antwort) => {
  if (anfrage.url.startsWith('/sorry/')) { antwort.end('Unser System hat ungewöhnlichen Datenverkehr festgestellt.'); return; }
  if (anfrage.url.startsWith('/bild.svg')) {  // Vorschaubild mit Verzögerung
    setTimeout(() => { antwort.setHeader('Content-Type', 'image/svg+xml'); antwort.end('<svg xmlns="http://www.w3.org/2000/svg"><rect width="999" height="999" fill="red"/></svg>'); }, 200);
    return;
  }
  if (!anfrage.url.startsWith('/results')) { antwort.statusCode = 404; antwort.end(); return; }
  zaehler++;
  console.log(zaehler, anfrage.url, '|', anfrage.headers['user-agent'], '|', anfrage.headers['accept-language'], '| Cookie:', anfrage.headers.cookie || '–');
  if (stoerung === 'captcha' && zaehler > 2) { antwort.writeHead(302, { Location: '/sorry/index' }); antwort.end(); return; }
  if (stoerung === 'netz' && zaehler === 1) { anfrage.socket.destroy(); return; }
  antwort.setHeader('Content-Type', 'text/html; charset=utf-8');
  antwort.end(seite((anfrage.headers.cookie || '').includes('wahl=nein'), new URL(anfrage.url, 'http://x').searchParams.get('search_query')));
}).listen(Number(process.argv[2] || 8099), '127.0.0.1');
