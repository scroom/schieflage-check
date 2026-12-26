// The spirit level on the front page: how far would the scales tip?
// A simplified picture of the real measure (analysis/analyze.py), where higher
// ranks also count more.
const PLACES = 20;
const FAIR = 2;            // a tenth of the uploads, so a tenth of 20 places
const MAX_TILT = 9;        // degrees

const level = document.querySelector('[data-level]');
const input = level.querySelector('input');
const output = level.querySelector('output');

function describe(count) {
  const factor = count / FAIR;
  if (count === 0) return 'kein einziger. Schieflage zulasten der Gruppe.';
  if (factor === 1) return 'genau ihr Anteil an den Videos. Im Lot.';
  if (factor < 1) return 'nur halb so viel wie ihr Anteil an den Videos. Schieflage zulasten der Gruppe.';
  return `${factor.toLocaleString('de-DE')}-mal so viel wie ihr Anteil an den Videos. Schieflage zugunsten der Gruppe.`;
}

function show() {
  const count = Number(input.value);
  // Twice as much tips as far to one side as half as much to the other
  const tilt = count === 0 ? -MAX_TILT : Math.min(MAX_TILT, Math.log2(count / FAIR) * 3.5);
  level.style.setProperty('--tilt', `${-tilt}deg`);
  level.style.setProperty('--bubble', String(tilt / MAX_TILT));
  level.style.setProperty('--filled', `${(count / input.max) * 100}%`);
  level.querySelectorAll('li').forEach((place, index) => place.classList.toggle('taken', index < count));
  const amount = document.createElement('b');
  amount.textContent = `${count} von ${PLACES} Plätzen:`;
  output.replaceChildren(amount, ` ${describe(count)}`);
  input.setAttribute('aria-valuetext', `${count} von ${PLACES} Plätzen`);
}

input.hidden = false;
input.addEventListener('input', show);
show();
