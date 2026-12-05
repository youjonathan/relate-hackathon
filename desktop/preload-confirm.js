'use strict';
const { contextBridge, ipcRenderer } = require('electron');

// All the Confirm window's page can reach: the view to show (who, the labelled lines, the exact text), a notice that the
// window was really shown and focused, and one answer, true for Confirm and false for Cancel. Main checks that the call comes from that window.
contextBridge.exposeInMainWorld('relateConfirm', {
  onShown: (callback) => { ipcRenderer.on('relate:confirm-shown', () => callback()); },
  view: () => ipcRenderer.invoke('relate:confirm-view'),
  answer: (confirmed) => ipcRenderer.invoke('relate:confirm-answer', confirmed === true),
});
