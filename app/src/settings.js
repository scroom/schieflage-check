// Settings of the app on this computer.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { readJson, writeSafely } = require('./files');

// Names used up to version 0.3; see readOldSettings
const OLD_NAMES = {
  station: 'station', ordner: 'folder', automatik: 'automatic', zuschauen: 'watch', zoom: 'zoom',
  hinweisGelesen: 'noticeRead', letzteAutomatik: 'lastAutomatic', gesperrtBis: 'pausedUntil',
};

class Settings {
  constructor(folder) {
    this.file = path.join(folder, 'settings.json');
    const { value, damaged } = readJson(this.file);
    this.damaged = damaged;
    this.values = {
      station: `station-${crypto.randomBytes(3).toString('hex')}`,  // name until the server gives one
      folder: path.join(folder, 'measurements'),
      automatic: false, watch: true, zoom: 0, noticeRead: false,
      lastAutomatic: null,  // start of the last automatic measurement
      pausedUntil: null,    // after a security check
      lastRun: null,        // { finished, outcome, ok, count }
      ...(value || this.readOldSettings(path.join(folder, 'einstellungen.json'))),
    };
    this.save();
  }

  readOldSettings(file) {
    if (!fs.existsSync(file)) return {};
    const old = readJson(file).value || {};
    return Object.fromEntries(Object.entries(OLD_NAMES).filter(([name]) => name in old).map(([name, now]) => [now, old[name]]));
  }

  update(changes) {
    Object.assign(this.values, changes);
    this.save();
  }

  save() {
    writeSafely(this.file, JSON.stringify(this.values, null, 1));
  }
}

module.exports = { Settings };
