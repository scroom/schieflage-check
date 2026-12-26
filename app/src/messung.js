// Eine einzelne Suche: Seite laden, Cookies ablehnen, messen, Rohdaten sichern.
//
// Ablauf und Dateiformat entsprechen collect.py, damit die vorhandene
// Auswertung (ranking.py, parse_yt.py) beide Quellen gleich behandelt.
//
// Betriebsarten:
//   unsichtbar  Der Browser rendert ohne Fenster ("offscreen"). Ein normales
//               verstecktes Fenster wäre falsch: Chromium stellt darin das
//               Zeichnen ein, und nachgeladene Kacheln fehlen in der Messung.
//   sichtbar    normales Fenster, nur für den Vergleichslauf
const { BrowserWindow, session } = require('electron');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { sicherSchreiben } = require('./dateien');

const SICHTBARKEIT = '(' + fs.readFileSync(path.join(__dirname, 'visibility.js'), 'utf8') + '\n)()';
const YOUTUBE = 'https://www.youtube.com';

const warten = (ms) => new Promise((weiter) => setTimeout(weiter, ms));

// Zeitstempel in deutscher Zeit, unabhängig von der Einstellung des Rechners
function berlin(datum = new Date()) {
  const teile = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Berlin', hourCycle: 'h23', year: 'numeric', month: '2-digit',
    day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
    timeZoneName: 'longOffset',
  }).formatToParts(datum).map((teil) => [teil.type, teil.value]));
  return {
    tag: `${teile.year}-${teile.month}-${teile.day}`,
    zeit: `${teile.hour}:${teile.minute}:${teile.second}`,
    versatz: teile.timeZoneName.replace('GMT', '') || '+00:00',
  };
}

function isoBerlin(datum) {
  const b = berlin(datum);
  return `${b.tag}T${b.zeit}${b.versatz}`;
}

