// Starting point of the app: connects window, tray, schedule, runs and server.
const { app, dialog, ipcMain, Menu, net, powerMonitor, shell } = require('electron');
const fs = require('fs');
const path = require('path');
const { Automation } = require('./automation');
const { plainUserAgent } = require('./browser');
const { Connection } = require('./connection');
const { explain } = require('./errors');
const { loadTexts, format } = require('./language');
const { measurementVersion } = require('./measurement_version');
const { builtInPlan } = require('./plan');
const { Run } = require('./run');
const { Settings } = require('./settings');
const { readTestOptions } = require('./test_options');
const { TrayIcon } = require('./tray');
const { watchForUpdates } = require('./updates');
const { AppWindow } = require('./window');

const PAUSE_AFTER_SECURITY_CHECK = 24 * 3600000;

const test = readTestOptions(process.argv);
if (test.profile) app.setPath('userData', test.profile);

const plan = builtInPlan(test.plan);
app.commandLine.appendSwitch('lang', plan.market.locale);
// Keep drawing covered windows, otherwise tiles are missing in comparison runs
app.commandLine.appendSwitch('disable-backgrounding-occluded-windows');
app.commandLine.appendSwitch('disable-features', 'CalculateNativeWinOcclusion');
app.on('session-created', (session) => {  // download no dictionaries from Google
  session.setSpellCheckerLanguages([]);
  session.setSpellCheckerEnabled(false);
});

let texts, settings, connection, automation, window, tray;
let run = null;        // the run in progress
let quitting = false;
const progress = { phase: 'ready', index: 0, count: 0, term: null, terms: plan.searches.map(({ term }) => term), searches: [], message: null };

// --- State --------------------------------------------------------------------
function state() {
  const { folder, automatic, watch, noticeRead, pausedUntil, lastRun } = settings.values;
  return {
    ...progress, running: !!run, folder, automatic, watch, noticeRead, pausedUntil, lastRun,
    next: automation.next?.toISOString() || null, membership: connection.state(), regions: plan.market.regions,
    version: app.getVersion(), test: !!test.site,
  };
}

function summary() {
  const { term, index, count } = progress;
  if (run) return format(texts.tray_running, { term: term || '…', number: Math.min(index + 1, count), count });
  if (automation.next) {
    return format(texts.tray_next, { time: automation.next.toLocaleTimeString(texts.language, { hour: '2-digit', minute: '2-digit' }) });
  }
  return texts.tray_ready;
}

function update() {
  window.send('state', state());
  tray.update({ summary: summary(), running: !!run, automatic: settings.values.automatic });
}

function say(key, values) {
  progress.message = key && format(texts[key], values);
  update();
}

// --- Measuring ------------------------------------------------------------------
async function measure(kind, trigger) {
  if (run) return;
  Object.assign(progress, { phase: 'start', index: 0, count: 0, term: null, searches: [], message: null });
  run = new Run({
    kind, trigger, folder: settings.values.folder, station: connection.station || settings.values.station, connection,
    userAgent: plainUserAgent(app.userAgentFallback), appVersion: app.getVersion(), site: test.site,
    browser: `chromium ${process.versions.chrome} electron ${process.versions.electron}`,
    localPlan: () => builtInPlan(test.plan), onFrame: (frame) => window.showFrame(frame),
    onProgress: ({ searches = [], ...news }) => {
      Object.assign(progress, news);
      progress.searches.push(...searches);
      update();
    },
  });
  update();
  try {
    const { outcome, finished, searches } = await run.start();
    const ok = searches.filter(({ status }) => status === 'ok').length;
    settings.update({ lastRun: { finished, outcome, ok, count: searches.length } });
    if (outcome === 'blocked') {
      settings.update({ pausedUntil: new Date(Date.now() + PAUSE_AFTER_SECURITY_CHECK).toISOString() });
      say('message_security_check');
    }
  } catch (error) {
    say('message_run_failed', { reason: error.message });
  }
  run = null;
  Object.assign(progress, { phase: 'ready', term: null });
  automation.plan();
}

function setAutomatic(on) {
  settings.update({ automatic: !!on });
  automation.plan();
}

/** Whoever has not seen the notice before the first measurement gets it in the window. */
function afterNotice(action) {
  if (settings.values.noticeRead) return action();
  update();  // resets the tick in the menu
  return window.show();
}

async function quit() {
  if (quitting) return;
  quitting = true;
  if (run) {
    run.cancel('quit');
    await new Promise((done) => setTimeout(done, 400));  // let the run save its record
  }
  app.quit();
}

