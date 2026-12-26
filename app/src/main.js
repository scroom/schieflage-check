// Schieflage-Check: Startpunkt, Leistensymbol, Fenster, Zeitplan
const { app, BrowserWindow, Menu, Tray, dialog, ipcMain, nativeImage, net, powerMonitor, session, shell } = require('electron');
const crypto = require('crypto');
const fs = require('fs');
const originalFs = require('original-fs');  // sieht das Programmarchiv als Datei
const path = require('path');
const { browserkennung, isoBerlin } = require('./messung');
const { Lauf } = require('./lauf');
const { messversion } = require('./messversion');
const { naechsterTermin } = require('./zeitplan');
const { Verbindung } = require('./verbindung');
const { sicherSchreiben, jsonLesen } = require('./dateien');

const SPERRPAUSE_STUNDEN = 24;
const messplan = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'begriffe.json'), 'utf8'));

// Startparameter, nur für Tests: --testseite nimmt ausschließlich diesen Rechner an.
const parameter = (name) => (process.argv.find((wert) => wert.startsWith(`--${name}=`)) || '').split('=').slice(1).join('=');
const testseite = /^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(parameter('testseite')) ? parameter('testseite') : null;
const testserver = testseite && /^http:\/\/127\.0\.0\.1:\d+$/.test(parameter('testserver')) ? parameter('testserver') : null;
if (testseite && parameter('testprofil')) app.setPath('userData', path.resolve(parameter('testprofil')));

app.commandLine.appendSwitch('lang', 'de-DE');
// Keine Wörterbücher von Google nachladen: Rechtschreibprüfung sofort abschalten
app.on('session-created', (neu) => {
  neu.setSpellCheckerLanguages([]);
  neu.setSpellCheckerEnabled(false);
});
// Auch verdeckte Fenster weiterzeichnen, sonst fehlen im Vergleichslauf Kacheln
app.commandLine.appendSwitch('disable-backgrounding-occluded-windows');
app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion');

let fenster = null;
let symbol = null;
let lauf = null;
let verbindung = null;
let wecker = null;
let beenden = false;
const stand = { phase: 'bereit', nummer: 0, anzahl: 0, begriff: null, suchen: [], meldung: null, art: null, begriffe: null };

// --- Einstellungen --------------------------------------------------------
const einstellungsdatei = () => path.join(app.getPath('userData'), 'einstellungen.json');
let einstellungen = {};

function einstellungenLaden() {
  const standard = {
    station: `station-${crypto.randomBytes(3).toString('hex')}`,
    ordner: path.join(app.getPath('userData'), 'messungen'),
    automatik: false, zuschauen: true, zoom: 0, hinweisGelesen: false, letzteAutomatik: null, gesperrtBis: null, letzterLauf: null,
  };
  const { wert, beschaedigt } = jsonLesen(einstellungsdatei());
  if (beschaedigt) {
    stand.meldung = 'Die Einstellungen waren beschädigt und sind zurückgesetzt. Bitte prüfe den Ordner und „Automatisch messen“.';
  }
  einstellungen = { ...standard, ...wert };
  einstellungenSichern();
}

function einstellungenSichern() {
  sicherSchreiben(einstellungsdatei(), JSON.stringify(einstellungen, null, 1));
}

// --- Zustand anzeigen -----------------------------------------------------
let termin = null;

function zustand() {
  return {
    ...stand, laeuft: !!lauf, automatik: einstellungen.automatik, zuschauen: einstellungen.zuschauen,
    ordner: einstellungen.ordner, station: verbindung.station || einstellungen.station, verbindung: verbindung.stand(), termin: termin && termin.toISOString(),
    hinweisGelesen: einstellungen.hinweisGelesen, gesperrtBis: einstellungen.gesperrtBis, letzterLauf: einstellungen.letzterLauf,
    begriffe: stand.begriffe || Object.values(messplan.begriffe).flat(), version: app.getVersion(), test: !!testseite,
  };
}

function kurzstand() {
  if (lauf) return `Misst: ${stand.begriff || '…'} (${Math.min(stand.nummer + 1, stand.anzahl)} von ${stand.anzahl})`;
  if (einstellungen.automatik && termin) {
    return `Nächste Messung um ${termin.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })} Uhr`;
  }
  return 'Bereit';
}

