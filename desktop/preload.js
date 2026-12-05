'use strict';
const { contextBridge } = require('electron');

// A sandboxed preload cannot read files, so the app's version comes in as a start argument.
const version = (process.argv.find((a) => a.startsWith('--relate-desktop-version=')) || '').split('=')[1] || '';

// The only thing the page can reach. The later piece (GitHub sign-in and one-click confirm) adds
// here, and only here: `signIn` state and `confirm(draftId, shownText)`. Nothing else is exposed.
contextBridge.exposeInMainWorld('relateDesktop', {
  isDesktop: true,
  version,
});
