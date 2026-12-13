import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";
import { dashcamUploadStats } from "../src/features/logs/upload_summary.js";

const source = await readFile(new URL("../src/features/logs/dashcam.js", import.meta.url), "utf8");
const uploadFunction = source.slice(source.indexOf("async function uploadDashcamSegments("), source.indexOf("async function uploadRecentDashcamSegments("));

async function runUpload(scope, confirm = true, checked = true, interactive = true) {
  const requests = [];
  const summaries = [];
  const context = vm.createContext({
    dashcamUploadActiveJobId: null,
    getRememberedDashcamUploadJob: () => null,
    getUIText: (_key, fallback) => fallback,
    showAppToast: (message) => { throw new Error(message); },
    openAppDialog: async (options) => {
      assert.equal(options.choices[0].value, "default");
      assert.equal(options.choices[0].current, true);
      return scope;
    },
    appConfirm: async () => confirm,
    shareOptionHtml: () => "",
    uploadReasonFormHtml: () => "",
    bindUploadReasonForm: () => () => ({ text: "완만한 코너" }),
    escapeHtml: String,
    document: { getElementById: (id) => id === "dashcamNote" ? { value: "  완만한 코너  " } : { checked } },
    dashcamUploadConfirmHtml: (stats) => { summaries.push(stats); return "summary"; },
    dashcamUploadStats,
    postJson: async (url, body) => {
      requests.push({ url, ...body });
      if (url.endsWith("/summary")) return { reasonSupported: true, summaries: [{
        segment: "route--0",
        files: [
          { name: "qcamera.ts", size: 10 }, { name: "rlog.zst", size: 20 },
          ...(body.includeAllFiles ? [{ name: "ecamera.hevc", size: 100 }, { name: "fcamera.hevc", size: 200 }] : []),
        ],
      }] };
      return { job_id: "job" };
    },
    rememberDashcamUploadJob() {},
    clearRememberedDashcamUploadJob() {},
    pollDashcamUploadJob: async () => ({ ok: true, uploaded: 1, total: 1, results: [] }),
    isDashcamUploadCanceledError: () => false,
  });
  vm.runInContext(uploadFunction, context);
  await context.uploadDashcamSegments(["route--0"], {
    confirm: interactive, showProgress: false, showResult: false, showSuccessToast: false,
  });
  return { requests, summaries };
}

for (const scope of ["default", "all"]) {
  test(`upload ${scope} uses the same scope for confirmation and transfer`, async () => {
    const { requests, summaries } = await runUpload(scope);
    assert.equal(requests.length, 2);
    assert.equal(requests[1].reason.text, "완만한 코너");
    assert.equal(requests[1].share, true);
    assert.equal(requests[0].includeAllFiles, scope === "all");
    assert.equal(requests[1].includeAllFiles, scope === "all");
    assert.equal(summaries[0].files, scope === "all" ? 4 : 2);
    assert.equal(summaries[0].bytes, scope === "all" ? 330 : 30);
  });
}

test("the only upload destination is the NAS", async () => {
  const { requests } = await runUpload("default");
  assert.equal(requests[1].url, "/api/dashcam/upload/start");
  assert.equal(requests[1].target, "web");
});

test("canceling file selection sends no request", async () => {
  assert.equal((await runUpload(null)).requests.length, 0);
});

test("canceling size confirmation never starts an upload", async () => {
  const { requests } = await runUpload("all", false);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/dashcam/upload/summary");
});

test("unchecked and non-interactive uploads never request shares", async () => {
  assert.equal((await runUpload("all", true, false)).requests.at(-1).share, false);
  assert.equal((await runUpload("default", true, true, false)).requests.at(-1).share, false);
});

test("segment results only open NAS-issued links and escape driving notes", () => {
  const context = vm.createContext({
    dashcamUploadStats, DASHCAM_UPLOAD_RESULT_VISIBLE_LIMIT: 5,
    getUIText: (_key, fallback) => fallback,
    escapeHtml: (text) => String(text).replaceAll("<", "&lt;"),
    dashcamUploadSummaryLabel: () => "summary",
    formatLogBytes: () => "1 MB",
  });
  vm.runInContext(source.slice(source.indexOf("function dashcamUploadConfirmHtml("), source.indexOf("async function showDashcamUploadResult(")), context);
  const confirmation = context.dashcamUploadConfirmHtml({ segments: 2 }) + context.shareOptionHtml();
  assert.match(confirmation, /id="dashcamShare" type="checkbox" checked/);
  const link = "https://logs.ssikssik.synology.me/s/" + "a".repeat(43);
  const html = context.dashcamUploadResultHtml({
    share: true, note: "<script>note", results: [
      { segment: "route--0", ok: true, shareUrl: link },
      { segment: "route--1", ok: true, shareUrl: "https://example.org/s/other" },
      { segment: "route--2", ok: false, shareUrl: link },
    ],
  });
  assert.ok(html.includes(link));
  assert.equal(html.split("OK · Open").length, 2);
  assert.match(html, /Some links are unavailable/);
  assert.doesNotMatch(html, /<script>|example.org/);
});
