import { translateHistory, translatePreview } from "./git_translation.js";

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

export function openGitPreview(pullUpdate, reboot, showError) {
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
  const update = document.getElementById("gitPreviewUpdate");
  const message = document.getElementById("gitPreviewMessage");
  const detail = document.getElementById("gitPreviewDetail");
  const progress = document.getElementById("gitPreviewProgress");
  let busy = false;
  update.hidden = true;
  cancel.disabled = false;
  cancel.textContent = getUIText("cancel", "Cancel");
  cancel.onclick = () => dialog.close();
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  pull.hidden = false;
  pull.textContent = getUIText("tools_pull_action", "Get");
  pull.onclick = () => run("git_pull");
  dialog.showModal();
  list.parentElement.scrollTop = 0;
  load();

  async function run(action) {
    if (busy || pull.disabled) return;
    busy = true;
    const pulling = action === "git_pull";
    const labels = getActionLabel(action);
    cancel.disabled = pull.disabled = true;
    more.hidden = detail.hidden = true;
    update.hidden = progress.hidden = false;
    update.classList.remove("is-error");
    const report = (snapshot = {}) => {
      const percent = Number(snapshot.progress);
      const measured = percent > 0 && percent < 100;
      const phase = pulling && snapshot.step_current ? getUIText("tools_pull_applying", "Applying update…") : labels.running;
      message.textContent = measured ? phase + " " + Math.round(percent) + "%" : phase;
      progress.classList.toggle("is-indeterminate", !measured);
      progress.firstElementChild.style.width = measured ? percent + "%" : "";
    };
    report();
    try {
      const updated = pulling ? await pullUpdate(report) : await reboot(report);
      if (pulling && updated) {
        message.textContent = labels.done;
        detail.textContent = getUIText("confirm_reboot", "Reboot now?");
        detail.hidden = false;
        cancel.textContent = getUIText("tools_preview_later", "Later");
        pull.textContent = getUIText("reboot", "Reboot");
        pull.onclick = () => run("reboot");
        pull.disabled = false;
      } else {
        message.textContent = pulling ? getUIText("tools_update_current", "Up to date") : labels.done;
        cancel.textContent = getUIText("tools_preview_close", "Close");
        pull.hidden = true;
      }
    } catch (error) {
      update.classList.add("is-error");
      message.textContent = labels.failed;
      detail.textContent = error.message || String(error);
      detail.hidden = false;
      cancel.textContent = getUIText("tools_preview_close", "Close");
      pull.textContent = pulling ? getUIText("tools_preview_retry", "Retry") : getUIText("reboot", "Reboot");
      pull.disabled = false;
      showError(action, error);
    } finally {
      progress.hidden = true;
      busy = false;
      cancel.disabled = false;
      cancel.focus({ preventScroll: true });
    }
  }
}

export async function openGitHistory({ commits, current_commit: current }, status, branch) {
  const selection = openAppDialog({
    mode: "choice",
    title: getUIText("tools_git_log", "Change log"),
    message: getUIText("git_log_checkout_prompt", "Select commit to checkout"),
    cancelLabel: getUIText("cancel", "Cancel"),
    choices: commits.map(({ hash, message }) => {
      const isCurrent = Boolean(current && hash.startsWith(current));
      const badge = isCurrent ? '<span class="app-branch-picker__badge">' + escapeHtml(getUIText("branch_current", "Current")) + '</span>' : "";
      return {
        value: hash,
        current: isCurrent,
        className: "git-history__choice",
        labelHtml: '<span class="git-history__entry"><span class="git-history__hash">' + escapeHtml(hash) +
          '</span><span class="git-history__subject">' + escapeHtml(message) + '</span></span>' + badge,
      };
    }),
  });
  if (typeof LANG === "undefined" || LANG !== "ko") return selection;

  // Keep translation controls separate from the buttons that select a revision.
  const labels = document.querySelectorAll("#appDialogChoices .git-history__subject");
  if (labels.length !== commits.length) return selection;
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "git-history__toggle";
  toggle.hidden = true;
  document.getElementById("appDialogTitle").after(toggle);
  const translations = new Map();
  let original = false;
  function render() {
    for (const [index, title] of translations) {
      labels[index].textContent = original ? commits[index].message : title;
    }
    toggle.textContent = original ? getUIText("tools_preview_korean", "View Korean translation")
      : getUIText("tools_preview_original", "Auto-translated · View original");
    toggle.hidden = false;
  }
  toggle.onclick = () => { original = !original; render(); };
  const active = () => toggle.isConnected && labels[0]?.isConnected && LANG === "ko";
  void Promise.resolve(status).then(info => {
    if (!active()) return;
    return translateHistory(commits, { branch: info?.branch || branch, behind: info?.behind }, active, (index, _field, title) => {
      translations.set(index, title);
      render();
    });
  });
  try {
    return await selection;
  } finally {
    toggle.remove();
  }
}
