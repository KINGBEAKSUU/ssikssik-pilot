import { translatePreview } from "./git_translation.js";

function commitRow(commit) {
  const row = document.createElement("li");
  const subject = document.createElement("strong");
  subject.textContent = commit.subject || commit.hash;
  row.append(subject);
  if (commit.body) {
    const body = document.createElement("p");
    body.textContent = commit.body;
    if (commit.body.length > 180 || commit.body.split("\n").length > 4) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = getUIText("tools_preview_body", "View message");
      details.append(summary, body);
      row.append(details);
    } else {
      row.append(body);
    }
  }
  const meta = document.createElement("small");
  meta.textContent = [commit.hash, commit.date].filter(Boolean).join(" · ");
  row.append(meta);
  const translated = {};
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "git-preview__translation";
  let original = false;
  function renderText() {
    subject.textContent = (!original && translated.subject) || commit.subject || commit.hash;
    const body = row.querySelector("p");
    if (body) body.textContent = (!original && translated.body) || commit.body;
    toggle.textContent = original ? getUIText("tools_preview_korean", "View Korean translation")
      : getUIText("tools_preview_original", "Auto-translated · View original");
  }
  toggle.onclick = () => {
    original = !original;
    renderText();
  };
  return {
    row,
    translate(field, value) {
      translated[field] = value;
      if (!toggle.parentNode) meta.append(toggle);
      renderText();
    },
  };
}

export function openGitPreview(pullUpdate) {
  const dialog = document.getElementById("gitPreview");
  if (dialog.open) return;
  const status = document.getElementById("gitPreviewStatus");
  const list = document.getElementById("gitPreviewList");
  const more = document.getElementById("gitPreviewMore");
  const cancel = document.getElementById("gitPreviewCancel");
  const pull = document.getElementById("gitPreviewPull");
  let revision;

  async function load() {
    more.disabled = true;
    pull.disabled = true;
    status.textContent = getUIText("tools_update_checking", "Checking for updates");
    try {
      const offset = list.childElementCount;
      const data = await getJson(`/api/tools/git_status?preview=1&offset=${offset}`);
      // Ignore responses left over from a previous opening of this dialog.
      if (!dialog.open || more.onclick !== load) return;
      if (data.state !== "ok") throw new Error("Git status unavailable");
      const next = [data.branch, data.head, data.target_head].join(":");
      if (offset && revision !== next) {
        list.replaceChildren();
        return load();
      }
      revision = next;
      if (!data.behind) {
        status.textContent = getUIText("tools_update_current", "Up to date");
        more.hidden = true;
        return;
      }
      if (!data.commits?.length) throw new Error("Missing commit list");
      const entries = data.commits.map(commitRow);
      list.append(...entries.map(entry => entry.row));
      if (typeof LANG !== "undefined" && LANG === "ko") {
        const active = () => dialog.open && more.onclick === load && revision === next && LANG === "ko";
        void translatePreview(data, offset, active, (i, field, value) => entries[i].translate(field, value));
      }
      const count = getUIText("git_update_commit_count", "{count} commits", { count: data.behind });
      status.textContent = [data.branch, count].filter(Boolean).join(" · ");
      more.textContent = getUIText("tools_preview_more", "Show more");
      more.hidden = list.childElementCount >= data.behind;
      more.disabled = false;
      pull.disabled = false;
    } catch {
      if (!dialog.open || more.onclick !== load) return;
      status.textContent = getUIText("tools_update_error", "Update check failed");
      more.textContent = getUIText("tools_preview_retry", "Retry");
      more.disabled = more.hidden = false;
    }
  }

  document.getElementById("gitPreviewTitle").textContent = getUIText("tools_update_notes_title", "What's in this update");
  list.replaceChildren();
  more.hidden = true;
  more.onclick = load;
  cancel.textContent = getUIText("cancel", "Cancel");
  cancel.onclick = () => dialog.close();
  pull.textContent = getUIText("tools_pull_action", "Get");
  pull.onclick = () => {
    dialog.close();
    pullUpdate();
  };
  dialog.showModal();
  list.parentElement.scrollTop = 0;
  load();
}
