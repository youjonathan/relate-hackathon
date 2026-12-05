'use strict';
const { contextBridge, ipcRenderer } = require('electron');

// All the Confirm window's page can reach: the view to show (who, the labelled lines, the exact text) and one
// answer, true for Confirm and false for Cancel. Main checks that the call comes from that window.
contextBridge.exposeInMainWorld('relateConfirm', {
  view: () => ipcRenderer.invoke('relate:confirm-view'),
  answer: (confirmed) => ipcRenderer.invoke('relate:confirm-answer', confirmed === true),
});
