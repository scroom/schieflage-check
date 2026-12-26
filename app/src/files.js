// Reading and writing files so that a crash destroys nothing.
const fs = require('fs');
const path = require('path');

/** Writes next to the target first and renames then: there is always either the
 *  old or the new version, never half of one. */
function writeSafely(file, content, permissions = 0o644) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const draft = `${file}.new`;
  const handle = fs.openSync(draft, 'w', permissions);
  try {
    fs.writeFileSync(handle, content);
    fs.fsyncSync(handle);
  } finally {
    fs.closeSync(handle);
  }
  fs.renameSync(draft, file);
}

/** Reads a JSON file; a missing one gives null. A damaged file is put aside
 *  instead of being overwritten, and reported as damaged. */
function readJson(file) {
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT') return { value: null, damaged: false };
    throw error;
  }
  try {
    return { value: JSON.parse(text), damaged: false };
  } catch {
    fs.renameSync(file, `${file}.damaged`);
    return { value: null, damaged: true };
  }
}

/** Files the app shares with server and analysis: in the repository they lie in
 *  their own folders, in the installed app under shared/. */
function sharedFile(folder, name) {
  const packaged = path.join(__dirname, '..', 'shared', name);
  return fs.existsSync(packaged) ? packaged : path.join(__dirname, '..', '..', folder, name);
}

module.exports = { writeSafely, readJson, sharedFile };
