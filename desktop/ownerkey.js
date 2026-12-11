'use strict';
// The owner key in the login Keychain (switch app_setup). A stub: piece P4 fills it. Nothing here touches the Keychain yet.
// Interface (docs in the contract): available(), has(), make(), importFile(path), use(reason, fn).
const NOT_BUILT = 'not built yet';

function available() { return false; }
async function has() { throw new Error(NOT_BUILT); }
async function make() { throw new Error(NOT_BUILT); }
async function importFile(_path) { throw new Error(NOT_BUILT); } // eslint-disable-line no-unused-vars
async function use(_reason, _fn) { throw new Error(NOT_BUILT); } // eslint-disable-line no-unused-vars

module.exports = { available, has, make, importFile, use };
