// Options for automatic tests. They only work together with a test page on this very
// computer, so nobody can use them to redirect a real measurement.
const path = require('path');

const LOCAL = /^http:\/\/127\.0\.0\.1:\d+$/;

/** --test-site=URL --test-profile=FOLDER --test-server=URL --test-invitation=CODE
 *  --test-run=measurement|comparison --test-language=de --test-plan=FILE */
function readTestOptions(commandLine) {
  const read = (name) => commandLine.find((option) => option.startsWith(`--test-${name}=`))?.split('=').slice(1).join('=');
  const site = read('site');
  if (!site || !LOCAL.test(site)) return {};
  const server = read('server');
  return {
    site, server: server && LOCAL.test(server) ? server : undefined, profile: read('profile') && path.resolve(read('profile')),
    plan: read('plan'), invitation: read('invitation'), run: read('run'), language: read('language'),
  };
}

module.exports = { readTestOptions };