function restartAfterUpdate() {
  const options = process.argv.slice(1).filter((option) => option !== '--background');
  app.relaunch({ args: window.visible ? options : [...options, '--background'] });
  quit();
}

// --- Commands of the user interface --------------------------------------------
async function chooseFolder() {
  if (run) return;
  const { canceled, filePaths } = await dialog.showOpenDialog(window.window, {
    title: texts.choose_folder_title, defaultPath: settings.values.folder, properties: ['openDirectory', 'createDirectory'],
  });
  if (!canceled && filePaths[0]) settings.update({ folder: filePaths[0] });
  update();
}

/** Returns null, or a text that explains what went wrong. */
async function join({ invitation, region }) {
  try {
    await connection.join(String(invitation), String(region));
    update();
    return null;
  } catch (error) {
    const { key, values } = error.reason === 'wrong_code' ? { key: 'error_wrong_code' } : explain(error);
    return format(texts[key], values);
  }
}

async function leave() {
  const { response } = await dialog.showMessageBox(window.window, {
    type: 'question', message: texts.leave_question, detail: texts.leave_details, buttons: [texts.leave_confirm, texts.cancel],
    defaultId: 1, cancelId: 1,
  });
  if (response !== 0) return;
  try {
    await connection.leave();
    say('message_left');
  } catch (error) {
    const { key, values } = explain(error);
    say('message_leave_failed', { reason: format(texts[key], values) });
  }
}

const commands = {
  texts: () => texts,
  state,
  measure: () => { measure('measurement', 'manual'); },
  compare: () => { measure('comparison', 'manual'); },
  cancel: () => run?.cancel(),
  automatic: setAutomatic,
  watch: (on) => { settings.update({ watch: !!on }); update(); },
  'show-folder': () => { fs.mkdirSync(settings.values.folder, { recursive: true }); shell.openPath(settings.values.folder); },
  'choose-folder': chooseFolder,
  join,
  leave,
  sending: (on) => { connection.setSending(on); update(); },
  'notice-read': () => { settings.update({ noticeRead: true }); update(); },
  quit,
};

// --- Start ------------------------------------------------------------------------
async function runTest() {
  if (test.invitation) await connection.join(test.invitation, '').catch((error) => console.log('Joining failed:', error.message));
  await measure(test.run, 'test');
  await new Promise((done) => setTimeout(done, 1500));  // let the outbox finish
  await quit();
}

function start() {
  app.setAppUserModelId('de.schieflage-check.app');
  Menu.setApplicationMenu(process.platform === 'darwin' ? Menu.buildFromTemplate([{ role: 'appMenu' }, { role: 'editMenu' }]) : null);
  const folder = app.getPath('userData');
  texts = loadTexts(test.language ? [test.language] : app.getPreferredSystemLanguages());
  settings = new Settings(folder);
  if (settings.damaged) progress.message = texts.message_settings_damaged;
  connection = new Connection({ folder, fetch: (...values) => net.fetch(...values), server: test.server, onChange: update });
  automation = new Automation({ settings, measure: () => measure('measurement', 'automatic'), onChange: update });
  window = new AppWindow({ settings, isQuitting: () => quitting });
  tray = new TrayIcon({ texts, actions: {
    open: () => { settings.update({ watch: true }); window.show(); update(); }, cancel: () => run?.cancel(), quit,
    measure: () => afterNotice(commands.measure), setAutomatic: (on) => afterNotice(() => setAutomatic(on)),
  } });
  for (const [name, command] of Object.entries(commands)) ipcMain.handle(name, (_event, value) => command(value));

  const checkForUpdate = watchForUpdates({ mayRestart: () => !run && !quitting, restart: restartAfterUpdate });
  app.on('second-instance', () => { window.show(); checkForUpdate(); });
  powerMonitor.on('suspend', () => run?.cancel('standby'));
  powerMonitor.on('resume', () => { automation.plan(); connection.sendWaiting(); });

  console.log(`Schieflage-Check ${app.getVersion()}, measurement version ${measurementVersion()}, plan ${plan.version}`);
  automation.plan();
  connection.sendWaiting();
  if (!process.argv.includes('--background')) window.show();
  if (test.run) runTest();
}

if (app.requestSingleInstanceLock()) {
  app.on('window-all-closed', () => { /* keeps running in the background */ });
  app.on('before-quit', () => { quitting = true; });
  app.whenReady().then(start);
} else {
  app.quit();
}
