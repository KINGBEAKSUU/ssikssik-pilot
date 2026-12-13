import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { groupSettingRows } from "../src/features/settings/setting_groups.js";

const { menu } = JSON.parse(readFileSync(new URL("../../../ssikssik_settings.json", import.meta.url)));

function renderGroup(id) {
  const group = menu.flatMap(category => category.groups).find(item => item.id === id);
  const rows = [];
  const bundles = [];
  const createElement = () => ({
    children: [],
    append(...items) { this.children.push(...items); },
    setAttribute(name, value) { this[name] = value; },
  });
  function render(section) {
    for (const settingName of section.params || []) {
      rows.push({
        dataset: { settingName },
        before: node => bundles.push(node),
        closest: () => null,
      });
    }
    section.groups?.forEach(render);
  }
  render(group);
  groupSettingRows({ ownerDocument: { createElement }, querySelectorAll: () => rows }, "ko");
  assert.equal(bundles.length, 1);
  const [button, body] = bundles[0].children;
  return { button, names: body.children.map(row => row.dataset.settingName) };
}

test("master switches remain outside their disclosures, independent of current values", () => {
  for (const [group, master, child] of [
    ["STEER", "AutoOvertakeEnabled", "AutoOvertakeReturnEnabled"],
    ["DISP_HUD", "ClusterHud", "ClusterHudCameraViewMode"],
  ]) {
    const { button, names } = renderGroup(group);
    assert(!names.includes(master));
    assert(names.includes(child));
    assert(!names.includes("KeepRightLaneTime"));
    assert.equal(button["aria-expanded"], "false");
    button.onclick();
    assert.equal(button["aria-expanded"], "true");
    assert.equal(renderGroup(group).button["aria-expanded"], "true");
    button.onclick();
  }
});

test("clock and volume pairs start expanded with their own original settings", () => {
  for (const [group, keys] of [
    ["SYS_PERF", ["CpuClockMode", "GpuClockMode"]],
    ["SYS_SOUND", ["SoundVolumeAdjust", "SoundVolumeAdjustEngage"]],
  ]) {
    const { button, names } = renderGroup(group);
    assert.deepEqual(names, keys);
    assert.equal(button["aria-expanded"], "true");
  }
});
