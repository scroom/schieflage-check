// The only bridge between the user interface and the app.
const { contextBridge, ipcRenderer } = require('electron');

const COMMANDS = ['measure', 'compare', 'cancel', 'automatic', 'watch', 'show-folder', 'choose-folder', 'quit',
  'join', 'leave', 'sending', 'notice-read'];

contextBridge.exposeInMainWorld('app', {
  texts: () => ipcRenderer.invoke('texts'),
  state: () => ipcRenderer.invoke('state'),
  run: (command, value) => (COMMANDS.includes(command) ? ipcRenderer.invoke(command, value) : null),
  onState: (show) => ipcRenderer.on('state', (_event, state) => show(state)),
  onFrame: (show) => ipcRenderer.on('frame', (_event, frame) => show(frame)),
});
