// Prüft die Teile der App, die ohne Browserfenster laufen.   node --test tests/test_app.js
const test = require('node:test');
const gleich = require('node:assert/strict');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { sicherSchreiben, jsonLesen } = require('../src/dateien');
const { Verbindung, planUebernehmen, sha256 } = require('../src/verbindung');
const { naechsterTermin, fensterVon } = require('../src/zeitplan');

const ordner = () => fs.mkdtempSync(path.join(os.tmpdir(), 'schieflage-'));
const warten = (ms) => new Promise((weiter) => setTimeout(weiter, ms));
const x = (schluessel) => Buffer.from(schluessel.export({ format: 'jwk' }).x, 'base64url').toString('base64');

// Nachgebauter Server: quittiert alles; antwort() kann eine andere Antwort vorgeben
function aufbau({ antwort = () => null, falscheQuittung = false } = {}) {
  const profil = ordner();
  const station = crypto.generateKeyPairSync('ed25519');
  const server = crypto.generateKeyPairSync('ed25519');
  const anfragen = [];
  sicherSchreiben(path.join(profil, 'teilnahme.json'), JSON.stringify({ station: 'station-1', senden: true,
    schluessel: station.privateKey.export({ type: 'pkcs8', format: 'pem' }), serverschluessel: x(server.publicKey) }));
  const holen = async (adresse, { body, headers }) => {
    anfragen.push({ pfad: new URL(adresse).pathname, body, headers });
    const vorgabe = antwort(new URL(adresse).pathname, anfragen.length);
    if (vorgabe instanceof Error) throw vorgabe;
    if (vorgabe) return { ok: false, status: vorgabe.status, json: async () => vorgabe };
    const q = { nr: anfragen.length, kette: 'k', empfangen: 'e', sha256: sha256(body), bild_erwuenscht: false };
    q.unterschrift = crypto.sign(null, Buffer.from(`${falscheQuittung ? 99 : q.nr}|k|e|${q.sha256}`), server.privateKey).toString('base64');
    return { ok: true, status: 200, json: async () => q };
  };
  const neu = () => new Verbindung({ profil, holen, server: 'http://test', beiAenderung() {} });
  return { profil, anfragen, neu, station };
}

test('Einstellungen: halbe Datei wird beiseitegelegt und gemeldet, nicht überschrieben', () => {
  const datei = path.join(ordner(), 'einstellungen.json');
  gleich.deepEqual(jsonLesen(datei), { wert: null, beschaedigt: false });
  sicherSchreiben(datei, '{"ordner":"/daten"}');
  gleich.deepEqual(jsonLesen(datei).wert, { ordner: '/daten' });
  fs.writeFileSync(datei, '{"ordner":"/da');
  gleich.deepEqual(jsonLesen(datei), { wert: null, beschaedigt: true });
  gleich.equal(fs.readFileSync(`${datei}.beschaedigt`, 'utf8'), '{"ordner":"/da');
});

test('Anfragen sind mit dem Stationsschlüssel unterschrieben', async () => {
  const { anfragen, neu, station } = aufbau();
  await neu().json('/api/v1/auftrag', { art: 'messung' });
  const { pfad, body, headers } = anfragen[0];
  const nachricht = `POST\n${pfad}\n${headers['X-Zeit']}\n${sha256(body)}`;
  gleich.ok(crypto.verify(null, Buffer.from(nachricht), station.publicKey, Buffer.from(headers['X-Signatur'], 'base64')));
});

test('Beschädigte Notiz hält die Warteschlange nicht auf', async () => {
  const { profil, neu } = aufbau();
  fs.mkdirSync(path.join(profil, 'ausgang'));
  fs.writeFileSync(path.join(profil, 'ausgang', '1-a.json.gz'), 'x');
  fs.writeFileSync(path.join(profil, 'ausgang', '1-a.notiz'), '{"bild');
  const v = neu();
  v.einreihen({ a: 1 }, null, profil);
  await warten(100);
  gleich.equal(v.wartend().length, 0);
  gleich.equal(v.stand().gesendet, 2);
  gleich.equal(fs.readFileSync(path.join(profil, 'quittungen.jsonl'), 'utf8').trim().split('\n').length, 2);
});

test('Ohne Netz bleibt das Paket liegen und die Meldung nennt das Netz', async () => {
  const { profil, neu } = aufbau({ antwort: () => new Error('net::ERR_CONNECTION_REFUSED') });
  const v = neu();
  v.einreihen({ a: 1 }, null, profil);
  await warten(100);
  clearTimeout(v.wecker);
  gleich.equal(v.wartend().length, 1);
  gleich.match(v.fehler, /nicht erreichbar/);
});

