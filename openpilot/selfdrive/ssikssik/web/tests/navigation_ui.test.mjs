import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

globalThis.window = {};

const { WEB_SETTINGS_GROUPS } = await import("../src/features/tools/web_settings/schema.js");
const { selectCurrentGuidanceImageName } = await import("../src/features/drive/contents/ssikssik_navi/overlay.js");
const appRealtimeSource = await readFile(
  new URL("../js/realtime/app_realtime.js", import.meta.url),
  "utf8",
);

function navigationItems() {
  return WEB_SETTINGS_GROUPS.find((group) => group.id === "navigation")?.items || [];
}

test("ssikssik Navi settings expose tap fullscreen and every supported map theme", () => {
  const items = navigationItems();
  assert.ok(items.some((item) => item.id === "carrot_navi_fullscreen_on_tap"));

  const { fields } = items.find((item) => item.id === "carrot_navi_map_appearance");
  assert.equal(fields.find((field) => field.paramName === "ClusterNaviMapType").control, "toggle");
  const theme = fields.find((field) => field.paramName === "ClusterNaviMapTheme");
  assert.deepEqual(theme?.options.map((option) => option.value), ["0", "1", "2"]);
});

test("satellite map switch writes 0/1 and rolls back a failed save", async (t) => {
  let component;
  const writes = [];
  globalThis.WebSettingsComponents = { register: (_, definition) => { component = definition; } };
  globalThis.bulkGet = async () => ({ ClusterNaviMapType: "1" });
  globalThis.setParam = async (key, value) => {
    writes.push([key, value]);
    if (value === 1) throw new Error("save failed");
  };
  t.after(() => {
    delete globalThis.WebSettingsComponents;
    delete globalThis.bulkGet;
    delete globalThis.setParam;
  });
  await import("../src/features/tools/web_settings/param_selects.js");
  const input = {
    type: "checkbox", dataset: { paramName: "ClusterNaviMapType" }, disabled: true,
    addEventListener(event, callback) { this[event] = callback; },
  };
  const container = { dataset: {}, querySelectorAll: () => [input] };
  await component.bind({ querySelectorAll: () => [container] });
  assert.equal(input.checked, true);
  input.checked = false;
  await input.change();
  input.checked = true;
  await input.change();
  assert.deepEqual(writes, [["ClusterNaviMapType", 0], ["ClusterNaviMapType", 1]]);
  assert.equal(input.checked, false);
  assert.equal(input.disabled, false);
});

test("current maneuver prefers the full native card and uses compact only as fallback", () => {
  const selectFrom = (...names) => selectCurrentGuidanceImageName((name) => names.includes(name));
  assert.equal(selectFrom("tbt_current_compact", "tbt_current_full"), "tbt_current_full");
  assert.equal(selectFrom("tbt_current_compact"), "tbt_current_compact");
  assert.equal(selectFrom(), "");
});

test("ssikssik Navi fullscreen remains user-gesture driven and follows workspace lifecycle", () => {
  assert.match(appRealtimeSource, /getElementById\("carrotNaviPane"\)/);
  assert.match(appRealtimeSource, /pane\.addEventListener\("click"/);
  assert.match(appRealtimeSource, /carrot_navi_fullscreen_on_tap/);
  assert.match(appRealtimeSource, /requestSsikssikFullscreen\(\{ quiet: false \}\)/);
  assert.match(appRealtimeSource, /drive:workspacelayoutchange/);
  assert.match(appRealtimeSource, /drive:workspacecontentchange/);
});
