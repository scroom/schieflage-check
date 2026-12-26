// Ein Lauf: alle Suchbegriffe nacheinander, mit Pausen, Wiederholung und Protokoll.
const crypto = require('crypto');
const path = require('path');
const { sucheMessen, isoBerlin, berlin, warten } = require('./messung');
const { planUebernehmen } = require('./verbindung');
const { sicherSchreiben } = require('./dateien');
const { messversion } = require('./messversion');

function mischen(liste) {
  const neu = [...liste];
  for (let i = neu.length - 1; i > 0; i--) {
    const j = crypto.randomInt(i + 1);
    [neu[i], neu[j]] = [neu[j], neu[i]];
  }
  return neu;
}

class Lauf {
  /** optionen: { art: 'messung'|'vergleich', ausloeser, einstellungen, ordner, station,
   *              kennung, browser, appversion, basis, verbindung, beiStand, beiBild } */
  constructor(optionen) {
    Object.assign(this, optionen);
    this.abgebrochen = false;
    this.abbruch = new Promise((_, fehler) => { this._abbrechen = fehler; });
    this.abbruch.catch(() => {});
  }

  abbrechen(grund = 'abgebrochen') {
    if (this.abgebrochen) return;
    this.abgebrochen = grund;
    this._abbrechen(new Error(`Lauf ${grund}`));
  }

  async pause(sekunden) {
    await Promise.race([warten(sekunden * 1000), this.abbruch]).catch(() => {});
  }

  speichern() {
    const ziel = path.join(this.ordner, 'laeufe', `${this.protokoll.lauf.replace(/:/g, '')}.json`);
    sicherSchreiben(ziel, JSON.stringify(this.protokoll, null, 1));
  }

  async starten() {
    // Angemeldete Stationen holen sich vorher einen Auftrag mit Begriffen und
    // Reihenfolge. Ohne Verbindung gilt der eingebaute Plan.
    const auftrag = await Promise.race([this.verbindung.auftrag(this.art), this.abbruch.catch(() => null)]);
    const plan = planUebernehmen(this.einstellungen, auftrag);
    const auftraege = plan ? plan.suchen : mischen(Object.entries(this.einstellungen.begriffe)
      .flatMap(([satz, begriffe]) => begriffe.map((begriff) => ({ satz, begriff }))));
    if (plan) this.einstellungen = plan.einstellungen;
    this.beiStand({ begriffe: auftraege.map((a) => a.begriff) });
    const b = berlin();
    this.protokoll = {
      format: 1, lauf: `${b.tag}T${b.zeit}_${this.station}`, art: this.art,
      ausloeser: this.ausloeser, begonnen: isoBerlin(), beendet: null, ergebnis: 'läuft',
      auftrag: plan ? auftrag.auftrag : null, planmaessig: plan ? !!auftrag.planmaessig : false,
      station: this.station, appversion: this.appversion, messversion: messversion(),
      browser: this.browser, kennung: this.kennung,
      system: `${process.platform} ${process.arch}`,
      einstellungen: this.einstellungen, suchen: [],
    };
    this.speichern();
    let ergebnis = 'vollständig';

    for (const [nummer, { satz, begriff }] of auftraege.entries()) {
      if (nummer > 0) {
        const [von, bis] = this.einstellungen.pause_sekunden;
        this.beiStand({ phase: 'pause', nummer, anzahl: auftraege.length, begriff });
        await this.pause(von + Math.random() * (bis - von));
      }
      if (this.abgebrochen) break;
      this.beiStand({ phase: 'suche', nummer, anzahl: auftraege.length, begriff });
      const suchen = this.art === 'vergleich'
        ? await this.vergleichen(begriff) : [await this.messen(begriff)];
      this.uebertragen(satz, suchen);
      this.protokoll.suchen.push(...suchen.map(({ daten, ...suche }) => ({ satz, ...suche })));
      this.speichern();
      this.beiStand({ phase: 'fertig', nummer: nummer + 1, anzahl: auftraege.length, begriff, suchen });
      if (suchen.some((suche) => suche.status === 'captcha')) {
        ergebnis = 'gesperrt';  // Sperrseiten werden nicht umgangen
        break;
      }
    }
    if (this.abgebrochen) ergebnis = this.abgebrochen;
    this.protokoll.beendet = isoBerlin();
    this.protokoll.ergebnis = ergebnis;
    this.speichern();
    return this.protokoll;
  }

  // Je Suche ein Paket, sofort nach der Messung. Dateinamen und Ordner dieses
  // Rechners bleiben draußen.
  uebertragen(satz, suchen) {
    if (this.abgebrochen) return;
    const { lauf, auftrag, art, appversion, messversion: version, browser, kennung, system } = this.protokoll;
    for (const { daten, rohdaten, sichtbarkeit, bildschirmfoto, reihe, ...suche } of suchen) {
      const paket = { format: 1, lauf, auftrag, art, satz, reihe: reihe || '-', appversion, messversion: version,
        browser, kennung, system, suche, ...(daten || { seitendaten: null, sichtbarkeit: null, bild_sha256: null }) };
      try {
        this.verbindung.einreihen(paket, bildschirmfoto && path.join(this.ordner, bildschirmfoto), this.ordner);
      } catch (fehler) {
        console.error('Paket nicht eingereiht:', fehler.message);
      }
    }
  }

  einzeln(begriff, zusatz) {
    return sucheMessen({ begriff, ordner: this.ordner, station: this.station,
      einstellungen: this.einstellungen, kennung: this.kennung, basis: this.basis,
      abbruch: this.abbruch, ...zusatz });
  }

  async messen(begriff) {
    let suche = await this.einzeln(begriff, { modus: 'unsichtbar', beiBild: this.beiBild });
    suche.versuche = 1;
    if (suche.status === 'error' && !this.abgebrochen) {
      await this.pause(this.einstellungen.pause_nach_fehler_sekunden);
      if (!this.abgebrochen) {
        suche = await this.einzeln(begriff, { modus: 'unsichtbar', beiBild: this.beiBild });
        suche.versuche = 2;
      }
    }
    return suche;
  }

  // Drei gleichzeitige Suchen: unsichtbar und zweimal sichtbar. Der Unterschied
  // der beiden sichtbaren zeigt, wie stark YouTube von sich aus schwankt.
  async vergleichen(begriff) {
    return Promise.all([
      this.einzeln(begriff, { modus: 'unsichtbar', kuerzel: 'u', beiBild: this.beiBild }),
      this.einzeln(begriff, { modus: 'sichtbar', kuerzel: 's1', platz: { x: 40, y: 40 } }),
      this.einzeln(begriff, { modus: 'sichtbar', kuerzel: 's2', platz: { x: 160, y: 120 } }),
    ]).then((suchen) => suchen.map((suche, i) => ({ ...suche, reihe: ['u', 's1', 's2'][i] })));
  }
}

module.exports = { Lauf };