test('Endgültig abgelehntes Paket wird aufgehoben und hält nicht auf', async () => {
  const { profil, neu } = aufbau({ antwort: (_, n) => (n === 1 ? { status: 400, fehler: 'paket_unlesbar' } : null) });
  const v = neu();
  v.einreihen({ a: 1 }, null, profil);
  v.einreihen({ a: 2 }, null, profil);
  await warten(100);
  gleich.equal(v.wartend().length, 0);
  gleich.equal(fs.readdirSync(path.join(profil, 'abgelehnt')).length, 1);
  gleich.equal(v.stand().gesendet, 1);
});

test('Gefälschte Quittung wird nicht angenommen', async () => {
  const { profil, neu } = aufbau({ falscheQuittung: true });
  const v = neu();
  v.einreihen({ a: 1 }, null, profil);
  await warten(100);
  clearTimeout(v.wecker);
  gleich.equal(v.wartend().length, 1);
  gleich.equal(v.stand().gesendet, 0);
});

test('Falsch gehende Uhr: zweiter Versuch mit der Zeit des Servers', async () => {
  const { anfragen, neu } = aufbau({ antwort: (_, n) => (n === 1 ? { status: 401, fehler: 'uhrzeit', serverzeit: '2030-01-01T00:00:00Z' } : null) });
  await neu().json('/api/v1/auftrag', {});
  gleich.equal(anfragen.length, 2);
  gleich.match(anfragen[1].headers['X-Zeit'], /^2030-01-01T00:00/);
});

test('Abmelden vergisst Schlüssel und Ungesendetes, aber erst nach Zusage des Servers', async () => {
  let erreichbar = false;
  const { profil, neu } = aufbau({ antwort: () => (erreichbar ? null : new Error('net::ERR_FAILED')) });
  const v = neu();
  v.einreihen({ a: 1 }, null, profil);
  await warten(50);
  await gleich.rejects(v.abmelden());
  gleich.ok(v.aktiv && fs.existsSync(path.join(profil, 'teilnahme.json')));
  erreichbar = true;
  await v.abmelden();
  gleich.equal(v.station, null);
  gleich.equal(v.wartend().length, 0);
  gleich.ok(!fs.existsSync(path.join(profil, 'teilnahme.json')));
});

test('Der Server kann nur Begriffe und Pausen vorgeben, in Grenzen', () => {
  const messplan = { fenster: { breite: 1366 }, pause_sekunden: [8, 25] };
  const plan = planUebernehmen(messplan, { auftrag: 'a'.repeat(32), plan: 'p', suchen: [
    { satz: 'T', begriff: 'Politik' }, { satz: 'T', begriff: 'x' }, { satz: 'T', begriff: 'a\nb' }, { satz: 'T', begriff: 7 }],
    einstellungen: { pause_sekunden: [0, 0], top_n: 500, min_treffer: 10, fenster: { breite: 1 } } });
  gleich.deepEqual(plan.suchen, [{ satz: 'T', begriff: 'Politik' }]);
  gleich.deepEqual(plan.einstellungen.pause_sekunden, [5, 5]);
  gleich.equal(plan.einstellungen.top_n, 30);
  gleich.equal(plan.einstellungen.fenster.breite, 1366);
  gleich.equal(planUebernehmen(messplan, { auftrag: 'kurz', suchen: [{ begriff: 'Politik' }] }), null);
});

test('Zeitplan: ein Termin je Fenster, kurz vor Schluss erst im nächsten', () => {
  const um = (h, m) => new Date(2027, 2, 1, h, m);
  for (let i = 0; i < 200; i++) {
    const termin = naechsterTermin(um(13, 0), null);
    gleich.ok(termin >= um(13, 0) && termin <= um(17, 45));
    gleich.ok(naechsterTermin(um(13, 0), um(12, 30)) >= um(18, 0));  // im Fenster schon gemessen
    gleich.ok(naechsterTermin(um(17, 50), null) >= um(18, 0));
  }
  gleich.equal(fensterVon(um(17, 59)).beginn.getHours(), 12);
});

test('Der Messplan des Servers lässt genau diese App-Fassung zu', (t) => {
  const datei = ['../../server/plan.json', '../../../server/plan.json'].map((ort) => path.join(__dirname, ort)).find(fs.existsSync);
  if (!datei) return t.skip('Server-Quelltext nicht gefunden');
  // Sonst würden alle neuen Messungen als "version_unbekannt" aussortiert
  const { messversion } = require('../src/messversion');
  gleich.ok(JSON.parse(fs.readFileSync(datei, 'utf8')).messversionen.includes(messversion()), `fehlt in ${datei}: ${messversion()}`);
});
