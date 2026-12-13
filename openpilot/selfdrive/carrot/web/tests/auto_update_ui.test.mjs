import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

globalThis.window = globalThis;

const { WEB_SETTINGS_GROUPS } = await import("../src/features/tools/web_settings/schema.js");
const autoUpdateControllerSource = await readFile(
  new URL("../src/features/tools/web_settings/controller.js", import.meta.url),
  "utf8",
);
const toolsRuntimeSource = await readFile(
  new URL("../src/features/tools/runtime.js", import.meta.url),
  "utf8",
);

test("auto update reboot exposes off, Park, and one-second disengage or offroad choices", () => {
  const generalItems = WEB_SETTINGS_GROUPS.find((group) => group.id === "general")?.items || [];
  const reboot = generalItems.find((item) => item.id === "auto_update_reboot");

  assert.ok(reboot);
  assert.deepEqual(reboot.options.map((option) => option.value), ["off", "park", "disengaged"]);
  assert.equal(reboot.options[1].labelKey, "web_auto_update_reboot_park");
  assert.equal(reboot.options[2].labelKey, "web_auto_update_reboot_disengaged_or_offroad");
});

test("persistent automatic update failures surface once in Web and override stale update counts", () => {
  assert.match(autoUpdateControllerSource, /\["error", "reboot_blocked"\]/);
  assert.match(autoUpdateControllerSource, /lastAutoUpdateErrorEventId/);
  assert.match(autoUpdateControllerSource, /showAppToast/);
  assert.match(toolsRuntimeSource, /status\.auto_update/);
  assert.match(toolsRuntimeSource, /const hasUpdates = behind > 0 && !hasError/);
});

test("Git contention shows waiting without a false error or up-to-date badge", () => {
  const elements = new Map();
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, { classList: { toggle() {} }, dataset: {}, removeAttribute() {} });
      return elements.get(id);
    },
  };
  const start = toolsRuntimeSource.indexOf("function renderGitPullStatus(");
  const end = toolsRuntimeSource.indexOf("async function refreshGitPullStatus(", start);
  const render = new Function("document", "getUIText", `${toolsRuntimeSource.slice(start, end)}; return renderGitPullStatus;`)(document, (_, fallback) => fallback);
  render({ state: "busy", behind: 3 });
  assert.equal(elements.get("gitPullBadge").dataset.state, "waiting");
  assert.equal(elements.get("gitPullBadge").textContent, "…");
  render({ state: "busy", auto_update: { status: "error", error: "previous failure" } });
  assert.equal(elements.get("gitPullBadge").dataset.state, "error");
  render({ state: "ok", behind: 0, auto_update: { status: "idle" } });
  assert.equal(elements.get("gitPullBadge").dataset.state, "current");
});

test("only the commit label previews updates, and both Get actions run the same pull", async () => {
  const html = await readFile(new URL("../index.html", import.meta.url), "utf8");
  assert.match(html, /<button id="btnGitPull"[^>]*aria-controls="gitPreview"[^>]*>[\s\S]*?<\/button>\s*<button id="btnGitPullAction"/);
  const buttons = new Map();
  const action = { disabled: false };
  const calls = [];
  let confirmPull;
  const start = toolsRuntimeSource.indexOf("async function pullUpdate(");
  const end = toolsRuntimeSource.indexOf('bindOnce("btnGitSync"', start);
  const bind = new Function("document", "bindOnce", "openGitPreview", "runTool", "refreshToolsMetaInfo",
    "refreshGitPullStatus", "didGitPullUpdate", "showError", toolsRuntimeSource.slice(start, end));
  bind({ getElementById: () => action }, (id, fn) => buttons.set(id, fn),
    (confirm) => { calls.push("preview"); confirmPull = confirm; },
    (name) => calls.push(name), () => {}, () => {}, () => false);

  await buttons.get("btnGitPullAction")();
  assert.deepEqual(calls, ["git_pull"]);
  await buttons.get("btnGitPull")();
  assert.deepEqual(calls, ["git_pull", "preview"]);
  await confirmPull();
  assert.deepEqual(calls, ["git_pull", "preview", "git_pull"]);
  assert.equal(action.disabled, false);
});

test("preview keeps progress, errors and reboot consent in the original dialog", async t => {
  const { openGitPreview } = await import("../src/features/tools/git_preview.js");
  const elements = new Map();
  const node = () => ({
    classList: { toggle() {}, remove() {}, add() {} },
    parentElement: {}, firstElementChild: { style: {} },
    append() {}, replaceChildren() {}, focus() {},
    showModal() { this.open = true; }, close() { this.open = false; },
  });
  const get = name => {
    if (!elements.has(name)) elements.set(name, node());
    return elements.get(name);
  };
  const globals = {
    document: { createElement: node, getElementById: get },
    getUIText: (_, fallback) => fallback,
    getActionLabel: action => ({ running: action, done: action + " done", failed: action + " failed" }),
    getJson: async () => ({ state: "ok", behind: 1, commits: [{ hash: "abcd123", subject: "Update" }] }),
  };
  for (const [key, value] of Object.entries(globals)) {
    const old = globalThis[key];
    globalThis[key] = value;
    t.after(() => { if (old === undefined) delete globalThis[key]; else globalThis[key] = old; });
  }
  const dialog = get("gitPreview"), pull = get("gitPreviewPull"), cancel = get("gitPreviewCancel");
  let pulls = 0, reboots = 0, finish;
  const errors = [];
  const open = async () => {
    openGitPreview(report => {
      pulls++;
      report({ progress: 50, step_current: 1 });
      return new Promise(resolve => { finish = resolve; });
    }, async () => {
      if (++reboots === 1) throw new Error("offline");
    }, action => errors.push(action));
    await Promise.resolve();
  };

  await open();
  const pending = pull.onclick();
  await pull.onclick();
  assert.equal(pulls, 1);
  assert.ok(dialog.open && cancel.disabled && pull.disabled);
  assert.equal(get("gitPreviewProgress").firstElementChild.style.width, "50%");
  finish(true);
  await pending;
  assert.equal(reboots, 0);
  assert.equal(pull.textContent, "Reboot");
  assert.equal(cancel.textContent, "Later");
  cancel.onclick();
  assert.ok(!dialog.open);
  assert.equal(reboots, 0);

  await open();
  const second = pull.onclick();
  finish(true);
  await second;
  await pull.onclick();
  assert.deepEqual(errors, ["reboot"]);
  assert.equal(get("gitPreviewDetail").textContent, "offline");
  assert.equal(pull.textContent, "Reboot");
  await pull.onclick();
  assert.equal(pulls, 2);
  assert.equal(reboots, 2);
  assert.ok(dialog.open && pull.hidden);
  cancel.onclick();

  await open();
  const current = pull.onclick();
  finish(false);
  await current;
  assert.equal(get("gitPreviewMessage").textContent, "Up to date");
  assert.ok(dialog.open && pull.hidden);
  assert.equal(reboots, 2);
});
