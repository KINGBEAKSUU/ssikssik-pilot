import { translateHistory, translateHistoryBody } from "./git_translation.js";

export function openGitHistory({ commits, current_commit: current }, status, branch) {
  const dialog = document.getElementById("gitHistory");
  if (dialog.open) return null;
  const part = name => document.getElementById("gitHistory" + name);
  const title = part("Title"), list = part("List"), detail = part("Detail"), scroll = part("Scroll");
  const back = part("Back"), change = part("Switch"), toggle = part("Toggle");
  const meta = part("Meta"), subject = part("Subject"), body = part("Body"), note = part("Status");
  const pages = new Map();
  const info = Promise.resolve(status).then(data => ({ branch: data?.branch || branch, behind: data?.behind }));
  const active = () => dialog.open && dialog.oncancel === onCancel;
  const korean = () => active() && LANG === "ko";
  let selected = null, original = false, listTop = 0, request = 0, target = null;

  const entries = commits.map(({ hash, message }, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "git-history__choice";
    const label = document.createElement("span");
    label.className = "git-history__entry";
    const code = document.createElement("span");
    code.className = "git-history__hash";
    code.textContent = hash;
    const text = document.createElement("span");
    text.className = "git-history__subject";
    text.textContent = message;
    label.append(code, text);
    button.append(label);
    const isCurrent = !!current && hash.startsWith(current);
    if (isCurrent) {
      const badge = document.createElement("span");
      badge.className = "app-branch-picker__badge";
      badge.textContent = getUIText("branch_current", "Current");
      button.setAttribute("aria-current", "true");
      button.append(badge);
    }
    button.onclick = () => showDetail(index);
    const row = document.createElement("li");
    row.append(button);
    return { row, button, text, hash, message, isCurrent };
  });

  function render() {
    for (const entry of entries) {
      const label = (!original && entry.koTitle) || entry.message;
      if (entry.text.textContent !== label) entry.text.textContent = label;
    }
    if (selected) {
      if (subject.textContent !== selected.text.textContent) subject.textContent = selected.text.textContent;
      const content = selected.commit ? (!original && selected.koBody) || selected.commit.body || getUIText("git_history_empty") : "";
      if (body.textContent !== content) body.textContent = content;
    }
    toggle.hidden = selected ? !selected.koTitle && !selected.koBody : !entries.some(entry => entry.koTitle);
    toggle.textContent = original ? getUIText("tools_preview_korean") : getUIText("tools_preview_original");
  }

  function showList() {
    request++;
    const previous = selected;
    selected = null;
    title.textContent = getUIText("tools_git_log");
    back.textContent = getUIText("tools_preview_close");
    detail.hidden = change.hidden = true;
    list.hidden = false;
    render();
    scroll.scrollTop = listTop;
    previous?.button.focus({ preventScroll: true });
  }

  async function showDetail(index) {
    const entry = entries[index];
    const id = ++request;
    const visible = () => active() && id === request;
    selected = entry;
    listTop = scroll.scrollTop;
    list.hidden = true;
    detail.hidden = false;
    change.hidden = true;
    title.textContent = getUIText("git_history_detail");
    back.textContent = getUIText("git_history_back");
    meta.textContent = entry.hash;
    note.textContent = getUIText("loading");
    render();
    scroll.scrollTop = 0;
    back.focus({ preventScroll: true });
    if (!entry.commit) {
      try {
        const commit = await getJson("/api/tools/git_commit/" + encodeURIComponent(entry.hash));
        if (!visible()) return;
        if (commit.hash !== entry.hash || commit.subject !== entry.message) throw new Error("Commit changed");
        entry.commit = commit;
      } catch {
        if (visible()) note.textContent = getUIText("git_history_error");
        return;
      }
    }
    const commit = entry.commit;
    change.hidden = entry.isCurrent;
    meta.textContent = [entry.hash, commit.date, entry.isCurrent && getUIText("branch_current")].filter(Boolean).join(" · ");
    note.textContent = "";
    render();
    if (!korean() || !commit.body || entry.koBody) return;
    note.textContent = getUIText("git_history_translating");
    const repo = await info;
    if (!visible()) return;
    await translateHistoryBody(commit, index, repo, () => visible() && korean(), text => {
      entry.koBody = text;
      render();
    }, pages);
    if (visible()) note.textContent = "";
  }

  function onCancel(event) {
    if (!selected) return;
    event.preventDefault();
    showList();
  }

  list.replaceChildren(...entries.map(entry => entry.row));
  toggle.onclick = () => { original = !original; render(); };
  back.onclick = () => selected ? showList() : dialog.close();
  change.textContent = getUIText("git_history_switch");
  change.onclick = () => {
    if (!selected?.commit || selected.isCurrent) return;
    target = selected.hash;
    dialog.close();
  };
  dialog.oncancel = onCancel;
  showList();
  dialog.showModal();
  void info.then(repo => {
    if (!korean()) return;
    return translateHistory(commits, repo, korean, (index, field, text) => {
      entries[index].koTitle = text;
      render();
    }, pages);
  });
  return new Promise(resolve => dialog.addEventListener("close", () => resolve(target), { once: true }));
}
