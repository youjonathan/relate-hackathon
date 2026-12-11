'use strict';
// The Windows form of the two process questions main.js asks the Mac's `ps` and `kill`: what is the command line of process PID,
// and end process PID with what it started. Used only when process.platform is 'win32'; `exec` is a seam for tests.
const { execFileSync } = require('node:child_process');

// The command line of a process, or null when it is gone. Quote marks are removed so a path with spaces compares the way the Mac's `ps` shows it.
function commandOf(pid, exec = execFileSync) {
  if (!Number.isInteger(pid) || pid <= 0) return null;
  try {
    const script = `(Get-CimInstance Win32_Process -Filter 'ProcessId=${pid}').CommandLine`;
    const out = String(exec('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { encoding: 'utf8', windowsHide: true, timeout: 15000 })).trim();
    return out ? out.replace(/"/g, '') : null;
  } catch { return null; }
}

// Ends the process and its children (taskkill /T); true when taskkill said it did, false when there was nothing to end or it failed.
async function killTree(pid, exec = execFileSync) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try { exec('taskkill.exe', ['/PID', String(pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore', timeout: 15000 }); return true; } catch { return false; }
}

module.exports = { commandOf, killTree };
