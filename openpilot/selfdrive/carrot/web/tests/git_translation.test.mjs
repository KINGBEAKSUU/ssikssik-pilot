import assert from "node:assert/strict";
import test from "node:test";
import { translatePreview } from "../src/features/tools/git_translation.js";

const commit = { hash: "abc123456", subject: "Improve preview", body: "Keep the original.\n\nCo-authored-by: Demo <demo@example.invalid>" };
const preview = (changes = {}) => ({ branch: "main", commits: [commit], ...changes });

function mockServices(t, published = commit, translate = () => ({ responseStatus: 200, responseData: { translatedText: "한글 번역" } })) {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(options.credentials, "omit");
    assert.equal(options.referrerPolicy, "no-referrer");
    assert.equal(options.redirect, "error");
    requests.push(url);
    const { origin, searchParams } = new URL(url);
    if (origin === "https://api.github.com") {
      return Response.json([{ sha: published.hash.padEnd(40, "0"), commit: { message: published.subject + "\n\n" + published.body } }]);
    }
    assert.equal(origin, "https://api.mymemory.translated.net");
    assert.equal(searchParams.get("langpair"), "en|ko");
    return Response.json(translate(searchParams.get("q")));
  });
  return requests;
}

test("only matching public English title and body are sent, never author trailers", async t => {
  const requests = mockServices(t);
  const changes = [];
  await translatePreview(preview(), 0, () => true, (...args) => changes.push(args));
  assert.deepEqual(requests.slice(1).map(url => new URL(url).searchParams.get("q")), ["Improve preview", "Keep the original."]);
  assert.deepEqual(changes, [[0, "subject", "한글 번역"], [0, "body", "한글 번역\n\nCo-authored-by: Demo <demo@example.invalid>"]]);
  await translatePreview(preview(), 0, () => true, () => {});
  assert.equal(requests.filter(url => url.includes("mymemory")).length, 2);
});

test("skip Korean, other branches, unpublished and modified messages", async t => {
  const requests = mockServices(t);
  const changes = [];
  const translate = data => translatePreview(data, 0, () => true, (...args) => changes.push(args));
  await translate(preview({ branch: "other" }));
  await translate(preview({ commits: [{ ...commit, subject: "UI 수정", body: "Git 변경" }] }));
  assert.equal(requests.length, 0);
  await translate(preview({ commits: [{ ...commit, hash: "deafbeef" }, { ...commit, body: "Private text" }] }));
  assert.equal(requests.length, 1);
  assert.deepEqual(changes, []);
  assert.equal(requests[0], "https://api.github.com/repos/ssikssik/ssikssik-pilot/commits?sha=main&per_page=30&page=1");
});

test("long paragraphs respect the byte limit and keep URLs out of the translator", async t => {
  const long = { ...commit, subject: "긴 메시지", body: "Allow ← and → ".repeat(70).trim() + "\n\nSee https://example.org" };
  const requests = mockServices(t, long);
  const changes = [];
  await translatePreview(preview({ commits: [long] }), 0, () => true, (...args) => changes.push(args));
  const chunks = requests.slice(1).map(url => new URL(url).searchParams.get("q"));
  assert.ok(chunks.length > 1);
  assert.ok(chunks.every(chunk => Buffer.byteLength(chunk) <= 500));
  assert.equal(chunks.join(" "), long.body.split("\n")[0]);
  assert.ok(changes[0][2].endsWith("See https://example.org"));
});

test("offline, quota errors and stale dialogs leave originals intact", async t => {
  const data = { ...commit, subject: "Another update" };
  const requests = mockServices(t, data, () => ({ responseStatus: 429, quotaFinished: true }));
  const changes = [];
  const run = active => translatePreview(preview({ commits: [data] }), 0, active, (...args) => changes.push(args));
  await run(() => true);
  assert.equal(requests.length, 2);
  await run(() => false);
  assert.equal(requests.filter(url => url.includes("mymemory")).length, 1);
  globalThis.fetch.mock.mockImplementation(() => { throw new Error("offline"); });
  await run(() => true);
  assert.deepEqual(changes, []);
});

test("an untranslated identifier does not block the English description", async t => {
  const message = { ...commit, subject: "Jetlink", body: "Improve model switching." };
  mockServices(t, message, q => ({ responseStatus: 200, responseData: { translatedText: q === "Jetlink" ? q : "모델 전환 개선" } }));
  const changes = [];
  await translatePreview(preview({ commits: [message] }), 0, () => true, (...args) => changes.push(args));
  assert.deepEqual(changes, [[0, "body", "모델 전환 개선"]]);
});
