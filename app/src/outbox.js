// Packages waiting to be sent. They survive restarts and are sent in order; without a
// connection the app tries again later.
//
//   outbox/<time>-<random>.json.gz   the package, exactly as it is sent
//   outbox/<time>-<random>.note      where the screenshot lies on this computer
//   refused/                         packages the server will never accept
//   receipts.jsonl                   the server's signed receipts
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { explain } = require('./errors');
const { readJson, writeSafely } = require('./files');

const RETRY_MINUTES = [1, 5, 15, 60];
const FINAL_REFUSALS = [400, 409, 413];

class Outbox {
  /** options: { folder, deliver(content, screenshotFile) => receipt, onChange } */
  constructor({ folder, deliver, onChange }) {
    Object.assign(this, { deliver, onChange, folder });
    this.waitingFolder = path.join(folder, 'outbox');
    this.failures = 0;
    this.problem = null;
    this.running = null;   // promise while sending
    this.stopped = false;
  }

  /** Names without ending, oldest first. */
  waiting() {
    if (!fs.existsSync(this.waitingFolder)) return [];
    return fs.readdirSync(this.waitingFolder).filter((name) => name.endsWith('.json.gz')).sort()
      .map((name) => path.join(this.waitingFolder, name.slice(0, -'.json.gz'.length)));
  }

  add(package_, screenshotFile) {
    const name = path.join(this.waitingFolder, `${Date.now()}-${crypto.randomBytes(4).toString('hex')}`);
    writeSafely(`${name}.note`, JSON.stringify({ screenshotFile }));
    writeSafely(`${name}.json.gz`, zlib.gzipSync(JSON.stringify(package_)));
  }

  remove(name) {
    fs.rmSync(`${name}.json.gz`, { force: true });
    fs.rmSync(`${name}.note`, { force: true });
  }

  clear() {
    fs.rmSync(this.waitingFolder, { recursive: true, force: true });
    this.problem = null;
  }

  sendAll() {
    this.stopped = false;
    this.running ??= this.work().finally(() => { this.running = null; this.onChange(); });
    return this.running;
  }

  /** Finish the delivery in progress and start no new one. */
  async stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    await this.running;
  }

  async work() {
    clearTimeout(this.timer);
    try {
      for (let names = this.waiting(); names.length && !this.stopped; names = this.waiting()) {
        await this.sendOne(names[0]);
        this.problem = null;
        this.failures = 0;
        this.onChange();
      }
    } catch (error) {
      this.problem = explain(error);
      if (this.stopped) return;
      const minutes = RETRY_MINUTES[Math.min(this.failures++, RETRY_MINUTES.length - 1)];
      this.timer = setTimeout(() => this.sendAll(), minutes * 60000);
    }
  }

  async sendOne(name) {
    const content = fs.readFileSync(`${name}.json.gz`);
    // Without a readable note only the screenshot is missing, the package is complete
    const { screenshotFile } = readJson(`${name}.note`).value || {};
    try {
      const receipt = await this.deliver(content, screenshotFile);
      fs.appendFileSync(path.join(this.folder, 'receipts.jsonl'), `${JSON.stringify(receipt)}\n`);
    } catch (error) {
      if (!FINAL_REFUSALS.includes(error.status)) throw error;
      // Keep it for examination, but do not hold up the others
      const refused = path.join(this.folder, 'refused');
      fs.mkdirSync(refused, { recursive: true });
      fs.renameSync(`${name}.json.gz`, path.join(refused, `${path.basename(name)}_${error.reason}.json.gz`));
    }
    this.remove(name);
  }
}

module.exports = { Outbox };
