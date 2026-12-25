const fs = require('node:fs');
const vm = require('node:vm');

// Load the real URL helper without replacing the fixture's state, DOM or storage.
module.exports = (pathname = '/') => {
  const sandbox = vm.createContext({location: {pathname}, window: {}, MaaStorage: {get() {}}});
  vm.runInContext(fs.readFileSync('web/core/state.js', 'utf8'), sandbox, {filename: 'core/state'});
  return sandbox.appUrl;
};