function aktualisieren() {
  if (fenster && !fenster.isDestroyed()) fenster.webContents.send('stand', zustand());
  if (!symbol) return;
  symbol.setToolTip(`Schieflage-Check – ${kurzstand()}`);
  symbol.setContextMenu(Menu.buildFromTemplate([
    { label: kurzstand(), enabled: false },
    { type: 'separator' },
    { label: 'Fenster öffnen und zuschauen', click: () => { einstellungen.zuschauen = true; einstellungenSichern(); fensterZeigen(); aktualisieren(); } },
    lauf ? { label: 'Messung abbrechen', click: () => lauf && lauf.abbrechen() }
      : { label: 'Jetzt messen', click: () => nachHinweis(() => messen('messung', 'von Hand')) },
    { label: 'Automatisch messen', type: 'checkbox', checked: einstellungen.automatik, click: () => nachHinweis(() => automatikSetzen(!einstellungen.automatik)) },
    { type: 'separator' },
    { label: 'Beenden', click: () => ganzBeenden() },
  ]));
}

// Wer den Hinweis vor der ersten Messung noch nicht gesehen hat, bekommt ihn im Fenster
function nachHinweis(tun) {
  if (einstellungen.hinweisGelesen) return tun();
  aktualisieren();  // Häkchen im Menü zurücksetzen
  fensterZeigen();
}

function fensterZeigen() {
  if (fenster && !fenster.isDestroyed()) {
    fenster.show();
    fenster.focus();
    return;
  }
  fenster = new BrowserWindow({
    width: 1040, height: 760, minWidth: 560, minHeight: 480, title: 'Schieflage-Check',
    icon: path.join(__dirname, '..', 'build', 'icon.png'), show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), sandbox: true, contextIsolation: true, nodeIntegration: false, spellcheck: false },
  });
  fenster.setMenuBarVisibility(false);
  fenster.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  fenster.webContents.on('will-navigate', (ereignis) => ereignis.preventDefault());
  fenster.webContents.on('before-input-event', zoomen);
  fenster.webContents.on('did-finish-load', () => fenster.webContents.setZoomLevel(einstellungen.zoom));
  fenster.once('ready-to-show', () => fenster.show());
  fenster.loadFile(path.join(__dirname, '..', 'ui', 'index.html'));
  // Schließen heißt: im Hintergrund weiterlaufen. Beendet wird über Knopf oder Symbol.
  fenster.on('close', (ereignis) => {
    if (!beenden) { ereignis.preventDefault(); fenster.hide(); }
  });
}

// Strg und Plus, Minus oder Null, wie im Browser. Eine Stufe sind etwa 20 Prozent.
function zoomen(ereignis, taste) {
  if (taste.type !== 'keyDown' || !(taste.control || taste.meta)) return;
  const stufen = { '+': 1, '=': 1, '-': -1, 0: 'zurück' };
  const stufe = stufen[taste.key];
  if (!stufe) return;
  ereignis.preventDefault();
  einstellungen.zoom = stufe === 'zurück' ? 0 : Math.min(5, Math.max(-2, einstellungen.zoom + stufe));
  fenster.webContents.setZoomLevel(einstellungen.zoom);
  einstellungenSichern();
}

// Bilder des unsichtbaren Browsers für das Zuschauen, höchstens fünf je Sekunde.
// Sie entstehen ohnehin; die Messung merkt nichts davon. Das jeweils letzte Bild
// wird nachgereicht, damit keine halb aufgebaute Seite stehen bleibt.
let wartendesBild = null;
let bildwecker = null;

function bildZeigen(bild) {
  wartendesBild = bild;
  if (bildwecker) return;
  bildwecker = setTimeout(() => {
    bildwecker = null;
    const aktuelles = wartendesBild;
    wartendesBild = null;
    if (!aktuelles || !lauf || !einstellungen.zuschauen) return;
    if (!fenster || fenster.isDestroyed() || !fenster.isVisible()) return;
    fenster.webContents.send('bild', aktuelles.toJPEG(70));
  }, 200);
}