function kurzname(text) {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

// Browserkennung des mitgelieferten Chromium, ohne die Zusätze der App.
// Wie bei Chrome selbst steht nur die Hauptversion darin. So erhält jede
// Station dieselbe Seite wie ein gewöhnlicher Desktop-Browser.
// Die verwendete Kennung steht in jedem Laufprotokoll.
function browserkennung(standard) {
  return standard.replace(/ schieflage-check\/\S+/i, '').replace(/ Electron\/\S+/, '')
    .replace(/Chrome\/(\d+)[\d.]*/, 'Chrome/$1.0.0.0');
}

// Dieselben Angaben, die das mitgelieferte Chromium von sich aus macht. Sie
// müssen zusammen mit der Sprache gesetzt werden, sonst wären sie leer.
const BROWSERANGABEN = {
  brands: [{ brand: 'Not:A-Brand', version: '8' }, { brand: 'Chromium', version: process.versions.chrome.split('.')[0] }],
  platform: { win32: 'Windows', darwin: 'macOS' }[process.platform] || 'Linux',
  platformVersion: '', architecture: '', model: '', mobile: false,
};

const istGesperrt = (url) => url.includes('/sorry/') || url.includes('google.com/sorry');

// --- Skripte, die in der Seite laufen ------------------------------------

// Der Cookie-Hinweis liegt als Ebene über der Trefferseite. Seine Knöpfe
// tragen den Text "Alle ablehnen", als zugänglichen Namen einen ganzen Satz.
const KNOPF_SUCHEN = `
  const behaelter = document.querySelectorAll(
    "ytd-consent-bump-v2-lightbox, tp-yt-paper-dialog, form[action*='consent']");
  const knoepfe = [...behaelter].flatMap((b) => [...b.querySelectorAll('button, [role=button]')]);
  const sichtbar = (k) => { const r = k.getBoundingClientRect(); return r.width > 1 && r.height > 1 && k.checkVisibility(); };
  const knopf = knoepfe.find((k) => /^\\s*(Alle ablehnen|Reject all)\\s*$/i.test(k.textContent) && sichtbar(k))
    || knoepfe.find((k) => /ablehnen|reject/i.test(k.getAttribute('aria-label') || '') && sichtbar(k));`;

const KNOPF_ORT = `(() => { ${KNOPF_SUCHEN}
  if (!knopf) return null;
  const r = knopf.getBoundingClientRect();
  return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }; })()`;

const KNOPF_KLICK = `(() => { ${KNOPF_SUCHEN} if (knopf) knopf.click(); return !!knopf; })()`;

const ALLES_RENDERN = `(async () => {
  const pause = (ms) => new Promise((w) => setTimeout(w, ms));
  let hoehe = document.documentElement.scrollHeight, ort = 0;
  while (ort < hoehe) {
    ort += 700; window.scrollTo(0, ort); await pause(150);
    hoehe = Math.min(document.documentElement.scrollHeight, 20000);
  }
  window.scrollTo(0, 0); await pause(800);
})()`;

// Vorschaubilder erscheinen erst, wenn sie im Bild waren. Läuft nach der
// Messung und nur für das Foto; an den Messwerten ändert es nichts mehr.
const BILDER_LADEN = (bisHoehe) => `(async () => {
  const pause = (ms) => new Promise((w) => setTimeout(w, ms));
  const offen = () => [...document.images].some((b) => {
    const r = b.getBoundingClientRect();
    return r.width > 40 && r.bottom > 0 && r.top < innerHeight && !(b.currentSrc && b.complete);
  });
  const hoehe = Math.min(document.documentElement.scrollHeight, ${bisHoehe});
  for (let ort = 0; ort < hoehe; ort += 700) {
    window.scrollTo(0, ort); await pause(120);
    for (let i = 0; i < 15 && offen(); i++) await pause(100);
  }
  window.scrollTo(0, 0); await pause(400);
})()`;

// Shorts stehen auch in der normalen Trefferliste, wo sie wie Videos aussehen.
// Zu erkennen sind sie am Ziel des Links.
const SHORTS = `[...new Set([...document.querySelectorAll('a[href*="/shorts/"]')]
  .map((a) => (a.getAttribute('href').match(/\\/shorts\\/([\\w-]+)/) || [])[1]).filter(Boolean))]`;

// --- Ablauf ---------------------------------------------------------------

async function laden(seite, url, abbruch) {
  const bereit = new Promise((weiter, fehler) => {
    seite.once('dom-ready', weiter);
    seite.once('did-fail-load', (e, code, text, ziel, hauptseite) => {
      if (hauptseite !== false) fehler(new Error(`Seite nicht erreichbar (${text || code})`));
    });
  });
  bereit.catch(() => {});
  seite.loadURL(url).catch(() => {});
  await Promise.race([bereit, warten(30000).then(() => { throw new Error('Zeitüberschreitung beim Laden'); }), abbruch]);
  if (istGesperrt(seite.getURL())) return false;
  for (let versuch = 0; versuch < 60; versuch++) {
    if (istGesperrt(seite.getURL())) return false;
    if (await seite.executeJavaScript('!!window.ytInitialData').catch(() => false)) return true;
    await Promise.race([warten(250), abbruch]);
  }
  throw new Error('Trefferdaten (ytInitialData) nicht gefunden');
}

async function cookiesAblehnen(seite, sekunden = 8) {
  const ende = Date.now() + sekunden * 1000;
  while (Date.now() < ende) {
    const ort = await seite.executeJavaScript(KNOPF_ORT);
    if (ort) {
      await seite.executeJavaScript(KNOPF_KLICK);
      for (let i = 0; i < 40; i++) {
        await warten(200);
        const noch = await seite.executeJavaScript(KNOPF_ORT).catch(() => null);
        if (!noch) return 'rejected';
        if (i === 10) {  // Ersatzweg: echter Mausklick an derselben Stelle
          seite.sendInputEvent({ type: 'mouseDown', button: 'left', clickCount: 1, ...noch });
          seite.sendInputEvent({ type: 'mouseUp', button: 'left', clickCount: 1, ...noch });
        }
      }
      return 'failed';
    }
    await warten(400);
  }
  return 'none';
}

async function bildschirmfoto(seite, einstellungen) {
  const { breite } = einstellungen.fenster;
  const { max_hoehe: maxHoehe, qualitaet } = einstellungen.bildschirmfoto;
  await seite.executeJavaScript(BILDER_LADEN(maxHoehe));
  const hoehe = await seite.executeJavaScript('document.documentElement.scrollHeight');
  const { data } = await seite.debugger.sendCommand('Page.captureScreenshot', {
    format: 'jpeg', quality: qualitaet, captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: breite, height: Math.min(hoehe, maxHoehe), scale: 1 },
  });
  return Buffer.from(data, 'base64');
}

