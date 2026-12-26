// Dateien so schreiben und lesen, dass ein Absturz nichts zerstört.
const fs = require('fs');
const path = require('path');

/** Schreibt erst daneben und benennt dann um: Es gibt immer entweder die alte
 *  oder die neue Fassung, nie eine halbe. */
function sicherSchreiben(datei, inhalt, rechte = 0o644) {
  fs.mkdirSync(path.dirname(datei), { recursive: true });
  const entwurf = `${datei}.neu`;
  const griff = fs.openSync(entwurf, 'w', rechte);
  try {
    fs.writeFileSync(griff, inhalt);
    fs.fsyncSync(griff);
  } finally {
    fs.closeSync(griff);
  }
  fs.renameSync(entwurf, datei);
}

/** Liest eine JSON-Datei. Fehlt sie, ist das Ergebnis null. Eine beschädigte
 *  Datei wird beiseitegelegt statt überschrieben und über beschaedigt gemeldet. */
function jsonLesen(datei) {
  let text;
  try {
    text = fs.readFileSync(datei, 'utf8');
  } catch (fehler) {
    if (fehler.code === 'ENOENT') return { wert: null, beschaedigt: false };
    throw fehler;
  }
  try {
    return { wert: JSON.parse(text), beschaedigt: false };
  } catch {
    fs.renameSync(datei, `${datei}.beschaedigt`);
    return { wert: null, beschaedigt: true };
  }
}

module.exports = { sicherSchreiben, jsonLesen };
