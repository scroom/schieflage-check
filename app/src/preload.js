const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('app', {
  stand: () => ipcRenderer.invoke('stand'),
  tun: (befehl, wert) => {
    const erlaubt = ['messen', 'vergleichen', 'abbrechen', 'automatik', 'zuschauen', 'ordner-zeigen', 'ordner-waehlen', 'beenden', 'anmelden', 'senden', 'abmelden', 'hinweis-gelesen'];
    return erlaubt.includes(befehl) ? ipcRenderer.invoke(befehl, wert) : null;
  },
  beiStand: (funktion) => ipcRenderer.on('stand', (_, stand) => funktion(stand)),
  beiBild: (funktion) => ipcRenderer.on('bild', (_, bild) => funktion(bild)),
});
