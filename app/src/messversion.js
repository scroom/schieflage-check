// Fingerabdruck der Dateien, die das Messergebnis bestimmen. Er steht in jedem
// Protokoll und muss im Messplan des Servers (plan.json) freigegeben sein.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const MESSDATEIEN = ['messung.js', 'lauf.js', 'visibility.js'];

function messversion() {
  const summe = crypto.createHash('sha256');
  for (const name of MESSDATEIEN) {
    summe.update(name).update(fs.readFileSync(path.join(__dirname, name)));
  }
  return summe.digest('hex').slice(0, 10);
}

module.exports = { messversion };
