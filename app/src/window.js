// The app's own window: opening, zoom and the live picture of the hidden browser.
const { BrowserWindow } = require('electron');
const path = require('path');

const FRAME_INTERVAL = 200;  // milliseconds, at most five pictures a second
const ZOOM_STEPS = { '+': 1, '=': 1, '-': -1 };

class AppWindow {
  /** options: { settings, isQuitting } */
  constructor({ settings, isQuitting }) {
    Object.assign(this, { settings, isQuitting });
    this.window = null;
    this.frame = null;
  }

  get exists() { return !!this.window && !this.window.isDestroyed(); }

  get visible() { return this.exists && this.window.isVisible(); }

  show() {
    if (this.exists) {
      this.window.show();
      this.window.focus();
      return;
    }
    this.window = new BrowserWindow({
      width: 1040, height: 760, minWidth: 560, minHeight: 480, title: 'Schieflage-Check', show: false,
      icon: path.join(__dirname, '..', 'build', 'icon.png'),
      webPreferences: { preload: path.join(__dirname, 'preload.js'), sandbox: true, contextIsolation: true, nodeIntegration: false, spellcheck: false },
    });
    this.window.setMenuBarVisibility(false);
    const page = this.window.webContents;
    page.setWindowOpenHandler(() => ({ action: 'deny' }));
    page.on('will-navigate', (event) => event.preventDefault());
    page.on('before-input-event', (event, key) => this.zoom(event, key));
    page.on('did-finish-load', () => page.setZoomLevel(this.settings.values.zoom));
    this.window.once('ready-to-show', () => this.window.show());
    this.window.loadFile(path.join(__dirname, '..', 'ui', 'index.html'));
    // Closing means: keep running in the background
    this.window.on('close', (event) => {
      if (this.isQuitting()) return;
      event.preventDefault();
      this.window.hide();
    });
  }

  send(channel, content) {
    if (this.exists) this.window.webContents.send(channel, content);
  }

  /** Ctrl and plus, minus or zero, as in a browser. */
  zoom(event, { type, control, meta, key }) {
    const step = ZOOM_STEPS[key];
    if (type !== 'keyDown' || !(control || meta) || !(step || key === '0')) return;
    event.preventDefault();
    this.settings.update({ zoom: step ? Math.min(5, Math.max(-2, this.settings.values.zoom + step)) : 0 });
    this.window.webContents.setZoomLevel(this.settings.values.zoom);
  }

  /** Shows a frame of the hidden browser. The frames exist anyway, the measurement
   *  does not notice. The last one is always shown, so that no half-built page stays. */
  showFrame(frame) {
    const waiting = this.frame !== null;
    this.frame = frame;
    if (waiting) return;
    setTimeout(() => {
      if (this.visible && this.settings.values.watch) this.send('frame', this.frame.toJPEG(70));
      this.frame = null;
    }, FRAME_INTERVAL);
  }
}

module.exports = { AppWindow };