// --- Messen ---------------------------------------------------------------
async function messen(art, ausloeser) {
  if (lauf) return;
  Object.assign(stand, { phase: 'start', nummer: 0, anzahl: 0, begriff: null, suchen: [], meldung: null, art, begriffe: null });
  lauf = new Lauf({
    art, ausloeser, einstellungen: messplan, ordner: einstellungen.ordner, station: verbindung.station || einstellungen.station, verbindung,
    kennung: browserkennung(app.userAgentFallback), browser: `chromium ${process.versions.chrome} electron ${process.versions.electron}`,
    appversion: app.getVersion(), basis: testseite || undefined, beiBild: bildZeigen,
    beiStand: ({ suchen, ...neu }) => {
      Object.assign(stand, neu);
      if (suchen) stand.suchen.push(...suchen.map(({ begriff, status, sichtbar, reihe, fehler }) => ({ begriff, status, sichtbar, reihe, fehler })));
      aktualisieren();
    },
  });
  aktualisieren();
  try {
    const protokoll = await lauf.starten();
    einstellungen.letzterLauf = {
      beendet: protokoll.beendet, ergebnis: protokoll.ergebnis, art,
      ok: protokoll.suchen.filter((suche) => suche.status === 'ok').length, gesamt: protokoll.suchen.length,
    };
    if (protokoll.ergebnis === 'gesperrt') {
      einstellungen.gesperrtBis = new Date(Date.now() + SPERRPAUSE_STUNDEN * 3600000).toISOString();
      stand.meldung = 'YouTube hat eine Sicherheitsabfrage gezeigt. Die App umgeht sie nicht und macht einen Tag Pause.';
    }
  } catch (fehler) {
    stand.meldung = `Die Messung ist fehlgeschlagen: ${fehler.message}`;
  }
  lauf = null;
  stand.phase = 'bereit';
  stand.begriff = null;
  einstellungenSichern();
  planen();
}

// --- Zeitplan -------------------------------------------------------------
function planen() {
  clearTimeout(wecker);
  termin = null;
  if (einstellungen.automatik) {
    const letzter = einstellungen.letzteAutomatik ? new Date(einstellungen.letzteAutomatik) : null;
    const gesperrt = einstellungen.gesperrtBis ? new Date(einstellungen.gesperrtBis) : null;
    const ab = gesperrt && gesperrt > new Date() ? gesperrt : new Date();
    termin = naechsterTermin(ab, letzter);
    wecker = setTimeout(automatischMessen, termin - Date.now());
  }
  aktualisieren();
}

function automatischMessen() {
  if (!einstellungen.automatik || lauf) return planen();
  // Der Rechner hat geschlafen und den Termin um mehr als zehn Minuten verpasst
  if (termin && Date.now() - termin > 10 * 60000) return planen();
  if (powerMonitor.isOnBatteryPower()) {  // Akku schonen, in 20 Minuten erneut sehen
    termin = new Date(Date.now() + 20 * 60000);
    wecker = setTimeout(automatischMessen, 20 * 60000);
    return aktualisieren();
  }
  einstellungen.letzteAutomatik = new Date().toISOString();
  einstellungenSichern();
  messen('messung', 'automatisch');
}

function automatikSetzen(an) {
  einstellungen.automatik = !!an;
  einstellungenSichern();
  planen();
}

// Nach einem Update läuft im Hintergrund noch die alte Fassung weiter. Sobald
// das Programm auf der Platte ein anderes ist, startet sich die App neu.
function programmstand() {
  if (!app.isPackaged) return null;
  try {
    const { ino, mtimeMs, size } = originalFs.statSync(path.join(process.resourcesPath, 'app.asar'));
    return `${ino}-${mtimeMs}-${size}`;
  } catch {
    return null;  // wird gerade ausgetauscht
  }
}
const programmBeimStart = programmstand();
let programmZuletzt = programmBeimStart;

function nachUpdateNeustarten() {
  const jetzt = programmstand();
  const fertig = jetzt && jetzt === programmZuletzt;  // zweimal gleich: Installation ist durch
  programmZuletzt = jetzt;
  if (lauf || beenden || !fertig || jetzt === programmBeimStart) return;
  const sichtbar = fenster && !fenster.isDestroyed() && fenster.isVisible();
  app.relaunch({ args: process.argv.slice(1).filter((wert) => wert !== '--im-hintergrund').concat(sichtbar ? [] : ['--im-hintergrund']) });
  ganzBeenden();
}

async function ganzBeenden() {
  if (beenden) return;
  beenden = true;
  if (lauf) {
    lauf.abbrechen('beendet');
    await new Promise((weiter) => setTimeout(weiter, 400));  // Protokoll sichern lassen
  }
  app.quit();
}

