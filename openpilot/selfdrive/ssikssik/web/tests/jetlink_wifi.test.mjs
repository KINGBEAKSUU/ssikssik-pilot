import assert from "node:assert/strict";
import test from "node:test";
import { wifiActions } from "../src/features/settings/jetlink_wifi.js";

test("Jetson trust requires the USB fingerprint, enabled USB and stationary editing", () => {
  const confirm = { enabled: true, editable: true, state: "confirm", peer: "a".repeat(64) };
  assert.deepEqual(wifiActions({ ...confirm, enabled: false }), []);
  assert.deepEqual(wifiActions({ ...confirm, editable: false }), []);
  assert.deepEqual(wifiActions({ ...confirm, state: "off", peer: null }), ["find"]);
  assert.deepEqual(wifiActions({ ...confirm, peer: null }), ["find", "stop"]);
  assert.deepEqual(wifiActions(confirm), ["trust", "stop"]);
});

test("only a trusted Jetson can sync, and a different host needs fresh pairing", () => {
  const paired = { enabled: true, editable: true, trusted: true, state: "sent", peer: "a".repeat(64) };
  assert.deepEqual(wifiActions(paired), ["sync", "stop"]);
  assert.deepEqual(wifiActions({ ...paired, state: "different" }), ["stop"]);
  assert.deepEqual(wifiActions({ ...paired, editable: false }), []);
});
