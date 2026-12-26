// Vier Zeitfenster am Tag, in jedem eine Messung zu einer zufälligen Minute.
// Verpasste Fenster werden nicht nachgeholt: Verglichen werden nur Messungen
// verschiedener Stationen aus demselben Fenster.
const crypto = require('crypto');

const FENSTER_STUNDEN = 6;

function fensterVon(datum) {
  const beginn = new Date(datum);
  beginn.setHours(Math.floor(beginn.getHours() / FENSTER_STUNDEN) * FENSTER_STUNDEN, 0, 0, 0);
  const ende = new Date(beginn);
  ende.setHours(beginn.getHours() + FENSTER_STUNDEN);
  return { beginn, ende };
}

/** Nächster Termin. letzter = Beginn der letzten automatischen Messung oder null.
 *  Eine Messung dauert einige Minuten, deshalb endet die Auslosung 15 Minuten vor Schluss. */
function naechsterTermin(jetzt, letzter, zufall = () => crypto.randomInt(1000000) / 1000000) {
  let { beginn, ende } = fensterVon(jetzt);
  const schonGemessen = letzter && letzter >= beginn;
  const reserve = 15 * 60000;
  if (schonGemessen || ende - jetzt < reserve + 60000) {
    ({ beginn, ende } = fensterVon(ende));
  }
  const von = Math.max(beginn.getTime(), jetzt.getTime() + 60000);
  return new Date(von + zufall() * (ende.getTime() - reserve - von));
}

module.exports = { naechsterTermin, fensterVon };
