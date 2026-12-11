'use strict';
// A stand-in for the app's updater (`RELATE_DESKTOP_TEST_UPDATER`): `node updater.js REF`. RELATE_STANDIN_UPDATER picks the run:
// ok (two step lines, exit 0) | fail (exit 1 with a line on stderr) | offline-once (exit 75 the first time, then ok; the first
// time is told by a file named in RELATE_STANDIN_UPDATER_MARK). It appends REF to RELATE_STANDIN_UPDATER_LOG when that is set.
const fs = require('node:fs');

const mode = process.env.RELATE_STANDIN_UPDATER || 'ok';
const ref = process.argv[2];
if (process.env.RELATE_STANDIN_UPDATER_LOG) fs.appendFileSync(process.env.RELATE_STANDIN_UPDATER_LOG, `${ref}\n`);
if (mode === 'fail') { process.stderr.write('The build stopped.\n'); process.exit(1); }
if (mode === 'offline-once') {
  const mark = process.env.RELATE_STANDIN_UPDATER_MARK;
  if (!fs.existsSync(mark)) { fs.writeFileSync(mark, 'x'); process.exit(75); }
}
process.stdout.write('Step 1 of 2: Fetching the version\nStep 2 of 2: Building the app\n');
