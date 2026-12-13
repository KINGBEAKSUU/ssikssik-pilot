import { installSsikssikNaviOverlayPrimitivesGlobal } from "./overlay_primitives.js";
import { installSsikssikNaviOverlayGlobal } from "./overlay.js";
import { installSsikssikNaviFooterStateGlobal } from "./footer_state.js";
import { installSsikssikNaviOverlayStoreGlobal } from "./overlay_store.js";
import { installSsikssikNaviLifecycleGlobal } from "./lifecycle.js";
import { installSsikssikNaviCompositorGlobal } from "./compositor.js";
import { installSsikssikNaviMseGlobal } from "./mse.js";
import { installSsikssikNaviTransportGlobal } from "./transport.js";
import { installSsikssikNaviHealthGlobal } from "./health.js";
import { installSsikssikNaviSplitGlobal } from "./split.js";
import { installSsikssikNaviRuntimeGlobal } from "./runtime.js";
import { installSsikssikNaviFacadeGlobal } from "./facade.js";
import {
  finalizeSsikssikNaviCompatibilityContent,
  installSsikssikNaviContentGlobal,
} from "./content.js";

export function installSsikssikNaviModuleGlobals(target = globalThis) {
  installSsikssikNaviOverlayPrimitivesGlobal(target);
  installSsikssikNaviOverlayGlobal(target);
  installSsikssikNaviFooterStateGlobal(target);
  installSsikssikNaviOverlayStoreGlobal(target);
  installSsikssikNaviLifecycleGlobal(target);
  installSsikssikNaviCompositorGlobal(target);
  installSsikssikNaviMseGlobal(target);
  installSsikssikNaviTransportGlobal(target);
  installSsikssikNaviHealthGlobal(target);
  installSsikssikNaviSplitGlobal(target);
  return target;
}

export function finalizeSsikssikNaviModules(target = globalThis, options = {}) {
  installSsikssikNaviModuleGlobals(target);
  const runtime = installSsikssikNaviRuntimeGlobal(target, options.runtime || options);
  const facade = installSsikssikNaviFacadeGlobal(target, runtime);
  let content = null;
  if (facade && options.compatibilityContent !== false) {
    content = finalizeSsikssikNaviCompatibilityContent(target, {
      ...options.content,
      runtime: facade.content,
    });
  } else if (options.compatibilityContent !== false) {
    installSsikssikNaviContentGlobal(target, null);
  }
  return Object.freeze({ runtime, facade, content });
}

export * from "./overlay_primitives.js";
export * from "./overlay.js";
export * from "./footer_state.js";
export * from "./overlay_store.js";
export * from "./lifecycle.js";
export * from "./compositor.js";
export * from "./mse.js";
export * from "./transport.js";
export * from "./health.js";
export * from "./split.js";
export * from "./runtime.js";
export * from "./facade.js";
export * from "./content.js";
