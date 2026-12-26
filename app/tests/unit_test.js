// Tests of everything that runs without a browser window.   npm test
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { Connection, sha256 } = require('../src/connection');
const { writeSafely, readJson } = require('../src/files');
const { loadTexts, format } = require('../src/language');
const { measurementVersion } = require('../src/measurement_version');
const { builtInPlan, planFromAssignment } = require('../src/plan');
const { nextTime, windowOf } = require('../src/schedule');
const { Settings } = require('../src/settings');
const { readTestOptions } = require('../src/test_options');
const { localIso, wait } = require('../src/time');

const newFolder = () => fs.mkdtempSync(path.join(os.tmpdir(), 'schieflage-'));
const publicText = ({ publicKey }) => Buffer.from(publicKey.export({ format: 'jwk' }).x, 'base64url').toString('base64');
const OFFLINE = new Error('net::ERR_CONNECTION_REFUSED');

/** A station that has joined, and a server that accepts everything. answer(address, number)
 *  can return an error to throw or { status, error } to refuse. */
function setUp({ answer = () => null, falseReceipts = false } = {}) {
  const folder = newFolder();
  const station = crypto.generateKeyPairSync('ed25519');
  const server = crypto.generateKeyPairSync('ed25519');
  const requests = [];
  writeSafely(path.join(folder, 'membership.json'), JSON.stringify({ station: 'station-1', sending: true,
    key: station.privateKey.export({ type: 'pkcs8', format: 'pem' }), server_key: publicText(server) }));
  const fetch = async (url, { body, headers }) => {
    const address = new URL(url).pathname;
    requests.push({ address, body, headers });
    const refusal = answer(address, requests.length);
    if (refusal instanceof Error) throw refusal;
    if (refusal) return { ok: false, status: refusal.status, json: async () => refusal };
    const receipt = { number: requests.length, link: 'link', received: 'now', sha256: sha256(body), screenshot_wanted: false };
    const signed = `${falseReceipts ? 99 : receipt.number}|link|now|${receipt.sha256}`;
    receipt.signature = crypto.sign(null, Buffer.from(signed), server.privateKey).toString('base64');
    return { ok: true, status: 200, json: async () => receipt };
  };
  const connection = new Connection({ folder, fetch, server: 'http://test', onChange() {} });
  /** Wait for the outbox and stop its timer for the next attempt. */
  const settled = async () => { await connection.outbox.running; clearTimeout(connection.outbox.timer); };
  return { folder, requests, connection, settled, station };
}

// --- Files and settings ----------------------------------------------------------
test('a half-written file is put aside and reported, not overwritten', () => {
  const file = path.join(newFolder(), 'some.json');
  assert.deepEqual(readJson(file), { value: null, damaged: false });
  writeSafely(file, '{"folder":"/data"}');
  assert.deepEqual(readJson(file).value, { folder: '/data' });
  fs.writeFileSync(file, '{"folder":"/da');
  assert.deepEqual(readJson(file), { value: null, damaged: true });
  assert.equal(fs.readFileSync(`${file}.damaged`, 'utf8'), '{"folder":"/da');
});

test('settings survive a restart, and those of version 0.3 are taken over', () => {
  const folder = newFolder();
  fs.writeFileSync(path.join(folder, 'einstellungen.json'), JSON.stringify({ station: 'station-old', ordner: '/my/data', automatik: true }));
  const settings = new Settings(folder);
  assert.equal(settings.values.station, 'station-old');
  assert.equal(settings.values.folder, '/my/data');
  assert.equal(settings.values.automatic, true);
  assert.equal(settings.values.noticeRead, false);  // was not in the old file
  settings.update({ folder: '/new/data' });
  assert.equal(new Settings(folder).values.folder, '/new/data');
});

test('damaged settings are reported', () => {
  const folder = newFolder();
  fs.writeFileSync(path.join(folder, 'settings.json'), '{"stat');
  assert.equal(new Settings(folder).damaged, true);
});

// --- Connection and outbox ---------------------------------------------------------
test('requests are signed with the key of the station', async () => {
  const { requests, connection, station } = setUp();
  await connection.requestJson('/api/v1/assignment', { kind: 'measurement' });
  const [{ address, body, headers }] = requests;
  const message = `POST\n${address}\n${headers['X-Time']}\n${sha256(body)}`;
  assert.ok(crypto.verify(null, Buffer.from(message), station.publicKey, Buffer.from(headers['X-Signature'], 'base64')));
});

