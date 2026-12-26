// Verbindung zum Server: Schlüssel, Anmeldung, Aufträge, Warteschlange.
//
// Jede Nachricht ist mit dem Schlüssel dieser Station unterschrieben. Die
// Messpakete entstehen direkt aus dem Arbeitsspeicher, nicht aus den Dateien im
// Messordner; wer dort etwas ändert, ändert nur die eigene Kopie.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { sicherSchreiben, jsonLesen } = require('./dateien');

const SERVER = 'https://daten.schieflage-check.de';
// Fassung des Textes in ui/index.html, dem der Helfer zustimmt. Bei jeder
// inhaltlichen Änderung dort hochzählen; der Server speichert sie je Station.
const EINWILLIGUNG = '2026-12-26';
const NOCHMAL_MINUTEN = [1, 5, 15, 60];
const sha256 = (daten) => crypto.createHash('sha256').update(daten).digest('hex');

class Ablehnung extends Error {
  constructor(status, antwort) {
    super(antwort.fehler || `Antwort ${status}`);
    Object.assign(this, { status, grund: antwort.fehler, serverzeit: antwort.serverzeit });
  }
}

class Verbindung {
  /** optionen: { profil, holen (fetch), server, beiAenderung } */
  constructor({ profil, holen, server, beiAenderung }) {
    Object.assign(this, { profil, holen, server: server || SERVER, beiAenderung });
    this.ausgang = path.join(profil, 'ausgang');
    this.datei = path.join(profil, 'teilnahme.json');
    this.zeitversatz = 0;
    this.fehlschlaege = 0;
    this.fehler = null;
    this.neuesteApp = null;
    const { wert, beschaedigt } = jsonLesen(this.datei);
    this.teilnahme = wert;  // null: nicht angemeldet
    if (beschaedigt) this.fehler = 'Die Anmeldung dieser Station ist beschädigt. Bitte melde dich bei uns für einen neuen Einladungscode.';
  }

  get aktiv() { return !!(this.teilnahme && this.teilnahme.station && this.teilnahme.senden); }

  get station() { return this.teilnahme && this.teilnahme.station; }

