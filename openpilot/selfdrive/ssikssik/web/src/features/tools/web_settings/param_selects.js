"use strict";

const COMPONENT_NAME = "param-selects";
const PARAM_SOURCE = "web_ui";

function normalizedFields(item) {
  const fields = Array.isArray(item?.fields) ? item.fields : [];
  return fields.filter((field) => (
    typeof field?.id === "string"
    && field.id
    && typeof field?.paramName === "string"
    && field.paramName
    && typeof field?.titleKey === "string"
    && field.titleKey
    && (field.control === "toggle" || (
      Array.isArray(field.options)
      && field.options.length > 0
      && field.options.every((option) => (
        typeof option?.value === "string"
        && typeof option?.labelKey === "string"
        && option.labelKey
      ))
    ))
  ));
}

function text(key) {
  return getUIText(key) || String(key || "");
}

function renderField(field) {
  const title = text(field.titleKey);
  const desc = field.descKey ? text(field.descKey) : "";
  const toggle = field.control === "toggle";
  const attrs = `data-param-name="${escapeHtml(field.paramName)}" aria-label="${escapeHtml(title)}" disabled`;
  const control = toggle ? `
    <span class="c-switch c-switch--sm">
      <input class="c-switch__input" type="checkbox" ${attrs} />
      <span class="c-switch__track" aria-hidden="true"></span>
    </span>` : `
    <select class="web-settings-select" ${attrs}>
      <option value="" hidden>—</option>
      ${field.options.map((option) => `
        <option value="${escapeHtml(option.value)}">${escapeHtml(text(option.labelKey))}</option>
      `).join("")}
    </select>`;
  return `
    <label class="web-settings-row web-settings-row--${toggle ? "toggle" : "select"}" data-web-param-setting="${escapeHtml(field.id)}">
      <span class="web-settings-row__copy">
        <span class="web-settings-row__title-line">
          <span class="web-settings-row__title">${escapeHtml(title)}</span>
        </span>
        ${desc ? `<span class="web-settings-row__desc">${escapeHtml(desc)}</span>` : ""}
      </span>
      ${control}
    </label>`;
}

function showError(error) {
  if (typeof showAppToast !== "function") return;
  showAppToast(error?.message || String(error), { tone: "error" });
}

async function readParamValues(names) {
  if (typeof globalThis.bulkGet !== "function") {
    throw new Error(text("web_navi_map_settings_unavailable"));
  }
  return globalThis.bulkGet(names);
}

async function writeParamValue(name, value) {
  if (typeof globalThis.setParam !== "function") {
    throw new Error(text("web_navi_map_settings_unavailable"));
  }
  return globalThis.setParam(name, value, { source: PARAM_SOURCE });
}

globalThis.WebSettingsComponents.register(COMPONENT_NAME, {
  isVisible(item) {
    return normalizedFields(item).length > 0;
  },
  render(item) {
    const fields = normalizedFields(item);
    return `
      <div class="web-settings-list" data-web-param-selects="${escapeHtml(item?.id || "")}">
        ${fields.map(renderField).join("")}
      </div>`;
  },
  async bind(root = document) {
    const containers = [...root.querySelectorAll("[data-web-param-selects]")];
    for (const container of containers) {
      if (container.dataset.bound === "1") continue;
      container.dataset.bound = "1";
      const controls = [...container.querySelectorAll("[data-param-name]")];
      const names = [...new Set(controls.map((control) => control.dataset.paramName))];
      let values;
      try {
        values = await readParamValues(names);
      } catch (error) {
        showError(error);
        continue;
      }

      for (const control of controls) {
        const name = control.dataset.paramName;
        const toggle = control.type === "checkbox";
        const current = String(values?.[name] ?? "");
        if (toggle) {
          if (current !== "0" && current !== "1") continue;
          control.checked = current === "1";
        } else {
          control.value = [...control.options].some((option) => option.value === current) ? current : "";
        }
        let committed = toggle ? control.checked : control.value;
        control.disabled = false;
        control.addEventListener("change", async () => {
          const next = toggle ? control.checked : control.value;
          control.disabled = true;
          try {
            await writeParamValue(name, toggle ? Number(next) : next);
            committed = next;
          } catch (error) {
            if (toggle) control.checked = committed;
            else control.value = committed;
            showError(error);
          } finally {
            control.disabled = false;
          }
        });
      }
    }
  },
});

export { COMPONENT_NAME, normalizedFields };
