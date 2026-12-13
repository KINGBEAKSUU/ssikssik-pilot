"use strict";

((target) => {
  const createFocusTrap = target.SsikssikUI?.dialog?.createFocusTrap;
  if (typeof createFocusTrap === "function") target.createFocusTrap = createFocusTrap;
})(globalThis);