test('a damaged note does not hold up the outbox', async () => {
  const { folder, connection, settled } = setUp();
  fs.mkdirSync(path.join(folder, 'outbox'));
  fs.writeFileSync(path.join(folder, 'outbox', '1-a.json.gz'), 'x');
  fs.writeFileSync(path.join(folder, 'outbox', '1-a.note'), '{"scr');
  connection.send({ a: 1 }, null);
  await settled();
  assert.equal(connection.state().waiting, 0);
  assert.equal(connection.state().delivered, 2);
  assert.equal(fs.readFileSync(path.join(folder, 'receipts.jsonl'), 'utf8').trim().split('\n').length, 2);
});

test('offline, a package stays in the outbox and the message names the network', async () => {
  const { connection, settled } = setUp({ answer: () => OFFLINE });
  connection.send({ a: 1 }, null);
  await settled();
  assert.equal(connection.state().waiting, 1);
  assert.equal(connection.state().problem.key, 'error_offline');
});

test('a package the server will never accept is put aside and does not hold up others', async () => {
  const { folder, connection, settled } = setUp({ answer: (_address, number) => (number === 1 ? { status: 400, error: 'unreadable_package' } : null) });
  connection.send({ a: 1 }, null);
  connection.send({ a: 2 }, null);
  await settled();
  assert.equal(connection.state().waiting, 0);
  assert.equal(connection.state().delivered, 1);
  assert.equal(fs.readdirSync(path.join(folder, 'refused')).length, 1);
});

test('a forged receipt is not accepted', async () => {
  const { connection, settled } = setUp({ falseReceipts: true });
  connection.send({ a: 1 }, null);
  await settled();
  assert.equal(connection.state().waiting, 1);
  assert.equal(connection.state().delivered, 0);
});

test('if the clock is wrong, the second attempt uses the time of the server', async () => {
  const { requests, connection } = setUp({ answer: (_address, number) => (
    number === 1 ? { status: 401, error: 'wrong_clock', server_time: '2030-01-01T00:00:00Z' } : null) });
  await connection.requestJson('/api/v1/assignment', {});
  assert.equal(requests.length, 2);
  assert.match(requests[1].headers['X-Time'], /^2030-01-01T00:00/);
});

test('leaving forgets key and waiting packages, but only once the server has agreed', async () => {
  let online = false;
  const { folder, connection, settled } = setUp({ answer: () => (online ? null : OFFLINE) });
  connection.send({ a: 1 }, null);
  await settled();
  await assert.rejects(connection.leave());
  assert.ok(connection.sending && fs.existsSync(path.join(folder, 'membership.json')));
  online = true;
  await connection.leave();
  assert.equal(connection.station, null);
  assert.equal(connection.state().waiting, 0);
  assert.ok(!fs.existsSync(path.join(folder, 'membership.json')));
});

// --- Plan ----------------------------------------------------------------------------
test('the server can set terms, market and pauses, within limits and nothing else', () => {
  const { market } = builtInPlan();
  const answer = { assignment: 'a'.repeat(32), plan: 'p', planned: true, market, window: { width: 1 },
    searches: ['Politik', 'x', 'a\nb', 7].map((term) => ({ term_set: 'T', term })),
    limits: { pause_seconds: [0, 0], top_n: 500, min_results: 10, retry_pause_seconds: 30 } };
  assert.deepEqual(planFromAssignment(answer), {
    version: 'p', market, assignment: 'a'.repeat(32), planned: true, searches: [{ term_set: 'T', term: 'Politik' }],
    limits: { pause_seconds: [5, 5], top_n: 30, min_results: 10, retry_pause_seconds: 30 } });
  assert.equal(planFromAssignment({ ...answer, assignment: 'short' }), null);
  assert.equal(planFromAssignment({ ...answer, searches: [] }), null);
  assert.equal(planFromAssignment({ ...answer, market: { ...market, timezone: 'Nowhere/City' } }), null);
  assert.equal(planFromAssignment({ ...answer, market: { ...market, country: 'DE&x=1' } }), null);
  assert.equal(planFromAssignment(null), null);
});