/**
 * Führt eine Suche aus.
 * optionen: { begriff, modus, kennung, ordner, station, einstellungen, basis, platz, beiBild, abbruch }
 * Das Protokoll trägt unter "daten" die Messwerte aus dem Arbeitsspeicher, für die Übertragung.
 * Gibt das Protokoll der Suche zurück; Fehler stehen im Protokoll, nie als Ausnahme.
 */
async function sucheMessen(optionen) {
  const { begriff, modus, ordner, station, einstellungen, beiBild } = optionen;
  const basis = optionen.basis || YOUTUBE;
  const abbruch = optionen.abbruch || new Promise(() => {});
  const { breite, hoehe } = einstellungen.fenster;
  const protokoll = {
    begriff, modus, zeit: isoBerlin(), status: 'error', cookies: null, url: null,
    sichtbar: 0, shorts: [], rohdaten: null, sichtbarkeit: null, bildschirmfoto: null, fehler: null,
  };

  // Jede Suche bekommt eine eigene, nur im Arbeitsspeicher gehaltene Sitzung:
  // keine Cookies, kein Verlauf, keine Verbindung zum Browser des Helfers.
  // Die Kennung muss gesetzt sein, bevor das Fenster entsteht.
  const abschnitt = `suche-${crypto.randomUUID()}`;
  const sitzung = session.fromPartition(abschnitt, { cache: false });
  sitzung.setUserAgent(optionen.kennung, 'de-DE');
  sitzung.setSpellCheckerEnabled(false);  // sonst lädt Chromium Wörterbücher nach
  sitzung.setPermissionRequestHandler((_, __, antwort) => antwort(false));
  sitzung.setPermissionCheckHandler(() => false);
  sitzung.on('will-download', (ereignis) => ereignis.preventDefault());

  const fenster = new BrowserWindow({
    width: breite, height: hoehe, useContentSize: true, show: modus === 'sichtbar',
    title: `Schieflage-Check misst: ${begriff}`, focusable: modus === 'sichtbar',
    ...(optionen.platz || {}),
    webPreferences: {
      partition: abschnitt, offscreen: modus === 'unsichtbar',
      backgroundThrottling: false, sandbox: true, contextIsolation: true,
      nodeIntegration: false, spellcheck: false, autoplayPolicy: 'user-gesture-required',
    },
  });
  fenster.setMenuBarVisibility(false);
  // Auf kleinen Bildschirmen verkleinert das System das Fenster sonst
  if (modus === 'unsichtbar') fenster.setContentSize(breite, hoehe);
  const seite = fenster.webContents;
  seite.setAudioMuted(true);
  seite.setWindowOpenHandler(() => ({ action: 'deny' }));
  if (beiBild && modus === 'unsichtbar') {
    seite.setFrameRate(10);
    seite.on('paint', (_, __, bild) => {
      // Das ganzseitige Bildschirmfoto erzeugt kurz ein sehr hohes Bild
      if (Math.abs(bild.getAspectRatio() - breite / hoehe) < 0.05) beiBild(bild);
    });
  }
  const geschlossen = new Promise((_, fehler) =>
    fenster.once('closed', () => fehler(new Error('Messfenster wurde geschlossen'))));
  geschlossen.catch(() => {});
  const ende = Promise.race([abbruch, geschlossen,
    warten(120000).then(() => { throw new Error('Suche dauerte länger als zwei Minuten'); })]);
  ende.catch(() => {});

  const arbeit = async () => {
    // Ohne geladene Seite beantwortet Chromium die folgenden Befehle nicht.
    await seite.loadURL('about:blank');
    seite.debugger.attach('1.3');
    const cdp = (befehl, werte) => seite.debugger.sendCommand(befehl, werte);
    // Gleiche Bedingungen auf jedem Rechner, egal wie groß der Bildschirm ist
    await cdp('Emulation.setDeviceMetricsOverride',
      { width: breite, height: hoehe, deviceScaleFactor: 1, mobile: false });
    await cdp('Emulation.setTimezoneOverride', { timezoneId: 'Europe/Berlin' });
    await cdp('Emulation.setLocaleOverride', { locale: 'de-DE' });
    // Einstellungen des Betriebssystems, die eine Seite sonst abfragen könnte
    await cdp('Emulation.setEmulatedMedia', { features: [
      { name: 'prefers-color-scheme', value: 'light' }, { name: 'prefers-reduced-motion', value: 'no-preference' },
      { name: 'prefers-contrast', value: 'no-preference' }, { name: 'forced-colors', value: 'none' },
    ] });
    await cdp('Emulation.setUserAgentOverride', { userAgent: optionen.kennung, acceptLanguage: 'de-DE',
      userAgentMetadata: BROWSERANGABEN });

    const url = `${basis}/results?search_query=${encodeURIComponent(begriff).replace(/%20/g, '+')}&hl=de&gl=DE`;
    const gesperrt = () => { protokoll.status = 'captcha'; protokoll.url = seite.getURL(); };
    if (!await laden(seite, url, ende)) return gesperrt();
    let cookies = await cookiesAblehnen(seite);
    if (cookies === 'rejected') {
      // Neu laden: gemessen wird die Seite im Zustand "abgelehnt".
      if (!await laden(seite, url, ende)) return gesperrt();
      if (await seite.executeJavaScript(KNOPF_ORT)) cookies = 'reappeared';
    }
    protokoll.cookies = cookies;
    protokoll.url = seite.getURL();

    await seite.executeJavaScript(ALLES_RENDERN);
    const daten = await seite.executeJavaScript('JSON.stringify(window.ytInitialData)');
    const messung = await seite.executeJavaScript(SICHTBARKEIT);
    protokoll.shorts = await seite.executeJavaScript(SHORTS);

    // Rohdaten zuerst sichern: Aus ihnen lässt sich alles neu berechnen.
    const b = berlin();
    const tagesordner = path.join('roh', b.tag);
    const name = path.join(tagesordner,
      `${b.tag}T${b.zeit.replace(/:/g, '')}_${station}_${optionen.kuerzel || modus}_${kurzname(begriff)}`);
    sicherSchreiben(path.join(ordner, `${name}.json.gz`), zlib.gzipSync(daten));
    sicherSchreiben(path.join(ordner, `${name}_sichtbar.json`), JSON.stringify(messung));
    protokoll.daten = { seitendaten: daten, sichtbarkeit: messung, bild_sha256: null };
    protokoll.rohdaten = `${name}.json.gz`;
    protokoll.sichtbarkeit = `${name}_sichtbar.json`;

    protokoll.sichtbar = Math.min(messung.tiles.filter((k) => k[1]).length, einstellungen.top_n);
    protokoll.status = ['failed', 'reappeared'].includes(cookies) ? `consent_${cookies}`
      : protokoll.sichtbar >= einstellungen.min_treffer ? 'ok' : 'few_results';

    try {
      const foto = await bildschirmfoto(seite, einstellungen);
      protokoll.daten.bild_sha256 = crypto.createHash('sha256').update(foto).digest('hex');
      sicherSchreiben(path.join(ordner, `${name}.jpg`), foto);
      protokoll.bildschirmfoto = `${name}.jpg`;
    } catch (fehler) {
      protokoll.fehler = `Hinweis: Bildschirmfoto fehlt (${fehler.message})`;
    }
  };

  try {
    await Promise.race([arbeit(), ende]);
  } catch (fehler) {
    protokoll.status = 'error';
    protokoll.fehler = String(fehler.message || fehler).slice(0, 500);
  } finally {
    if (!fenster.isDestroyed()) fenster.destroy();
    sitzung.clearStorageData().catch(() => {});
  }
  return protokoll;
}

module.exports = { sucheMessen, isoBerlin, berlin, browserkennung, warten };
