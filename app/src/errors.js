// Turns errors into something the volunteer can understand.

/** Returns { key, values } for a text in locales/*.json. */
function explain(error) {
  if (error.reason === 'blocked') return { key: 'error_blocked' };
  if (error.status) return { key: 'error_refused', values: { reason: error.reason || error.status } };
  if (error.syscall) return { key: 'error_local', values: { reason: error.message } };  // file system, not network
  return { key: 'error_offline' };
}

module.exports = { explain };
