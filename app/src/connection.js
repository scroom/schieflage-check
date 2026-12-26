// Connection to the server: membership of this station, signed requests, assignments.
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { explain } = require('./errors');
const { readJson, writeSafely } = require('./files');
const { Outbox } = require('./outbox');

const SERVER = 'https://daten.schieflage-check.de';
// Version of the consent text in locales/*.json (keys join_*). Raise it whenever its
// meaning changes; the server stores it for each station.
const CONSENT_VERSION = '2026-12-26.2';

const sha256 = (content) => crypto.createHash('sha256').update(content).digest('hex');
const publicKeyText = (key) => Buffer.from(crypto.createPublicKey(key).export({ format: 'jwk' }).x, 'base64url').toString('base64');
const publicKeyFrom = (text) => crypto.createPublicKey({ format: 'jwk',
  key: { kty: 'OKP', crv: 'Ed25519', x: Buffer.from(text, 'base64').toString('base64url') } });

/** The server answered, but with a refusal. reason is its code word. */
class Refusal extends Error {
  constructor(status, answer) {
    super(answer.error || `Status ${status}`);
    Object.assign(this, { status, reason: answer.error, serverTime: answer.server_time });
  }
}

class Connection {
  /** options: { folder, fetch, server, onChange } */
  constructor({ folder, fetch, server = SERVER, onChange }) {
    Object.assign(this, { folder, fetch, server, onChange });
    this.file = path.join(folder, 'membership.json');
    this.clockError = 0;   // milliseconds the clock of this computer is wrong
    this.latestApp = null;
    this.outbox = new Outbox({ folder, deliver: (...values) => this.deliver(...values), onChange });
    const { value, damaged } = readJson(this.file);
    this.membership = value;  // null = not joined; otherwise { key, station, server_key, region, sending, delivered }
    this.problem = damaged ? { key: 'error_membership_damaged' } : null;
  }

  get station() { return this.membership?.station || null; }

  get sending() { return !!(this.station && this.membership.sending); }

  state() {
    return {
      station: this.station, server: new URL(this.server).host, sending: this.sending, waiting: this.outbox.waiting().length,
      delivered: this.membership?.delivered || 0, problem: this.problem || this.outbox.problem, latestApp: this.latestApp,
    };
  }

  saveMembership() {
    writeSafely(this.file, JSON.stringify(this.membership, null, 1), 0o600);  // contains the private key
  }

  // --- Requests -------------------------------------------------------------
  /** Every request is signed over method, path, time and body (server/signing.py). */
  async request(address, body, secondAttempt = false) {
    const time = new Date(Date.now() + this.clockError).toISOString();
    const message = `POST\n${address}\n${time}\n${sha256(body)}`;
    const response = await this.fetch(this.server + address, {
      method: 'POST', body, credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(60000),
      headers: {
        'Content-Type': 'application/octet-stream', 'X-Station': this.station || '', 'X-Time': time,
        'X-Signature': crypto.sign(null, Buffer.from(message), this.membership.key).toString('base64'),
      },
    });
    const answer = await response.json().catch(() => null);
    if (response.ok && answer) return answer;
    const refusal = new Refusal(response.status, answer || {});
    if (refusal.reason === 'wrong_clock' && refusal.serverTime && !secondAttempt) {
      this.clockError = new Date(refusal.serverTime) - Date.now();
      return this.request(address, body, true);
    }
    throw refusal;
  }

  requestJson(address, values) {
    return this.request(address, Buffer.from(JSON.stringify(values)));
  }

  // --- Membership -----------------------------------------------------------
  async join(invitation, region) {
    if (this.station) return;
    if (!this.membership) {  // keep the key if a first attempt got lost, the server then knows it
      const { privateKey } = crypto.generateKeyPairSync('ed25519');
      this.membership = { key: privateKey.export({ type: 'pkcs8', format: 'pem' }), station: null, sending: false, delivered: 0 };
      this.saveMembership();
    }
    const answer = await this.requestJson('/api/v1/join', {
      invitation, region, consent: CONSENT_VERSION, public_key: publicKeyText(this.membership.key),
      system: `${process.platform} ${process.arch}`,
    });
    Object.assign(this.membership, { station: answer.station, server_key: answer.server_key, region, sending: true });
    this.saveMembership();
    this.problem = null;
  }

  /** The server removes name and region and accepts nothing more. Afterwards the app
   *  forgets its key and everything that was not sent yet. */
  async leave() {
    if (!this.station) return;
    const before = this.membership.sending;
    this.membership.sending = false;
    await this.outbox.stop();
    try {
      await this.requestJson('/api/v1/leave', {});
    } catch (error) {
      this.membership.sending = before;
      if (error.reason !== 'blocked') throw error;  // blocked: already left, only the answer got lost
    }
    this.membership = null;
    this.problem = null;
    fs.rmSync(this.file, { force: true });
    this.outbox.clear();
  }

  setSending(on) {
    if (!this.station) return;
    this.membership.sending = !!on;
    this.saveMembership();
    this.sendWaiting();
  }

  /** Announce a run. Without a connection the app measures anyway, but the result
   *  does not count for the analysis. Returns the server's answer or null. */
  async assignment(kind) {
    if (!this.sending) return null;
    try {
      const answer = await this.requestJson('/api/v1/assignment', { kind });
      this.latestApp = answer.latest_app;
      this.problem = null;
      return answer;
    } catch (error) {
      this.problem = explain(error);
      return null;
    }
  }

  // --- Deliveries -------------------------------------------------------------
  /** Queue a package. Never throws: a full disk must not stop the measurement. */
  send(package_, screenshotFile) {
    if (!this.sending) return;
    try {
      this.outbox.add(package_, screenshotFile);
      this.sendWaiting();
    } catch (error) {
      this.problem = explain(error);
    }
  }

  sendWaiting() {
    if (this.sending) this.outbox.sendAll();
  }

  /** Deliver one package and, if the server asks for it, the screenshot. */
  async deliver(content, screenshotFile) {
    const receipt = await this.request('/api/v1/delivery', content);
    this.checkReceipt(receipt, sha256(content));
    if (receipt.screenshot_wanted && screenshotFile && fs.existsSync(screenshotFile)) {
      await this.request(`/api/v1/screenshot/${receipt.number}`, fs.readFileSync(screenshotFile)).catch((error) => {
        if (!error.status) throw error;  // offline: repeat everything later, the server recognises duplicates
      });
    }
    this.membership.delivered = (this.membership.delivered || 0) + 1;
    this.saveMembership();
    return receipt;
  }

  /** The receipt proves what the server accepted, so that not even we could change
   *  results later without anybody noticing. */
  checkReceipt(receipt, expected) {
    const message = `${receipt.number}|${receipt.link}|${receipt.received}|${receipt.sha256}`;
    const genuine = receipt.sha256 === expected && crypto.verify(null, Buffer.from(message),
      publicKeyFrom(this.membership.server_key), Buffer.from(receipt.signature, 'base64'));
    if (!genuine) throw new Error('The receipt of the server is not valid');
  }
}

module.exports = { Connection, sha256 };
