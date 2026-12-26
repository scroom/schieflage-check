// Texts of the app. Each language is one file in locales/ with the same keys.
const fs = require('fs');
const path = require('path');

const FOLDER = path.join(__dirname, '..', 'locales');
const FALLBACK = 'en';

/** wanted: languages of the system in order of preference, for example ['de-DE', 'en']. */
function loadTexts(wanted) {
  const available = fs.readdirSync(FOLDER).map((name) => path.basename(name, '.json'));
  const language = wanted.map((tag) => tag.slice(0, 2).toLowerCase()).find((tag) => available.includes(tag)) || FALLBACK;
  return { language, ...JSON.parse(fs.readFileSync(path.join(FOLDER, `${language}.json`), 'utf8')) };
}

/** Fills {placeholders}. The user interface has the same function (ui/texts.js). */
function format(text, values = {}) {
  return text.replace(/\{(\w+)\}/g, (_match, name) => values[name] ?? '');
}

module.exports = { loadTexts, format };
