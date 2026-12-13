export function bluetoothDeviceName({ name, address }) {
  const label = (name || "").trim();
  return label.replaceAll("-", ":").toUpperCase() === address.toUpperCase() ? "" : label;
}

export function obdTransport(uuids) {
  const services = (uuids || []).map(uuid => uuid.toLowerCase());
  if (services.includes("0000fff0-0000-1000-8000-00805f9b34fb")) return "ble";
  if (services.includes("00001101-0000-1000-8000-00805f9b34fb")) return "spp";
  return null;
}

export function canChangeBluetooth(state, action) {
  if (!state?.runtime?.alive) return false;
  if (action === "radio") return !state.imageRequired;
  if (action === "scan") return radioStatus(state) === "ready";
  return true;
}

export function groupBluetoothDevices(devices, obdAddress, b1Address) {
  const saved = [], nearby = [], unknown = [];
  for (const device of devices) {
    if (device.paired || device.address === obdAddress || device.address === b1Address) saved.push(device);
    else if (bluetoothDeviceName(device)) nearby.push(device);
    else unknown.push(device);
  }
  return { saved, nearby, unknown };
}

export function splitGesture(token) {
  const [base, gesture = "single"] = token.split("@");
  return [base, gesture];
}

export function gestureToken(base, gesture) {
  return gesture === "single" ? base : `${base}@${gesture}`;
}

export function mappingButtons(mapping) {
  return [...new Set(Object.keys(mapping).map(token => splitGesture(token)[0]))];
}

export function learnEvents(mapping, events) {
  let changed = false;
  for (const event of events) {
    if (event.reason !== "test") continue;
    const base = splitGesture(event.button)[0];
    if (!(base in mapping)) { mapping[base] = "none"; changed = true; }
    if (!(event.button in mapping)) { mapping[event.button] = "none"; changed = true; }
  }
  return changed;
}
export const BUTTON_ACTIONS = ["accelCruise", "decelCruise", "gapAdjustCruise", "lfaButton", "cancel"];
export const REMOTE_ACTIONS = ["none", ...BUTTON_ACTIONS, ...BUTTON_ACTIONS.map(button => `${button}Long`),
  "laneLeft", "laneRight", "blinkerLeft", "blinkerRight", "paddleDecel", "carrotCruise", "hazard", "hazardFast"];

export function gestureOptions(device) {
  return device.gestures || Object.fromEntries(["double", "long"].map(kind =>
    [kind, Object.entries(device.mapping || {}).some(([key, action]) => key.endsWith(`@${kind}`) && action !== "none")]));
}

export function radioStatus(state) {
  if (state?.imageRequired) return "needsImage";
  if (!state?.radioEnabled) return "radioOff";
  const adapter = state.adapters?.find(a => a.powered);
  if (!state.available || !adapter) return "unavailable";
  return adapter.discovering ? "scanning" : "ready";
}
