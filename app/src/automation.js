// Measures by itself at the times schedule.js draws, but not on battery power.
const { powerMonitor } = require('electron');
const { nextTime } = require('./schedule');

const MINUTE = 60000;
const LATE = 10 * MINUTE;            // the computer was asleep: skip this time
const BATTERY_WAIT = 20 * MINUTE;

class Automation {
  /** options: { settings, measure, onChange } */
  constructor({ settings, measure, onChange }) {
    Object.assign(this, { settings, measure, onChange });
    this.next = null;  // Date of the next measurement
  }

  /** Draw the next time. Call it after every change and after each run. */
  plan() {
    clearTimeout(this.timer);
    this.next = null;
    const { automatic, lastAutomatic, pausedUntil } = this.settings.values;
    if (automatic) {
      const now = new Date();
      const from = pausedUntil && new Date(pausedUntil) > now ? new Date(pausedUntil) : now;
      this.wakeAt(nextTime(from, lastAutomatic && new Date(lastAutomatic)));
    }
    this.onChange();
  }

  wakeAt(time) {
    this.next = time;
    this.timer = setTimeout(() => this.wake(), time - Date.now());
  }

  wake() {
    if (Date.now() - this.next > LATE) return this.plan();
    if (powerMonitor.isOnBatteryPower()) {
      this.wakeAt(new Date(Date.now() + BATTERY_WAIT));
      return this.onChange();
    }
    this.settings.update({ lastAutomatic: new Date().toISOString() });
    return this.measure();
  }
}

module.exports = { Automation };