// --- Start ----------------------------------------------------------------
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    fensterZeigen();
    nachUpdateNeustarten();
    setTimeout(nachUpdateNeustarten, 1500);
  });
  app.on('window-all-closed', () => { /* läuft im Hintergrund weiter */ });
  app.on('before-quit', () => { beenden = true; });

  app.whenReady().then(() => {
    app.setAppUserModelId('de.schieflage-check.app');
    Menu.setApplicationMenu(process.platform === 'darwin' ? Menu.buildFromTemplate([{ role: 'appMenu' }, { role: 'editMenu' }]) : null);
    session.defaultSession.setSpellCheckerEnabled(false);
    einstellungenLaden();
    verbindung = new Verbindung({ profil: app.getPath('userData'), holen: (...a) => net.fetch(...a), server: testserver, beiAenderung: aktualisieren });
    try {
      symbol = new Tray(nativeImage.createFromPath(path.join(__dirname, '..', 'build', 'leiste.png')));
      symbol.on('click', fensterZeigen);
    } catch (fehler) {
      console.error('Kein Leistensymbol möglich:', fehler.message);
    }
    ipcMain.handle('stand', zustand);
    ipcMain.handle('messen', () => { messen('messung', 'von Hand'); });
    ipcMain.handle('vergleichen', () => { messen('vergleich', 'von Hand'); });
    ipcMain.handle('abbrechen', () => { if (lauf) lauf.abbrechen(); });
    ipcMain.handle('automatik', (_, an) => automatikSetzen(an));
    ipcMain.handle('zuschauen', (_, an) => { einstellungen.zuschauen = !!an; einstellungenSichern(); aktualisieren(); });
    ipcMain.handle('ordner-zeigen', () => { fs.mkdirSync(einstellungen.ordner, { recursive: true }); shell.openPath(einstellungen.ordner); });
    ipcMain.handle('ordner-waehlen', async () => {
      if (lauf) return;
      const wahl = await dialog.showOpenDialog(fenster, {
        title: 'Ordner für die Messungen', defaultPath: einstellungen.ordner,
        properties: ['openDirectory', 'createDirectory'],
      });
      if (wahl.canceled || !wahl.filePaths[0]) return;
      einstellungen.ordner = wahl.filePaths[0];
      einstellungenSichern();
      aktualisieren();
    });
    ipcMain.handle('anmelden', async (_, { einladung, region }) => {
      try {
        await verbindung.anmelden(String(einladung), String(region));
        aktualisieren();
        return null;
      } catch (fehler) {
        if (fehler.grund === 'einladung') return 'Dieser Einladungscode gilt nicht oder wurde schon benutzt.';
        return fehler.status ? `Der Server hat abgelehnt (${fehler.grund || fehler.status}).` : 'Der Server ist gerade nicht erreichbar.';
      }
    });
    ipcMain.handle('hinweis-gelesen', () => { einstellungen.hinweisGelesen = true; einstellungenSichern(); aktualisieren(); });
    ipcMain.handle('abmelden', async () => {
      const { response } = await dialog.showMessageBox(fenster, {
        type: 'question', buttons: ['Teilnahme beenden', 'Abbrechen'], defaultId: 1, cancelId: 1,
        message: 'Teilnahme beenden?',
        detail: 'Der Server löscht deinen Namen und dein Bundesland und nimmt nichts mehr von dieser Station an. '
          + 'Schon gelieferte Suchergebnisse bleiben ohne deinen Namen erhalten. '
          + 'Zum Wiedereinstieg brauchst du einen neuen Einladungscode.',
      });
      if (response !== 0) return;
      try {
        await verbindung.abmelden();
        stand.meldung = 'Deine Teilnahme ist beendet. Gemessen wird nur noch für dich auf diesem Rechner.';
      } catch (fehler) {
        verbindung.merken(fehler);
        stand.meldung = `Das Abmelden hat nicht geklappt. ${verbindung.fehler}`;
      }
      aktualisieren();
    });
    ipcMain.handle('senden', (_, an) => { verbindung.sendenSetzen(an); aktualisieren(); });
    ipcMain.handle('beenden', () => ganzBeenden());
    powerMonitor.on('suspend', () => { if (lauf) lauf.abbrechen('durch Ruhezustand unterbrochen'); });
    powerMonitor.on('resume', () => { planen(); verbindung.leeren(); });
    console.log(`Schieflage-Check ${app.getVersion()} · Messversion ${messversion()} · ${isoBerlin()}`);
    planen();
    if (!process.argv.includes('--im-hintergrund')) fensterZeigen();
    setInterval(nachUpdateNeustarten, 20000);
    verbindung.leeren();
    if (testseite && parameter('testlauf')) {
      const vorher = testserver && parameter('testcode') ? verbindung.anmelden(parameter('testcode'), 'Hessen') : Promise.resolve();
      vorher.catch((fehler) => console.log('Anmeldung:', fehler.message))
        .then(() => messen(parameter('testlauf') === 'vergleich' ? 'vergleich' : 'messung', 'Test'))
        .then(() => new Promise((weiter) => setTimeout(weiter, 1500))).then(ganzBeenden);
    }
  });
}
