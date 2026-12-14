const endpoint = "/api/jetlink/wifi";
const label = key => getUIText("jetlink_wifi_" + key);

export function wifiActions(view) {
  if (!view.editable || !view.enabled) return [];
  if (view.trusted) return view.state === "different" ? ["stop"] : ["sync", "stop"];
  if (view.state === "off") return ["find"];
  if (view.state === "confirm" && view.peer) return ["trust", "stop"];
  return ["find", "stop"];
}

// Both entry points share the same controls. Poll only while a panel is visible.
if (globalThis.customElements) {
  customElements.define("jetlink-wifi", class extends HTMLElement {
    connectedCallback() {
      this.observer = new IntersectionObserver(([entry]) => {
        this.visible = entry.isIntersecting;
        if (this.visible) this.refresh();
        else clearTimeout(this.timer);
      });
      this.observer.observe(this);
    }

    disconnectedCallback() {
      this.visible = false;
      this.observer.disconnect();
      clearTimeout(this.timer);
    }

    async refresh(action = null, peer = null) {
      if (!this.isConnected || !this.visible || this.saving || (!action && this.polling)) return;
      // A click takes precedence over an in-flight status poll.
      const request = this.latest = Symbol();
      this.saving = !!action;
      this.polling = !action;
      clearTimeout(this.timer);
      if (action) this.querySelectorAll("button").forEach(b => { b.disabled = true; });
      try {
        const view = action ? await postJson(endpoint, { action, peer }) : await getJson(endpoint);
        if (this.isConnected && request === this.latest) this.render(view, !!action);
      } catch (error) {
        if (this.isConnected && request === this.latest) {
          this.render({ state: "unavailable" }, true);
          if (action) showAppToast(label(error.status === 409 ? "changed" : "unavailable"), { tone: "error" });
        }
      } finally {
        if (request === this.latest) {
          this.saving = this.polling = false;
          if (this.isConnected && this.visible) this.timer = setTimeout(() => this.refresh(), 2500);
        }
      }
    }

    render(view, force) {
      const title = label("title");
      const signature = JSON.stringify([view, title]);
      if (!force && signature === this.signature) return;
      this.signature = signature;
      const state = view.enabled === false ? "usb" : view.state;
      const heading = document.createElement("strong");
      heading.textContent = title;
      const status = document.createElement("span");
      status.setAttribute("role", "status");
      status.textContent = label(state);
      heading.append(status);
      this.replaceChildren(heading);
      this.dataset.state = state;
      const detail = message => {
        const p = document.createElement("p");
        p.textContent = message;
        this.append(p);
      };
      if (view.enabled && !view.editable) detail(label("park"));
      if (view.enabled && view.peer) detail(label("id") + " · " + view.peer.slice(0, 12));
      const actions = wifiActions(view);
      if (!actions.length) return;
      if (view.trusted) detail(label("keep"));
      else if (state === "confirm" || state === "off") detail(label("consent"));
      const row = document.createElement("div");
      for (const action of actions) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.action = action;
        button.textContent = label(action === "stop" && !view.trusted ? "cancel" :
          action === "find" && state !== "off" ? "retry" : action);
        button.onclick = () => this.refresh(action, view.peer);
        row.append(button);
      }
      this.append(row);
    }
  });
}
