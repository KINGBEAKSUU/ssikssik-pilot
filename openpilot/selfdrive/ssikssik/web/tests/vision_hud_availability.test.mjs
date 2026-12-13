import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../js/realtime/app_realtime.js", import.meta.url), "utf8");
const start = source.indexOf("async function syncSsikssikVisionAvailability() {");
const end = source.indexOf("window.SsikssikVisionSyncAvailability", start);
assert.ok(start >= 0 && end > start);

for (const clusterHud of [0, 1]) {
  for (const enabled of [0, 1]) {
    test(`web video availability: HUD=${clusterHud}, vision=${enabled}`, async () => {
      let availability;
      const context = vm.createContext({
        fetchSsikssikDeviceRuntimeState: async () => ({ clusterHud, carrotVisionEnabled: enabled, changed: true }),
        isSsikssikRecordedReplayActive: () => false,
        isSsikssikVisionTestActive: () => false,
        updateSsikssikVisionAvailabilityUi: (available) => { availability = available; },
        syncSsikssikRealtimeLifecycle: () => {},
        getUIText: (_key, fallback) => fallback,
      });
      vm.runInContext(source.slice(start, end), context);
      assert.equal(await context.syncSsikssikVisionAvailability(), Boolean(enabled));
      assert.equal(availability, Boolean(enabled));
    });
  }
}