test('the built-in plan contains every term once', () => {
  const plan = JSON.parse(fs.readFileSync(path.join(__dirname, '../../study/plan.json'), 'utf8'));
  assert.deepEqual(builtInPlan().searches.map(({ term }) => term).sort(), Object.values(plan.terms).flat().sort());
});

test('the study plan allows the measurement version of this app', () => {
  // Otherwise all new measurements would be left out as "unknown_version"
  const plan = JSON.parse(fs.readFileSync(path.join(__dirname, '../../study/plan.json'), 'utf8'));
  assert.ok(plan.measurement_versions.includes(measurementVersion()), `add "${measurementVersion()}" to measurement_versions in study/plan.json`);
});

// --- Time ------------------------------------------------------------------------------
test('one time per window, and close to the end only in the next one', () => {
  const at = (hour, minute) => new Date(2027, 2, 1, hour, minute);
  for (let i = 0; i < 200; i++) {
    const time = nextTime(at(13, 0), null);
    assert.ok(time >= at(13, 0) && time <= at(17, 45));
    assert.ok(nextTime(at(13, 0), at(12, 30)) >= at(18, 0));  // already measured in this window
    assert.ok(nextTime(at(17, 50), null) >= at(18, 0));
  }
  assert.equal(windowOf(at(17, 59)).start.getHours(), 12);
});

test('times are local to the market, in summer and winter', () => {
  assert.equal(localIso('Europe/Berlin', new Date('2027-01-01T11:00:00Z')), '2027-01-01T12:00:00+01:00');
  assert.equal(localIso('Europe/Berlin', new Date('2027-07-01T22:30:00Z')), '2027-07-02T00:30:00+02:00');
  assert.equal(localIso('America/New_York', new Date('2027-01-01T03:00:00Z')), '2026-12-31T22:00:00-05:00');
});

test('waiting ends at once when a run is cancelled', async () => {
  const stop = new AbortController();
  setTimeout(() => stop.abort(new Error('cancelled')), 10);
  await assert.rejects(wait(60000, stop.signal), /cancelled/);
});

// --- Texts and options --------------------------------------------------------------------
test('all languages have the same texts with the same placeholders', () => {
  const placeholders = (text) => (text.match(/\{\w+\}/g) || []).sort();
  const english = loadTexts(['en']);
  for (const file of fs.readdirSync(path.join(__dirname, '../locales'))) {
    const texts = loadTexts([path.basename(file, '.json')]);
    assert.deepEqual(Object.keys(texts).sort(), Object.keys(english).sort(), file);
    for (const key of Object.keys(texts)) assert.deepEqual(placeholders(texts[key]), placeholders(english[key]), `${file}: ${key}`);
  }
});

test('the language follows the system, with English as fallback', () => {
  assert.equal(loadTexts(['fr-FR', 'de-AT', 'en']).language, 'de');
  assert.equal(loadTexts(['fr-FR']).language, 'en');
  assert.equal(format('{a} of {b}', { a: 1, b: 2 }), '1 of 2');
});

test('every text the code asks for exists', () => {
  const texts = loadTexts(['en']);
  const read = (name) => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
  const keys = [...read('ui/index.html').matchAll(/data-text="(\w+)"/g), ...read('src/main.js').matchAll(/texts\.(\w+)/g),
    ...read('src/tray.js').matchAll(/texts\.(\w+)/g), ...read('src/main.js').matchAll(/say\('(\w+)'/g),
    ...read('src/errors.js').matchAll(/key: '(\w+)'/g), ...read('ui/ui.js').matchAll(/text\('(\w+)'/g)].map((match) => match[1]);
  assert.ok(keys.length > 40);
  assert.deepEqual(keys.filter((key) => !(key in texts)), []);
});

test('test options cannot redirect a real measurement', () => {
  assert.deepEqual(readTestOptions(['--test-server=http://127.0.0.1:1']), {});
  assert.deepEqual(readTestOptions(['--test-site=https://example.org', '--test-server=http://127.0.0.1:1']), {});
  const options = readTestOptions(['--test-site=http://127.0.0.1:1', '--test-server=https://example.org']);
  assert.equal(options.site, 'http://127.0.0.1:1');
  assert.equal(options.server, undefined);
});
