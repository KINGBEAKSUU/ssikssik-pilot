"use strict";
const EN = {
  title: "Driving models", external: "External model", internal: "Internal model",
  internal_next: "Internal model after restart",
  internal_help: "Used without an external GPU or when it disconnects. Park, turn ignition off and reboot comma to apply. Cheddar, Scarab and K-model Nav compile on first use. External Jetson/eGPU selection is independent.",
  internal_saved: "Saved. Park, turn ignition off and reboot comma to apply the internal model.",
  failed: "Selected internal model failed to start. Using CD210.",
  help: "One choice for eGPU and Jetson. Choosing saves the next-boot selection. Reboot comma and Jetson while parked with ignition off and internet available. First use downloads files; Jetson also prepares its engine.",
  change: "Change model", close: "Close", pending_apply: "Apply after restart",
  current: "This boot", next: "Next boot", saved: "Saved. Reboot comma and Jetson to apply.",
  host_running: "Jetlink host running", app_pick: "Sent to Jetlink host",
  noo: "NOO supported", no_noo: "NOO not supported", shared: "N16 Nav, K-model Nav and Springbock NOO v8 support navigation inputs. The v8 model requires Jetson. An eGPU uses standard Springbock.",
  px_changes: "Training changes",
  px_summary: "The rebuilt training data includes manual driving and driver takeovers and excludes assisted driving. Steering and speed predictions may change. The model reads forward and side camera features together. Parallax steering can use highway lane centering assistance.",
  px_watch: "Watch for · The model may drift on highways and does not reliably stop for pedestrians.",
  v8_warning: "⚠ Caution", v8_confirm: "Experimental Jetson model. Steering and acceleration may change. Road performance is unverified. Select only while parked.",
  orin_label: "Jetson Orin USB · reconnect after parking", orin_default: "Existing connection",
  orin_trial: "trial", orin_pending: "waiting for reconnect",
};
const ORIN_CHOICES = [
  ["default", null],
  ["n16", "N16 Nav", "01effc679eb46d6036ce0302673a87fe2dcfcc95a679daeeb929679e53c3647a"],
  ["n16-kr-v8", "N16 KR v8", "82c9330e32bee3909aff9bd34461c51c2b2b4f5434ec06721b2b3b6332a4392e"],
];
const CINQUE_V2 = "09d080f36965bb2a0790500452bd328aa03c484d0222aa79d1ad9f021a522aec";
const V8_ID = "springbock-noo-v8";
function t(key) { return typeof getUIText === "function" ? getUIText(`model_library_${key}`, EN[key]) : EN[key]; }
function text(tag, value) { const e = document.createElement(tag); e.textContent = value; return e; }
export function hostModelName(library, host) {
  const sha = String(host?.sha256 || "").toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(sha)) return "";
  return ORIN_CHOICES.find(([, , hash]) => hash === sha)?.[1]
    || library?.models?.find(model => model.jetson_sha256 === sha)?.name
    || (sha === CINQUE_V2 ? "Cinque v2" : sha.slice(0, 12));
}
function hostModel(library, host) {
  const name = hostModelName(library, host);
  if (!name) return "";
  const sha = host.sha256.toLowerCase();
  const known = library?.models?.find(model => model.jetson_sha256 === sha);
  const noo = ORIN_CHOICES.some(([, , hash]) => hash === sha) || known?.noo;
  return noo || known ? `${name} · ${t(noo ? "noo" : "no_noo")}` : name;
}
function internalInfo(library) {
  const selection = library.internal_selection;
  if (selection?.models?.length) {
    const models = selection.models;
    const effectiveId = selection.effective;
    const selectedId = selection.selected;
    const current = models.find(m => m.id === effectiveId)?.name || library.internal || effectiveId || "CD210";
    const next = models.find(m => m.id === selectedId)?.name || selectedId || current;
    return {
      models,
      effectiveId,
      selectedId,
      current,
      next,
      rebootRequired: Boolean(selection.reboot_required ?? (selectedId !== effectiveId)),
      failed: Boolean(library.internal_failed || selection.failed),
    };
  }
  if (library.internal_models) {
    const models = Object.entries(library.internal_models).map(([id, name]) => ({ id, name }));
    const effectiveId = library.internal_effective;
    const selectedId = library.internal_selected;
    const current = library.internal || library.internal_models[effectiveId] || "CD210";
    const next = library.internal_models[selectedId] || current;
    return {
      models,
      effectiveId,
      selectedId,
      current,
      next,
      rebootRequired: Boolean(selectedId && effectiveId && selectedId !== effectiveId) || next !== current,
      failed: Boolean(library.internal_failed),
    };
  }
  return null;
}
async function action(kind, model, host = null) {
  try {
    const response = await postJson("/api/egpu/model/library", { action: kind, model });
    renderLibrary(response.library, true, host);
    if ((kind === "select" || kind === "select_internal" || kind === "orin") && typeof showAppToast === "function") {
      showAppToast(t(kind === "select_internal" ? "internal_saved" : "saved"));
    }
    globalThis.CarrotEgpuModel?.refresh();
    return true;
  } catch (error) {
    if (typeof showAppToast === "function") showAppToast(error?.message || String(error), { tone: "error" });
    return false;
  }
}
export function renderLibrary(library, force = false, host = null) {
  if (!library?.models) return;
  const root = document.getElementById("externalModelLibrary");
  if (!root) return;
  root.hidden = false;
  const dialog = document.getElementById("modelLibraryDialog");
  const editor = document.getElementById("modelLibraryEditor");
  // Keep the submitted choice stable until its response arrives.
  if (!force && (editor.dataset.saving || editor.querySelector("select")?.disabled)) return;
  const effective = library.models.find(m => m.id === library.effective);
  const selected = library.models.find(m => m.id === library.selected);
  const effectiveName = effective?.name || library.effective_name || library.effective;
  if (!root.querySelector("button")) {
    const summary = text("div", "");
    summary.className = "model-library__summary";
    summary.append(text("strong", ""), text("p", ""));
    const button = text("button", "");
    button.id = "btnChangeModel";
    button.type = "button";
    button.className = "btn";
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", "modelLibraryDialog");
    button.addEventListener("click", () => dialog.showModal());
    root.append(summary, button);
    document.getElementById("btnCloseModelLibrary").addEventListener("click", () => dialog.close());
  }
  root.querySelector("strong").textContent = (library.selected === V8_ID ? t("v8_warning") + " · " : "") + (selected?.name || library.selected);
  const card = document.getElementById("egpuModelCard");
  const internal = internalInfo(library);
  const runningHost = host?.state === "ready" && host.severity !== "error" ? hostModel(library, host) : "";
  const hostText = runningHost ? `${t("host_running")}: ${runningHost}` : "";
  const state = card && !card.hidden ? document.getElementById("egpuModelState").textContent : "";
  const amount = card && !card.hidden ? document.getElementById("egpuModelAmount").textContent : "";
  const localName = internal ? internal.current : (library.internal || "CD210");
  const localText = `${t("internal")}: ${localName}${internal && internal.next !== internal.current ? ` → ${internal.next}` : ""}`;
  const externalPending = library.selected !== library.effective;
  root.querySelector("p").textContent = [
    internal || !state ? localText : "",
    internal?.failed ? t("failed") : "",
    externalPending ? `${t("pending_apply")} · ${t("current")} ${effectiveName}` : "",
    state,
    amount,
    hostText,
  ].filter(Boolean).join(" · ");
  root.dataset.state = card?.dataset.state || "";
  root.querySelector("button").textContent = t("change");
  document.getElementById("modelLibraryTitle").textContent = t("title");
  document.getElementById("btnCloseModelLibrary").textContent = t("close");
  const signature = JSON.stringify([
    library.models, library.selected, library.effective,
    library.effective_name, library.effective_noo, library.reboot_required,
    internal, library.internal_noo, library.orin_model, host?.sha256, host?.state, host?.severity, t("title"),
  ]);
  if (!force && editor.dataset.signature === signature) return;
  editor.dataset.signature = signature;
  editor.replaceChildren(text("strong", t("external")), text("p", t("help")));
  editor.append(text("p", `${t("current")} ${effectiveName} · ${t((effective?.noo ?? library.effective_noo) ? "noo" : "no_noo")}`));
  const label = text("label", t("next"));
  const select = document.createElement("select");
  select.setAttribute("aria-label", t("next"));
  for (const model of library.models) {
    const option = text("option", `${model.id === V8_ID ? t("v8_warning") + " · " : ""}${model.name} · ${t(model.noo ? "noo" : "no_noo")}`);
    option.value = model.id;
    select.append(option);
  }
  select.value = library.selected;
  label.append(select);
  const controls = [select];
  function save(control, kind) {
    control.addEventListener("change", async () => {
      if (kind === "select" && control.value === V8_ID && library.selected !== V8_ID &&
          !window.confirm(t("v8_warning") + "\n\n" + t("v8_confirm"))) {
        control.value = library.selected;
        return;
      }
      editor.dataset.saving = "1";
      for (const item of controls) item.disabled = true;
      try {
        if (!await action(kind, control.value, host)) renderLibrary(library, true, host);
      } finally {
        delete editor.dataset.saving;
        for (const item of controls) item.disabled = false;
      }
    });
  }
  save(select, "select");
  editor.append(label);
  const orinChoice = ORIN_CHOICES.find(([id]) => id === library.orin_model);
  if (orinChoice) {
    const orinLabel = text("label", t("orin_label"));
    const orin = document.createElement("select");
    orin.setAttribute("aria-label", t("orin_label"));
    for (const [id, name] of ORIN_CHOICES) {
      const option = text("option", id === "default" ? t("orin_default") : id === "n16-kr-v8" ? `${name} (${t("orin_trial")})` : name);
      option.value = id;
      orin.append(option);
    }
    orin.value = orinChoice[0];
    controls.push(orin);
    save(orin, "orin");
    orinLabel.append(orin);
    editor.append(orinLabel);
    const [, name, sha] = orinChoice;
    if (sha) {
      const connected = host?.state === "ready" && host.severity !== "error" && String(host.sha256 || "").toLowerCase() === sha;
      const pending = connected ? "" : ` · ${t("orin_pending")}`;
      editor.append(text("p", `${t("app_pick")}: ${name}${pending}`));
    }
  }
  if (hostText) editor.append(text("p", hostText));
  editor.append(text("p", t("shared")));
  if ([library.selected, library.effective].some(id => id === V8_ID || id === "springbock")) {
    const card = document.createElement("details");
    card.append(text("summary", "Jetson Parallax V4.2.10 · ae7f31d9e949 · " + t("px_changes")),
      text("p", t("px_summary")));
    editor.append(card, text("p", t("px_watch")));
  }
  if (library.selected === V8_ID || library.effective === V8_ID) {
    const warning = text("p", t("v8_warning") + " · " + t("v8_confirm"));
    warning.setAttribute("role", "note");
    editor.append(warning);
  }
  if (externalPending) editor.append(text("p", t("saved")));
  if (!internal) return;
  const internalLabel = text("label", t("internal_next"));
  const choice = document.createElement("select");
  choice.setAttribute("aria-label", t("internal_next"));
  for (const model of internal.models) {
    const option = text("option", library.internal_noo?.includes(model.id) ? `${model.name} · ${t("noo")}` : model.name);
    option.value = model.id;
    choice.append(option);
  }
  choice.value = internal.selectedId;
  controls.push(choice);
  save(choice, "select_internal");
  internalLabel.append(choice);
  editor.append(internalLabel, text("p", `${t("current")} ${internal.current} · ${t("internal_help")}`));
  if (internal.failed) editor.append(text("p", t("failed")));
  else if (internal.rebootRequired) {
    editor.append(text("p", `${t("pending_apply")} · ${t("internal")}: ${internal.current} → ${internal.next}`));
    editor.append(text("p", t("internal_saved")));
  }
}
