// A run: all search terms one after the other, with pauses, a second attempt and a record.
const crypto = require('crypto');
const path = require('path');
const zlib = require('zlib');
const { writeSafely } = require('./files');
const { measurementVersion } = require('./measurement_version');
const { planFromAssignment } = require('./plan');
const { measureSearch } = require('./search');
const { localIso, localParts, wait } = require('./time');

const FORMAT = 2;  // of run records and packages; the server checks it (server/intake.py)

// In a comparison three searches run at the same time. How much the two visible ones
// differ shows how much YouTube varies by itself.
const COMPARISON = [
  { series: 'hidden', mode: 'hidden' },
  { series: 'visible1', mode: 'visible', position: { x: 40, y: 40 } },
  { series: 'visible2', mode: 'visible', position: { x: 160, y: 120 } },
];

const fileName = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

class Run {
  /** options: { kind: 'measurement'|'comparison', trigger, folder, station, userAgent, browser,
   *             appVersion, site, connection, onProgress, onFrame,
   *             localPlan: () => plan for runs without an assignment } */
  constructor(options) {
    Object.assign(this, options);
    this.stop = new AbortController();
  }

  /** reason: 'cancelled', 'quit' or 'standby'; it becomes the outcome of the run. */
  cancel(reason = 'cancelled') {
    this.outcome ??= reason;
    this.stop.abort(new Error(`Run ${reason}`));
  }

  get cancelled() { return this.stop.signal.aborted; }

  async start() {
    // Stations that have joined announce the run first and get terms and order from
    // the server. Without a connection the built-in plan applies.
    const answer = await this.connection.assignment(this.kind);
    this.plan = planFromAssignment(answer) || this.localPlan();
    const { searches, market, limits } = this.plan;
    this.onProgress({ terms: searches.map(({ term }) => term) });
    this.openRecord();

    for (const [index, { term_set: set, term }] of searches.entries()) {
      const progress = { index, count: searches.length, term };
      if (index > 0) {
        const [shortest, longest] = limits.pause_seconds;
        this.onProgress({ phase: 'pause', ...progress });
        await this.pause(shortest + Math.random() * (longest - shortest));
      }
      if (this.cancelled) break;
      this.onProgress({ phase: 'search', ...progress });
      const measured = await this.measureTerm(term, market, limits);
      for (const { series, search, raw } of measured) this.keep(set, series, search, raw);
      this.save();
      this.onProgress({ phase: 'done', ...progress, searches: measured.map(({ series, search }) => ({ series, ...search })) });
      if (measured.some(({ search }) => search.status === 'captcha')) {
        this.outcome ??= 'blocked';
        break;
      }
    }
    this.record.outcome = this.outcome || 'complete';
    this.record.finished = localIso(market.timezone);
    this.save();
    return this.record;
  }

  async pause(seconds) {
    await wait(seconds * 1000, this.stop.signal).catch(() => {});  // cancelled: go on and finish
  }

  // --- Measuring ------------------------------------------------------------
  async measureTerm(term, market, limits) {
    const common = { term, market, limits, userAgent: this.userAgent, site: this.site, signal: this.stop.signal };
    if (this.kind === 'comparison') {
      return Promise.all(COMPARISON.map(async ({ series, ...window }) => (
        { series, ...await measureSearch({ ...common, ...window, onFrame: this.onFrame }) })));
    }
    const once = () => measureSearch({ ...common, mode: 'hidden', onFrame: this.onFrame });
    let measured = await once();
    measured.search.attempts = 1;
    if (measured.search.status === 'error' && !this.cancelled) {
      await this.pause(limits.retry_pause_seconds);
      if (!this.cancelled) {
        measured = await once();
        measured.search.attempts = 2;
      }
    }
    return [{ series: 'main', ...measured }];
  }

  // --- Keeping results ------------------------------------------------------
  openRecord() {
    const { version, market, limits, assignment, planned } = this.plan;
    const { day, clock } = localParts(new Date(), market.timezone);
    this.record = {
      format: FORMAT, run: `${day}T${clock}_${this.station}`, kind: this.kind, trigger: this.trigger,
      started: localIso(market.timezone), finished: null, outcome: 'running', assignment, planned,
      station: this.station, app_version: this.appVersion, measurement_version: measurementVersion(),
      browser: this.browser, user_agent: this.userAgent, system: `${process.platform} ${process.arch}`,
      plan: version, market, limits, searches: [],
    };
    this.save();
  }

  save() {
    writeSafely(path.join(this.folder, 'runs', `${this.record.run.replace(/:/g, '')}.json`), JSON.stringify(this.record, null, 1));
  }

  /** Stores the raw data on this computer and hands a package to the outbox. */
  keep(set, series, search, raw) {
    const files = raw ? this.saveRaw(series, search.term, raw) : { page_file: null, visibility_file: null, screenshot_file: null };
    this.record.searches.push({ term_set: set, series, ...search, ...files });
    if (this.cancelled) return;
    const { run, kind, assignment, app_version, measurement_version, browser, user_agent, system } = this.record;
    // Made from memory, not from the files: changing them only changes the volunteer's own copy
    this.connection.send({
      format: FORMAT, run, kind, assignment, term_set: set, series, app_version, measurement_version, browser, user_agent,
      system, search, page: raw?.page ?? null, visibility: raw?.visibility ?? null,
      screenshot_sha256: raw?.screenshot ? crypto.createHash('sha256').update(raw.screenshot).digest('hex') : null,
    }, files.screenshot_file && path.join(this.folder, files.screenshot_file));
  }

  saveRaw(series, term, raw) {
    const { day, clock } = localParts(new Date(), this.plan.market.timezone);
    const name = path.join('raw', day, `${day}T${clock.replace(/:/g, '')}_${this.station}_${series}_${fileName(term)}`);
    const files = { page_file: `${name}.json.gz`, visibility_file: `${name}_visibility.json`, screenshot_file: null };
    writeSafely(path.join(this.folder, files.page_file), zlib.gzipSync(raw.page));
    writeSafely(path.join(this.folder, files.visibility_file), JSON.stringify(raw.visibility));
    if (raw.screenshot) {
      files.screenshot_file = `${name}.jpg`;
      writeSafely(path.join(this.folder, files.screenshot_file), raw.screenshot);
    }
    return files;
  }
}

module.exports = { Run };
