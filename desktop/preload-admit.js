'use strict';
const { contextBridge, ipcRenderer } = require('electron');

// All the admit sheet's page can reach: what to show (the key id, the teammate's key fingerprint), a notice that the
// sheet was really shown and focused, and one answer, true for "They match" and false for anything else. Main checks
// that the call comes from that sheet. The owner key never comes near this page: macOS's own prompt is shown by main.
contextBridge.exposeInMainWorld('relateAdmit', {
  onShown: (callback) => { ipcRenderer.on('relate:admit-shown', () => callback()); },
  view: () => ipcRenderer.invoke('relate:admit-view'),
  answer: (matches) => ipcRenderer.invoke('relate:admit-answer', matches === true),
});
