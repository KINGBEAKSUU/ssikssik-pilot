// Only text independently found in the anonymous public main feed can reach MyMemory.
// Neither the remote URL nor a revision supplied by the device is used in an external URL.
const PUBLIC_COMMITS = "https://api.github.com/repos/ssikssik/ssikssik-pilot/commits";
const translations = new Map();
const encoder = new TextEncoder();
const PAGE_SIZE = 30;  // Matches pending_commits() in server/services/git_status.py

async function fetchJson(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 7000);
  try {
    const response = await fetch(url, {
      signal: controller.signal, credentials: "omit", referrerPolicy: "no-referrer", redirect: "error",
    });
    if (!response.ok) throw new Error("Translation unavailable");
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

function isEnglish(text) {
  return /[a-z]{2}/i.test(text) && !/[\u0400-\u052f\u3040-\u30ff\u3400-\u9fff가-힣]/u.test(text);
}

function paragraphs(text) {
  return text.trim().split(/\r?\n\s*\n/).map(p => p.trim());
}

function translatable(text) {
  return isEnglish(text) && !/@|https?:\/\/|^(?:[a-z-]+-by|docs-not-needed):/im.test(text);
}

// MyMemory accepts up to 500 UTF-8 bytes per query. Prefer whole sentences.
function chunks(text) {
  const parts = [];
  let current = "";
  for (const sentence of text.replace(/([.!?])\s+/g, "$1\n").split("\n")) {
    if (encoder.encode(current + " " + sentence).length > 500 && current) {
      parts.push(current);
      current = "";
    }
    if (encoder.encode(sentence).length <= 500) {
      current = current ? current + " " + sentence : sentence;
      continue;
    }
    for (const word of sentence.split(/\s+/)) {
      if (encoder.encode(word).length > 500) return [];
      if (encoder.encode(current + " " + word).length > 500) {
        parts.push(current);
        current = "";
      }
      current = current ? current + " " + word : word;
    }
  }
  return [...parts, current];
}

async function translateChunk(text) {
  if (translations.has(text)) return translations.get(text);
  const params = new URLSearchParams({ langpair: "en|ko", q: text });
  const result = await fetchJson("https://api.mymemory.translated.net/get?" + params);
  const ko = result.responseData?.translatedText;
  if (result.responseStatus !== 200 || result.quotaFinished) {
    throw new Error("Translation unavailable");
  }
  // A product name or identifier may have no Korean equivalent. Continue with the next message.
  if (typeof ko !== "string" || !/[가-힣]/.test(ko)) return text;
  if (translations.size >= 256) translations.delete(translations.keys().next().value);
  translations.set(text, ko);
  return ko;
}

async function translateText(text, active) {
  const output = [];
  for (const paragraph of paragraphs(text)) {
    const parts = translatable(paragraph) ? chunks(paragraph.replace(/\r?\n/g, " ")) : [];
    const translated = [];
    for (const part of parts) {
      if (!active()) return text;
      translated.push(await translateChunk(part));
    }
    output.push(translated.join(" ") || paragraph);
  }
  return output.join("\n\n");
}

export async function translatePreview(data, offset, active, update) {
  if (data.branch !== "main" || !data.commits.some(c => [c.subject, c.body].some(t => paragraphs(t || "").some(translatable)))) return;
  const page = Math.floor(offset / PAGE_SIZE) + 1;
  let feed;
  try {
    feed = await fetchJson(PUBLIC_COMMITS + "?sha=main&per_page=" + PAGE_SIZE + "&page=" + page);
  } catch {
    return;
  }
  if (!Array.isArray(feed)) return;
  const verified = data.commits.map(({ hash, subject, body }) => {
    if (!/^[0-9a-f]{4,40}$/.test(hash)) return null;
    const source = feed.find(item => item.sha?.startsWith(hash))?.commit?.message;
    if (typeof source !== "string") return null;
    const [title, ...rest] = paragraphs(source);
    const message = { subject: title.replace(/\r?\n/g, " "), body: rest.join("\n\n") };
    return message.subject === subject && message.body === paragraphs(body || "").join("\n\n") ? message : null;
  });

  // Titles first, so one long description doesn't hold up the rest of the list.
  for (const field of ["subject", "body"]) {
    for (const [index, message] of verified.entries()) {
      if (!active()) return;
      if (!message || !paragraphs(message[field]).some(translatable)) continue;
      try {
        const ko = await translateText(message[field], active);
        if (active() && ko !== message[field] && /[가-힣]/.test(ko)) update(index, field, ko);
      } catch {
        // Offline or quota exhausted: keep the original and stop sending requests.
        return;
      }
    }
  }
}
