"use strict";

((target) => {
  const dialog = target.SsikssikUI?.dialog;
  if (!dialog) return;
  for (const name of [
    "openAppDialog",
    "appAlert",
    "appConfirm",
    "appPrompt",
    "appForm",
    "syncModalBodyLock",
  ]) {
    if (typeof dialog[name] === "function") target[name] = dialog[name];
  }
})(globalThis);
