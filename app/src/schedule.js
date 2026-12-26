// Four windows a day, in each of them one measurement at a random minute. Missed
// windows are not made up for: only measurements of different stations from the same
// window are compared.
const crypto = require('crypto');

const WINDOW_HOURS = 6;
const MINUTE = 60000;
const RESERVE = 15 * MINUTE;  // a run takes a few minutes and should end inside its window

function windowOf(date) {
  const start = new Date(date);
  start.setHours(Math.floor(start.getHours() / WINDOW_HOURS) * WINDOW_HOURS, 0, 0, 0);
  const end = new Date(start);
  end.setHours(start.getHours() + WINDOW_HOURS);
  return { start, end };
}

/** now: Date. last: start of the last automatic measurement or null. */
function nextTime(now, last, random = () => crypto.randomInt(1000000) / 1000000) {
  let { start, end } = windowOf(now);
  const alreadyMeasured = last && last >= start;
  const tooLate = end - now < RESERVE + MINUTE;
  if (alreadyMeasured || tooLate) ({ start, end } = windowOf(end));
  const earliest = Math.max(start.getTime(), now.getTime() + MINUTE);
  return new Date(earliest + random() * (end.getTime() - RESERVE - earliest));
}

module.exports = { nextTime, windowOf };
