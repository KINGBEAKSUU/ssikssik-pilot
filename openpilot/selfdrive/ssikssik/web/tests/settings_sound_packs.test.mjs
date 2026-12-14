import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const script = (file) => readFileSync(new URL(`../js/${file}.js`, import.meta.url), "utf8");
const tick = () => new Promise((resolve) => setImmediate(resolve));

function previewPage() {
  const window = new EventTarget();
  const document = Object.assign(new EventTarget(), { getElementById: () => null, querySelectorAll: () => [] });
  const view = () => ({ bind() {} });
  window.SsikssikSettingsRuntime = {
    aux: {}, catalog: {}, derived: { ids: {} }, docs: {}, context: {}, entry: { createController: view }, view: {},
    values: { peekValues: () => ({ values: { SoundLanguageSetting: "ko" } }) },
    search: { createInline: view, createPanel: view },
  };
  window.SsikssikUI = { settingRow: { createControl: view }, numericStepper: { create: view } };
  const played = [], timers = new Set();
  class Audio {
    constructor(url) { this.src = url; }
    play() {
      played.push({ src: this.src, audio: this });
      return this.fail ? Promise.reject(this.fail) : Promise.resolve();
    }
    pause() { this.paused = true; }
    removeAttribute() {}
    load() {}
  }
  const browser = {
    window, document, Audio, escapeHtml: String, CURRENT_PAGE: "", LANG: "ko",
    btnSettingSearch: null, btnSettingFabSearch: null, btnSettingFabProfileAdd: null,
    btnSettingFabFingerprint: null, btnSettingFabResetDefaults: null,
    setTimeout(fn, ms) { assert.equal(ms, 350); timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  };
  vm.runInNewContext(script("pages/setting"), browser);
  const advance = () => {
    assert.equal(timers.size, 1);
    const [next] = timers;
    timers.delete(next);
    next();
  };
  return { ...browser, played, timers, advance };
}

test("pack preview plays six samples once and cancels pending audio on close and hide", async () => {
  const page = previewPage();
  await page.playSoundPackSampleSequence("SoundTtsPack", 2);
  for (let i = 0; i < 6; i++) {
    const { src, audio } = page.played[i];
    assert.match(src, /^\/sound-assets\/sounds_tts_gemini\//);
    audio.onended();
    page.advance();
  }
  assert.equal(new Set(page.played.map(({ src }) => src)).size, 6);
  assert.equal(page.timers.size, 0);
  await page.playSoundPackSampleSequence("SoundChimePack", 5);
  const chime = page.played.at(-1).audio;
  const ended = chime.onended;
  ended();
  await page.playSoundPackSampleSequence("SoundChimePack", 3);
  assert.ok(chime.paused);
  ended();
  assert.equal(page.timers.size, 0);
  const current = page.played.at(-1).audio;
  assert.match(current.src, /sounds_chime_tesla\/engage.wav$/);
  page.closeSettingSheet();
  assert.ok(current.paused);
  await page.playSoundPackSampleSequence("SoundChimePack", 0);
  page.played.at(-1).audio.onended();
  page.document.hidden = true;
  page.document.dispatchEvent(new Event("visibilitychange"));
  assert.equal(page.timers.size, 0);
});

test("a missing preview advances once and a blocked later play stops the sequence", async () => {
  const page = previewPage();
  await page.playSoundPackSampleSequence("SoundTtsPack", 1);
  const audio = page.played[0].audio;
  audio.fail = new DOMException("missing", "NotSupportedError");
  audio.onended();
  page.advance();
  audio.onerror();
  await tick();
  audio.fail = new DOMException("blocked", "NotAllowedError");
  page.advance();
  await tick();
  assert.equal(page.played.length, 3);
  assert.equal(page.timers.size, 0);
  assert.ok(audio.paused);
});

function soundPage(failure = "") {
  const played = [];
  let socket;
  class AudioContext {
    state = "running";
    async decodeAudioData(url) {
      if (failure === "decode" && url.includes("_chime_")) throw new Error("corrupt");
      return { url };
    }
    createGain() { return { gain: {}, connect() {} }; }
    createBufferSource() { return { start() { played.push(this.buffer.url); }, connect() {}, stop() {} }; }
  }
  const window = Object.assign(new EventTarget(), { AudioContext });
  const browser = {
    window, document: Object.assign(new EventTarget(), { getElementById: () => null }),
    location: { protocol: "http:", host: "localhost" },
    localStorage: { getItem: (name) => name.includes("enabled") ? "1" : null },
    WebSocket: class { constructor() { socket = this; } },
    fetch: async (url) => ({
      ok: url.startsWith("/sound-assets/") && !(failure === "404" && url.includes("_chime_")),
      status: 404, arrayBuffer: async () => url,
    }),
  };
  vm.runInNewContext(script("realtime/web_sound"), browser);
  const send = async (state) => {
    socket.onmessage({ data: JSON.stringify({ type: "soundState", ...state }) });
    await tick();
  };
  return { played, send };
}

const packs = { soundDirectory: "sounds", ttsDirectory: "sounds_tts_clova", chimeDirectory: "sounds_chime_v2" };

test("live web audio uses the selected packs, preserves warning sounds and never replays on a pack change", async () => {
  const { played, send } = soundPage();
  await send({ ...packs, alert: 14 });
  await send({ ...packs, alert: 14, chimeDirectory: "sounds_chime_apple" });
  await send({ ...packs, alert: 1, tizi: true });
  for (const alert of [4, 5, 8]) await send({ ...packs, alert });
  await send({ ...packs, soundDirectory: "sounds_eng", alert: 14 });
  await send({ soundDirectory: "sounds_chs", alert: 1 });
  assert.deepEqual(played, [
    "/sound-assets/sounds_tts_clova/audio_lane_change.wav",
    "/sound-assets/sounds_chime_v2/engage_tizi.wav",
    "/sound-assets/sounds/warning_soft.wav",
    "/sound-assets/sounds/warning_immediate.wav",
    "/sound-assets/sounds/prompt_distracted.wav",
    "/sound-assets/sounds_eng/audio_lane_change.wav",
    "/sound-assets/sounds_chs/engage.wav",
  ]);
});

test("web audio falls back to the original chime on HTTP and decoding errors", async () => {
  for (const failure of ["404", "decode"]) {
    const { played, send } = soundPage(failure);
    await send({ ...packs, alert: 1 });
    assert.deepEqual(played, ["/sound-assets/sounds/engage.wav"]);
  }
});
