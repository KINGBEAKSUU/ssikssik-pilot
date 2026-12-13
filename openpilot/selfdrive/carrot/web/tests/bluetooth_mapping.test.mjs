import assert from "node:assert/strict";
import test from "node:test";
import { radioStatus, bluetoothDeviceName, groupBluetoothDevices, mappingButtons, gestureToken, splitGesture, learnEvents, BUTTON_ACTIONS, REMOTE_ACTIONS, gestureOptions, canChangeBluetooth, obdTransport } from "../src/features/tools/bluetooth_mapping.js";

test("setup stays available while moving with assist enabled and a live input service", () => {
  const state = { runtime: { alive: true, stationary: false, started: true }, radioEnabled: true, available: true, adapters: [{ powered: true }] };
  for (const action of ["radio", "scan", "pair", "obd-select", "device-config", "learn", undefined]) {
    assert.equal(canChangeBluetooth(state, action), true);
    assert.equal(canChangeBluetooth({ ...state, runtime: { alive: false } }, action), false);
    assert.equal(canChangeBluetooth(null, action), false);
  }
  assert.equal(canChangeBluetooth({ ...state, imageRequired: true }, "radio"), false);
  assert.equal(canChangeBluetooth({ ...state, radioEnabled: false }, "scan"), false);
  assert.equal(canChangeBluetooth({ ...state, adapters: [{ powered: true, discovering: true }] }, "scan"), false);
});

test("paired OBD choices recognize BLE FFF0 and classic SPP services", () => {
  const ble = "0000fff0-0000-1000-8000-00805f9b34fb", spp = "00001101-0000-1000-8000-00805f9b34fb";
  assert.equal(obdTransport([ble]), "ble");
  assert.equal(obdTransport([spp, ble.toUpperCase()]), "ble");
  assert.equal(obdTransport([spp]), "spp");
  assert.equal(obdTransport(["00001812-0000-1000-8000-00805f9b34fb"]), null);
  assert.equal(obdTransport(undefined), null);
});

test("physical indicators and optional gestures preserve independent mappings", () => {
  assert.ok(REMOTE_ACTIONS.includes("blinkerLeft"));
  assert.ok(REMOTE_ACTIONS.includes("blinkerRight"));
  assert.ok(REMOTE_ACTIONS.includes("hazard"));
  assert.ok(REMOTE_ACTIONS.includes("laneLeft"));
  const mapping = { left: "blinkerLeft", "left@long": "blinkerRight" };
  assert.deepEqual(gestureOptions({ mapping }), { double: false, long: true });
  assert.deepEqual(gestureOptions({ mapping, gestures: { double: false, long: false } }), { double: false, long: false });
  assert.equal(mapping["left@long"], "blinkerRight");
  assert.deepEqual(gestureOptions({ mapping: {} }), { double: false, long: false });
});

test("every native button has a separately selectable one-shot long action", () => {
  for (const button of BUTTON_ACTIONS) {
    assert.ok(REMOTE_ACTIONS.includes(button));
    assert.ok(REMOTE_ACTIONS.includes(`${button}Long`));
  }
  assert.equal(new Set(REMOTE_ACTIONS).size, REMOTE_ACTIONS.length);
  const mapping = { up: 'accelCruiseLong' };
  assert.deepEqual(mappingButtons(mapping), ['up']);
  assert.equal(gestureToken('up', 'single'), 'up');
});

test("existing single mappings and new gestures share one button row", () => {
  assert.deepEqual(mappingButtons({ up: "accelCruise", "up@double": "carrotCruise", "key:115@long": "paddleDecel" }), ["up", "key:115"]);
  assert.equal(gestureToken("key:115", "single"), "key:115");
  assert.equal(gestureToken("key:115", "double"), "key:115@double");
  assert.deepEqual(splitGesture("tap:300:500@long"), ["tap:300:500", "long"]);
});

test("all test events between polls are learned without changing assigned actions", () => {
  const mapping = { "key:115": "accelCruise", "key:115@double": "carrotCruise" };
  assert.ok(learnEvents(mapping, [
    { button: "key:115@double", reason: "test" },
    { button: "key:114@long", reason: "test" },
    { button: "key:30", reason: "test" },
    { button: "key:31", reason: "sent" },
  ]));
  assert.deepEqual(mapping, { "key:115": "accelCruise", "key:115@double": "carrotCruise", "key:114": "none", "key:114@long": "none", "key:30": "none" });
  assert.equal(learnEvents(mapping, [{ button: "key:114@long", reason: "test" }]), false);
});

test("Bluetooth keeps paired remotes and selected OBD and B1 devices in the saved list", () => {
  const remote = { address: "01", paired: true };
  const obd = { address: "02", name: "ELM327" };
  const b1 = { address: "03", name: "Carrot-B1" };
  const nearby = { address: "04", name: "Remote" };
  assert.deepEqual(groupBluetoothDevices([remote, nearby, obd, b1], obd.address, b1.address),
    { saved: [remote, obd, b1], nearby: [nearby], unknown: [] });
});

test("Bluetooth keeps unnamed devices discoverable without repeating the MAC as a name", () => {
  const devices = [{ address: "01" }, { address: "AA:BB:CC:DD:EE:FF", name: " aa-bb-cc-dd-ee-ff " }];
  assert.equal(bluetoothDeviceName(devices[1]), "");
  assert.deepEqual(groupBluetoothDevices(devices), { saved: [], nearby: [], unknown: devices });
});

test("Bluetooth setup distinguishes absent OS support from a powered-down radio", () => {
  const live = { radioEnabled: true, available: true };
  assert.equal(radioStatus({ imageRequired: true, radioEnabled: false }), "needsImage");
  assert.equal(radioStatus({ radioEnabled: false }), "radioOff");
  assert.equal(radioStatus({ ...live, adapters: [{ powered: false }] }), "unavailable");
  assert.equal(radioStatus({ ...live, adapters: [{ powered: true }] }), "ready");
  assert.equal(radioStatus({ ...live, adapters: [{ powered: true, discovering: true }] }), "scanning");
});
