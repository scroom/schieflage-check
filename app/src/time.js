// Local time of the market, whatever the computer is set to.

/** { day: '2027-03-01', clock: '07:31:05', offset: '+01:00' } */
function localParts(date, zone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: zone, hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'longOffset',
  }).formatToParts(date).map((part) => [part.type, part.value]));
  return {
    day: `${parts.year}-${parts.month}-${parts.day}`,
    clock: `${parts.hour}:${parts.minute}:${parts.second}`,
    offset: parts.timeZoneName.replace('GMT', '') || '+00:00',
  };
}

function localIso(zone, date = new Date()) {
  const { day, clock, offset } = localParts(date, zone);
  return `${day}T${clock}${offset}`;
}

/** Waits; ends early with an error as soon as the signal is aborted. */
function wait(milliseconds, signal) {
  return new Promise((resolve, reject) => {
    signal?.throwIfAborted();
    const stop = () => { clearTimeout(timer); reject(signal.reason); };
    const timer = setTimeout(() => { signal?.removeEventListener('abort', stop); resolve(); }, milliseconds);
    signal?.addEventListener('abort', stop, { once: true });
  });
}

module.exports = { localParts, localIso, wait };
