// Fingerprint of all files that determine the measurement. It is part of every
// record, and the study plan on the server must allow it (measurement_versions).
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { sharedFile } = require('./files');

const FILES = ['browser.js', 'page_scripts.js', 'search.js', 'run.js'];

function measurementVersion() {
  const digest = crypto.createHash('sha256');
  const paths = [...FILES.map((name) => path.join(__dirname, name)), sharedFile('schieflage/core', 'visibility.js')];
  for (const file of paths) digest.update(path.basename(file)).update(fs.readFileSync(file));
  return digest.digest('hex').slice(0, 10);
}

module.exports = { measurementVersion };
