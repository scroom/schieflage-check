// After an update the old version is still running in the background. As soon as the
// program on the disk is a different one, the app restarts itself.
const { app } = require('electron');
const originalFs = require('original-fs');  // sees the program archive as a file
const path = require('path');

const CHECK_EVERY = 20000;

function programOnDisk() {
  if (!app.isPackaged) return null;
  try {
    const { ino, mtimeMs, size } = originalFs.statSync(path.join(process.resourcesPath, 'app.asar'));
    return `${ino}-${mtimeMs}-${size}`;
  } catch {
    return null;  // is being replaced right now
  }
}

/** Calls restart() as soon as an update is complete. mayRestart() is asked first. */
function watchForUpdates({ mayRestart, restart }) {
  const atStart = programOnDisk();
  let last = atStart;
  const check = () => {
    const now = programOnDisk();
    const complete = now && now === last;  // the same twice: the installation has finished
    last = now;
    if (complete && now !== atStart && mayRestart()) restart();
  };
  setInterval(check, CHECK_EVERY);
  return check;
}

module.exports = { watchForUpdates };
