// The study plan: what is searched for, in which market, with which pauses.
//
// The app brings its own copy of study/plan.json. A station that has joined gets
// terms, market and pauses with each assignment. The server may set these within
// limits and nothing else: that only YouTube is visited, how the window looks and
// how measuring works is fixed in the app.
const crypto = require('crypto');
const fs = require('fs');
const { sharedFile } = require('./files');

const MAX_TERMS = 60;
const TERM = /^[^\p{C}]{2,80}$/u;  // no control characters

function shuffled(list) {
  const copy = [...list];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = crypto.randomInt(i + 1);
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

function builtInPlan(file = sharedFile('study', 'plan.json')) {
  const plan = JSON.parse(fs.readFileSync(file, 'utf8'));
  const searches = Object.entries(plan.terms).flatMap(([set, terms]) => terms.map((term) => ({ term_set: set, term })));
  const { top_n, min_results, pause_seconds, retry_pause_seconds } = plan;
  return {
    version: plan.version, market: plan.market, assignment: null, planned: false,
    searches: shuffled(searches), limits: { top_n, min_results, pause_seconds, retry_pause_seconds },
  };
}

function between(value, low, high) {
  return Math.min(high, Math.max(low, Number(value) || low));
}

function isMarket(market) {
  const texts = (list) => Array.isArray(list) && list.length > 0 && list.every((text) => typeof text === 'string');
  try {
    new Intl.DateTimeFormat(market.locale, { timeZone: market.timezone });  // throws if unknown
    return /^[A-Z]{2}$/.test(market.country) && /^[a-z]{2}$/.test(market.language)
      && texts(market.reject_labels) && texts(market.reject_words) && Array.isArray(market.regions);
  } catch {
    return false;
  }
}

/** Turns the server's answer into a plan. Returns null if it is not usable. */
function planFromAssignment(answer) {
  if (!answer || !/^[0-9a-f]{32}$/.test(answer.assignment) || !isMarket(answer.market)) return null;
  const searches = (Array.isArray(answer.searches) ? answer.searches : []).slice(0, MAX_TERMS)
    .filter((search) => search && typeof search.term === 'string' && TERM.test(search.term))
    .map((search) => ({ term_set: String(search.term_set || '').slice(0, 20), term: search.term }));
  if (!searches.length) return null;
  const limits = answer.limits || {};
  const [shortest, longest] = Array.isArray(limits.pause_seconds) ? limits.pause_seconds : [];
  const pause = between(shortest, 5, 120);
  return {
    version: String(answer.plan).slice(0, 40), market: answer.market, assignment: answer.assignment,
    planned: !!answer.planned, searches,
    limits: {
      top_n: between(limits.top_n, 10, 30), min_results: between(limits.min_results, 1, 30),
      pause_seconds: [pause, between(longest, pause, 180)],
      retry_pause_seconds: between(limits.retry_pause_seconds, 5, 300),
    },
  };
}

module.exports = { builtInPlan, planFromAssignment };
