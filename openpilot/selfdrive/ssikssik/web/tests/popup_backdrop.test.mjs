import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../js/shared/ui/navigation.js", import.meta.url), "utf8");
const gestures = source.slice(0, source.indexOf("function clearPageTransitionClasses"));

function harness() {
  const handlers = {};
  const document = { addEventListener(type, fn) { handlers[type] = fn; } };
  vm.runInNewContext(gestures, { document, Event, Date: { now: () => 1000 } });
  const dialog = {
    open: true,
    matches: selector => selector.startsWith("dialog") && dialog.open,
    getBoundingClientRect: () => ({ left: 20, top: 50, right: 380, bottom: 800 }),
    close() { this.open = false; },
    requestClose() { this.close(); },
  };
  const outside = { target: dialog, button: 0, detail: 1, clientX: 200, clientY: 30 };
  const padding = { ...outside, clientY: 55 };
  return { handlers, dialog, outside, padding };
}

test("only a click starting and ending outside dismisses a tool dialog", () => {
  const { handlers, dialog, outside, padding } = harness();
  handlers.pointerdown(padding);
  handlers.click(padding);
  assert.equal(dialog.open, true);
  handlers.pointerdown(padding);
  let stopped = false;
  handlers.click({ ...outside, stopImmediatePropagation() { stopped = true; } });
  assert.equal(stopped, true);
  assert.equal(dialog.open, true);
  handlers.pointerdown(outside);
  assert.equal(dialog.open, true);
  handlers.click(outside);
  assert.equal(dialog.open, false);
});

test("a running update can veto backdrop cancellation on older browsers", () => {
  const { handlers, dialog, outside } = harness();
  delete dialog.requestClose;
  let busy = true;
  dialog.dispatchEvent = event => {
    assert.equal(event.type, "cancel");
    if (busy) event.preventDefault();
    return !event.defaultPrevented;
  };
  handlers.pointerdown(outside);
  handlers.click(outside);
  assert.equal(dialog.open, true);
  busy = false;
  handlers.pointerdown(outside);
  handlers.click(outside);
  assert.equal(dialog.open, false);
});

test("rapid backdrop taps survive double-tap suppression without allowing click-through", () => {
  const { handlers, dialog, outside } = harness();
  function tap(target) {
    let prevented = false;
    handlers.touchend({ target, changedTouches: [outside], cancelable: true, preventDefault() { prevented = true; } });
    return prevented;
  }
  const button = { matches: () => false };
  assert.equal(tap(button), false);
  assert.equal(tap(dialog), false);
  assert.equal(tap({ matches: selector => selector.includes(".setting-sheet-backdrop") }), false);
  assert.equal(tap(button), true);
});
