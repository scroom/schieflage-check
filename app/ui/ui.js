// Shows the state of the app and passes clicks on. All decisions are made in src/.
const $ = (id) => document.getElementById(id);
let state = null;
let frameAddress = null;

// --- What is shown --------------------------------------------------------------
function statusText() {
  const { term, index, count, lastRun } = state;
  if (state.running) {
    const values = { term, number: Math.min(index + 1, count || 1), count };
    if (!term) return text('status_start');
    return text(state.phase === 'pause' ? 'status_pause' : 'status_search', values);
  }
  if (state.pausedUntil && new Date(state.pausedUntil) > new Date()) return text('status_paused_until', { time: timeText(state.pausedUntil) });
  if (state.automatic && state.next) return text('status_next', { time: timeText(state.next) });
  if (!lastRun) return text('status_none');
  const outcome = lastRun.outcome === 'complete' ? '' : ` (${text(`outcome_${lastRun.outcome}`)})`;
  return text('status_last', { time: timeText(lastRun.finished), ok: lastRun.ok, count: lastRun.count }) + outcome;
}

function sendingText({ station, server, sending, delivered, waiting, problem }) {
  const parts = [];
  if (!station) parts.push(text('sending_local'));
  else if (!sending) parts.push(text('sending_paused'));
  else parts.push(text('sending_active', { server, station, delivered }));
  if (waiting) parts.push(text('sending_waiting', { waiting }));
  if (problem) parts.push(text(problem.key, problem.values));
  return parts.join(' ');
}

function sendingButtonText({ station, sending }) {
  if (!station) return text('sending_join');
  return text(sending ? 'sending_pause' : 'sending_resume');
}

function isNewer(a, b) {
  const [x, y] = [a, b].map((version) => version.split('.').map(Number));
  return (x[0] - y[0] || x[1] - y[1] || x[2] - y[2]) > 0;
}

function messageText() {
  const latest = state.membership.latestApp;
  if (state.message) return state.message;
  return latest && isNewer(latest, state.version) ? text('message_new_version', { latest, version: state.version }) : '';
}

function termResult(term) {
  const searches = state.searches.filter((search) => search.term === term);
  if (!searches.length) return state.running && state.phase === 'search' && state.term === term ? text('search_now') : '';
  if (searches.length > 1 && searches.every(({ status }) => status === 'ok')) return text('search_three');
  return searches.map((search) => text(`search_${search.status}`, search)).join(', ');
}

function showTerms() {
  $('terms').replaceChildren(...state.terms.map((term) => {
    const item = document.createElement('li');
    const name = document.createElement('b');
    const result = document.createElement('span');
    name.textContent = term;
    result.textContent = termResult(term);
    const searches = state.searches.filter((search) => search.term === term);
    result.title = searches.map(({ error }) => error).filter(Boolean).join('\n');
    item.classList.toggle('failed', searches.some(({ status }) => status !== 'ok'));
    item.classList.toggle('current', state.running && state.phase === 'search' && state.term === term);
    item.append(name, result);
    return item;
  }));
}

function showEmptyFrame() {
  let reason = 'empty_ready';
  if (state.running) reason = state.watch ? 'empty_soon' : 'empty_hidden';
  $('empty-title').textContent = text(`${reason}_title`);
  $('empty-text').textContent = text(reason);
  if (state.running && state.watch) return;  // keep the last frame
  $('frame').hidden = true;
  $('empty').hidden = false;
  if (frameAddress) URL.revokeObjectURL(frameAddress);
  frameAddress = null;
}

function showFrame(frame) {
  if (!state?.running || !state.watch) return;
  const previous = frameAddress;
  frameAddress = URL.createObjectURL(new Blob([frame], { type: 'image/jpeg' }));
  $('frame').src = frameAddress;
  $('frame').hidden = false;
  $('empty').hidden = true;
  if (previous) setTimeout(() => URL.revokeObjectURL(previous), 1000);
}

function show(news) {
  state = news;
  const { running, membership } = state;
  document.body.classList.toggle('running', running);
  $('status').textContent = statusText() + (state.test ? ` · ${text('test_page')}` : '');
  $('measure').textContent = text(running ? 'cancel' : 'measure_now');
  $('message').textContent = messageText();
  $('message').hidden = !messageText();
  $('automatic').checked = state.automatic;
  $('watch').checked = state.watch;
  $('folder').textContent = state.folder;
  $('version').textContent = text('version', { version: state.version });
  $('sending').textContent = sendingText(membership);
  $('sending-button').textContent = sendingButtonText(membership);
  $('leave').hidden = !membership.station;
  $('choose-folder').disabled = $('compare').disabled = running;
  showEmptyFrame();
  showTerms();
}

// --- What can be clicked -----------------------------------------------------------
// Before the first measurement the app explains once what one gets into
let afterNotice = null;
function withNotice(action) {
  if (state.noticeRead) return action();
  afterNotice = action;
  return $('notice').showModal();
}
$('notice-ok').onclick = () => {
  $('notice').close();
  app.run('notice-read');
  afterNotice();
};
$('notice-cancel').onclick = () => $('notice').close();

$('measure').onclick = () => (state.running ? app.run('cancel') : withNotice(() => app.run('measure')));
$('compare').onclick = () => withNotice(() => app.run('compare'));
$('automatic').onchange = ({ target }) => {
  if (!target.checked) return app.run('automatic', false);
  target.checked = false;  // is only switched on after the notice
  return withNotice(() => app.run('automatic', true));
};
$('watch').onchange = ({ target }) => app.run('watch', target.checked);
for (const id of ['show-folder', 'choose-folder', 'quit', 'leave']) $(id).onclick = () => app.run(id);

$('sending-button').onclick = () => {
  const { station, sending } = state.membership;
  if (station) app.run('sending', !sending);
  else $('join').showModal();
};
$('join-cancel').onclick = () => $('join').close();
$('join-form').onsubmit = async (event) => {
  event.preventDefault();
  event.submitter.disabled = true;
  const problem = await app.run('join', { invitation: $('invitation').value, region: $('region').value });
  event.submitter.disabled = false;
  $('join-error').textContent = problem || '';
  $('join-error').hidden = !problem;
  if (!problem) $('join').close();
};

// --- Start ---------------------------------------------------------------------------
async function start() {
  await loadTexts();
  app.onState(show);
  app.onFrame(showFrame);
  show(await app.state());
  $('region').append(...state.regions.map((region) => new Option(region)));
}
start();
