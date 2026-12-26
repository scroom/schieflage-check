// Symbol in the system's status bar with a small menu.
const { Menu, Tray, nativeImage } = require('electron');
const path = require('path');

class TrayIcon {
  /** actions: { open, measure, cancel, setAutomatic, quit }; texts: see locales/ */
  constructor({ texts, actions }) {
    Object.assign(this, { texts, actions });
    try {
      this.tray = new Tray(nativeImage.createFromPath(path.join(__dirname, '..', 'build', 'tray.png')));
      this.tray.on('click', actions.open);
    } catch (error) {
      console.error('No status bar symbol possible:', error.message);
    }
  }

  update({ summary, running, automatic }) {
    if (!this.tray) return;
    const { texts, actions } = this;
    this.tray.setToolTip(`Schieflage-Check – ${summary}`);
    this.tray.setContextMenu(Menu.buildFromTemplate([
      { label: summary, enabled: false },
      { type: 'separator' },
      { label: texts.tray_open, click: actions.open },
      running ? { label: texts.tray_cancel, click: actions.cancel } : { label: texts.measure_now, click: actions.measure },
      { label: texts.automatic, type: 'checkbox', checked: automatic, click: () => actions.setAutomatic(!automatic) },
      { type: 'separator' },
      { label: texts.quit, click: actions.quit },
    ]));
  }
}

module.exports = { TrayIcon };