  stand() {
    return {
      station: this.station || null, name: this.server.replace(/^https?:\/\//, ''), senden: this.aktiv,
      region: this.teilnahme ? this.teilnahme.region : '', wartend: this.wartend().length, fehler: this.fehler,
      gesendet: this.teilnahme ? this.teilnahme.gesendet || 0 : 0, neuesteApp: this.neuesteApp,
    };
  }

  sichern() {
    sicherSchreiben(this.datei, JSON.stringify(this.teilnahme, null, 1), 0o600);
  }

  // --- Unterschriebene Anfragen ---------------------------------------------
  async anfrage(pfad, koerper, nochmal = true) {
    const zeit = new Date(Date.now() + this.zeitversatz).toISOString();
    const nachricht = `POST\n${pfad}\n${zeit}\n${sha256(koerper)}`;
    const antwort = await this.holen(this.server + pfad, {
      method: 'POST', body: koerper, credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(60000),
      headers: {
        'Content-Type': 'application/octet-stream', 'X-Station': this.station || '', 'X-Zeit': zeit,
        'X-Signatur': crypto.sign(null, Buffer.from(nachricht), this.teilnahme.schluessel).toString('base64'),
      },
    });
    const inhalt = await antwort.json().catch(() => null);
    if (antwort.ok && inhalt) return inhalt;
    const ablehnung = new Ablehnung(antwort.status, inhalt || {});
    if (ablehnung.grund === 'uhrzeit' && ablehnung.serverzeit && nochmal) {  // Uhr dieses Rechners geht falsch
      this.zeitversatz = new Date(ablehnung.serverzeit) - Date.now();
      return this.anfrage(pfad, koerper, false);
    }
    throw ablehnung;
  }

  json(pfad, werte) {
    return this.anfrage(pfad, Buffer.from(JSON.stringify(werte)));
  }

  async anmelden(einladung, region) {
    if (this.station) return;
    if (!this.teilnahme) {
      const { privateKey } = crypto.generateKeyPairSync('ed25519');
      this.teilnahme = { schluessel: privateKey.export({ type: 'pkcs8', format: 'pem' }), station: null, senden: false, region: '' };
      this.sichern();
    }
    const oeffentlich = Buffer.from(crypto.createPublicKey(this.teilnahme.schluessel).export({ format: 'jwk' }).x, 'base64url').toString('base64');
    const antwort = await this.json('/api/v1/anmelden', {
      einladung, region, einwilligung: EINWILLIGUNG, schluessel: oeffentlich, system: `${process.platform} ${process.arch}`,
    });
    Object.assign(this.teilnahme, { station: antwort.station, serverschluessel: antwort.serverschluessel, region, senden: true });
    this.sichern();
    this.fehler = null;
  }

  /** Teilnahme beenden: Der Server entfernt Name und Bundesland und nimmt nichts
   *  mehr an. Danach vergisst auch die App ihren Schlüssel und alles Ungesendete. */
  async abmelden() {
    if (!this.station) return;
    const vorher = this.teilnahme.senden;
    this.teilnahme.senden = false;  // laufende Lieferung noch abschließen, keine neue beginnen
    while (this.sendet) await new Promise((weiter) => setTimeout(weiter, 50));
    clearTimeout(this.wecker);
    try {
      await this.json('/api/v1/abmelden', {});
    } catch (fehler) {
      this.teilnahme.senden = vorher;
      if (fehler.grund !== 'gesperrt') throw fehler;  // gesperrt: schon abgemeldet, nur die Antwort ging verloren
    }
    this.teilnahme = null;
    this.fehler = null;
    fs.rmSync(this.datei, { force: true });
    fs.rmSync(this.ausgang, { recursive: true, force: true });
  }

  sendenSetzen(an) {
    if (!this.station) return;
    this.teilnahme.senden = !!an;
    this.sichern();
    if (an) this.leeren();
  }

  /** Meldet einen Lauf vorher an. Ohne Verbindung wird trotzdem gemessen, das
   *  Ergebnis zählt dann aber nicht zur Auswertung. */
  async auftrag(art) {
    if (!this.aktiv) return null;
    try {
      const auftrag = await this.json('/api/v1/auftrag', { art });
      this.neuesteApp = auftrag.neueste_app;
      this.fehler = null;
      return auftrag;
    } catch (fehler) {
      this.merken(fehler);
      return null;
    }
  }

  // --- Warteschlange ----------------------------------------------------------
  wartend() {
    try {
      return fs.readdirSync(this.ausgang).filter((name) => name.endsWith('.json.gz')).sort();
    } catch {
      return [];
    }
  }

  einreihen(paket, bilddatei, messordner) {
    if (!this.aktiv) return;
    const name = path.join(this.ausgang, `${Date.now()}-${crypto.randomBytes(4).toString('hex')}`);
    sicherSchreiben(`${name}.notiz`, JSON.stringify({ bilddatei, messordner }));
    sicherSchreiben(`${name}.json.gz`, zlib.gzipSync(JSON.stringify(paket)));
    this.leeren();
  }

  merken(fehler) {
    fehler.lokal = !!fehler.syscall || fehler instanceof SyntaxError;  // Datei statt Netz
    this.fehler = fehler.grund === 'gesperrt' ? 'Diese Station ist gesperrt. Bitte melde dich bei uns.'
      : fehler.status ? `Der Server hat abgelehnt (${fehler.grund || fehler.status}). Die App versucht es später noch einmal.`
        : fehler.lokal ? `Auf diesem Rechner ist etwas schiefgegangen: ${fehler.message}`
          : 'Der Server ist gerade nicht erreichbar. Die Ergebnisse werden automatisch nachgeliefert.';
  }

  async leeren() {
    if (this.sendet || !this.aktiv) return;
    this.sendet = true;
    clearTimeout(this.wecker);
    try {
      for (let namen = this.wartend(); namen.length && this.aktiv; namen = this.wartend()) {
        await this.liefern(path.join(this.ausgang, namen[0].replace(/\.json\.gz$/, '')));
        this.fehler = null;
        this.fehlschlaege = 0;
        this.beiAenderung();
      }
    } catch (fehler) {
      this.merken(fehler);
      const minuten = NOCHMAL_MINUTEN[Math.min(this.fehlschlaege++, NOCHMAL_MINUTEN.length - 1)];
      this.wecker = setTimeout(() => this.leeren(), minuten * 60000);
    } finally {
      this.sendet = false;
      this.beiAenderung();
    }
  }

  async liefern(name) {
    const paket = fs.readFileSync(`${name}.json.gz`);
    // Ohne lesbare Notiz fehlt nur der Weg zum Bild; das Paket selbst ist vollständig.
    const notiz = jsonLesen(`${name}.notiz`).wert || {};
    let quittung;
    try {
      quittung = await this.anfrage('/api/v1/lieferung', paket);
    } catch (fehler) {
      // Endgültig abgelehnt: aufheben, aber die Schlange nicht aufhalten
      if (![400, 409, 413].includes(fehler.status)) throw fehler;
      const abgelehnt = path.join(this.profil, 'abgelehnt');
      fs.mkdirSync(abgelehnt, { recursive: true });
      fs.renameSync(`${name}.json.gz`, path.join(abgelehnt, `${path.basename(name)}_${fehler.grund}.json.gz`));
      fs.rmSync(`${name}.notiz`, { force: true });
      return;
    }
    this.quittungPruefen(quittung, sha256(paket));
    if (quittung.bild_erwuenscht && notiz.bilddatei && fs.existsSync(notiz.bilddatei)) {
      await this.anfrage(`/api/v1/bild/${quittung.nr}`, fs.readFileSync(notiz.bilddatei)).catch((fehler) => {
        if (!fehler.status) throw fehler;  // Netz weg: später alles noch einmal, der Server erkennt Doppeltes
      });
    }
    this.quittungAblegen(notiz.messordner, quittung);
    this.teilnahme.gesendet = (this.teilnahme.gesendet || 0) + 1;
    this.sichern();
    fs.rmSync(`${name}.json.gz`);
    fs.rmSync(`${name}.notiz`, { force: true });
  }

  quittungAblegen(messordner, quittung) {
    const zeile = `${JSON.stringify(quittung)}\n`;
    try {
      fs.appendFileSync(path.join(messordner || this.profil, 'quittungen.jsonl'), zeile);
    } catch {  // Messordner verschoben oder Laufwerk nicht eingehängt
      fs.appendFileSync(path.join(this.profil, 'quittungen.jsonl'), zeile);
    }
  }

  // Die Quittung belegt, was der Server angenommen hat. So könnten auch wir
  // Ergebnisse nicht unbemerkt nachträglich ändern.
  quittungPruefen(q, erwartet) {
    const schluessel = crypto.createPublicKey({ format: 'jwk',
      key: { kty: 'OKP', crv: 'Ed25519', x: Buffer.from(this.teilnahme.serverschluessel, 'base64').toString('base64url') } });
    const echt = q.sha256 === erwartet && crypto.verify(null, Buffer.from(`${q.nr}|${q.kette}|${q.empfangen}|${q.sha256}`),
      schluessel, Buffer.from(q.unterschrift, 'base64'));
    if (!echt) throw new Error('Quittung des Servers ist ungültig');
  }
}

// Der Server darf Begriffe und Pausen vorgeben, mehr nicht. Alles andere
// (nur YouTube, Fenstergröße, Ablauf) steht fest in der App.
function planUebernehmen(messplan, auftrag) {
  if (!auftrag) return null;
  const zahl = (wert, von, bis) => Math.min(bis, Math.max(von, Number(wert) || von));
  const e = auftrag.einstellungen || {};
  const suchen = (Array.isArray(auftrag.suchen) ? auftrag.suchen : []).slice(0, 60)
    .filter((s) => s && typeof s.begriff === 'string' && /^[^\p{C}]{2,80}$/u.test(s.begriff))
    .map((s) => ({ satz: String(s.satz || '').slice(0, 20), begriff: s.begriff }));
  if (!suchen.length || !/^[0-9a-f]{32}$/.test(auftrag.auftrag)) return null;
  const pause = Array.isArray(e.pause_sekunden) ? e.pause_sekunden : messplan.pause_sekunden;
  const von = zahl(pause[0], 5, 120);
  return {
    suchen,
    einstellungen: { ...messplan, begriffe: undefined, plan: String(auftrag.plan).slice(0, 40),
      top_n: zahl(e.top_n, 10, 30), min_treffer: zahl(e.min_treffer, 1, 30),
      pause_sekunden: [von, zahl(pause[1], von, 180)],
      pause_nach_fehler_sekunden: zahl(e.pause_nach_fehler_sekunden, 5, 300) },
  };
}

module.exports = { Verbindung, planUebernehmen, sha256 };
