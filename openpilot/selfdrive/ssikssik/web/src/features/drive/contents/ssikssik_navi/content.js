const contentSingletons = new WeakMap();

function resolveContentContext(context = {}) {
  const target = context.target || globalThis;
  const documentRoot = context.document || target.document;
  const compatibilityRoot = context.compatibilityRoot || documentRoot?.getElementById("carrotNaviPane") || null;
  const workspaceRoot = context.workspaceRoot || documentRoot?.getElementById("ssikssikDriveWorkspace") || null;
  const workspace = context.workspace
    || target.DriveWorkspace?.get?.(workspaceRoot)
    || null;
  const runtime = context.runtime || target.DriveSsikssikNaviFacade?.content || null;
  const driveContentApi = context.driveContentApi || target.DriveContent;
  return {
    target,
    documentRoot,
    compatibilityRoot,
    workspace,
    slot: context.slot || null,
    runtime,
    driveContentApi,
    manageWorkspaceRegistration: context.manageWorkspaceRegistration === true,
  };
}

export function createSsikssikNaviContent(context = {}) {
  const resolved = resolveContentContext(context);
  const {
    compatibilityRoot,
    workspace,
    slot,
    runtime,
    driveContentApi,
    manageWorkspaceRegistration,
  } = resolved;
  if (!compatibilityRoot || !driveContentApi?.create || !runtime?.activate) return null;

  let content;
  let currentHost = null;
  content = driveContentApi.create("carrot-navi", {
    mount(nextRoot) {
      if (!nextRoot || typeof nextRoot.appendChild !== "function") {
        throw new TypeError("ssikssik Navi content mount requires a slot host");
      }
      currentHost = nextRoot;
      if (nextRoot !== compatibilityRoot && compatibilityRoot.parentNode !== nextRoot) {
        nextRoot.appendChild(compatibilityRoot);
      }
    },
    activate(activateContext = {}) {
      return runtime.activate(activateContext);
    },
    deactivate(options = {}) {
      return runtime.deactivate(options);
    },
    resize(rect) {
      return runtime.resize(rect);
    },
    status() {
      return {
        ...(runtime.status?.() || {}),
        contentHostId: String(currentHost?.id || ""),
      };
    },
    destroy() {
      if (manageWorkspaceRegistration) workspace?.unregisterContent?.(slot, content);
      runtime.deactivate({ keepWarm: false, reason: "content destroyed" });
      currentHost = null;
      if (contentSingletons.get(resolved.target) === content) contentSingletons.delete(resolved.target);
    },
  });
  return content;
}

export function getSsikssikNaviContent(context = {}) {
  const target = context.target || globalThis;
  const existing = contentSingletons.get(target);
  if (existing) return existing;
  const content = createSsikssikNaviContent(context);
  if (content) contentSingletons.set(target, content);
  return content;
}

export function registerSsikssikNaviContent(content, context = {}) {
  if (!content) return false;
  const { workspace, slot } = resolveContentContext(context);
  if (!workspace || !slot) return false;
  return workspace.registerContent(slot, content);
}

export function installSsikssikNaviContentGlobal(target = globalThis, content = null) {
  target.DriveContentSsikssikNavi = content;
  return content;
}

export function finalizeSsikssikNaviCompatibilityContent(target = globalThis, context = {}) {
  const documentRoot = context.document || target.document;
  const workspaceRoot = context.workspaceRoot || documentRoot?.getElementById("ssikssikDriveWorkspace") || null;
  const workspaceApi = context.workspaceApi || target.DriveWorkspace;
  const workspace = context.workspace || workspaceApi?.get?.(workspaceRoot);
  const slot = context.slot || workspaceApi?.SLOT?.SECONDARY;
  const compatibilityRoot = context.compatibilityRoot || documentRoot?.getElementById("carrotNaviPane") || null;
  const content = getSsikssikNaviContent({
    ...context,
    target,
    document: documentRoot,
    compatibilityRoot,
    workspace,
    slot,
    manageWorkspaceRegistration: true,
  });
  if (!content) return installSsikssikNaviContentGlobal(target, null);
  content.mount(context.root || compatibilityRoot);
  content.activate({ reason: context.reason || "initial TMAP content" });
  if (workspace?.getContent?.(slot) !== content) workspace?.registerContent?.(slot, content);
  return installSsikssikNaviContentGlobal(target, content);
}

export function createSsikssikNaviContentFactory(defaultContext = {}) {
  return function ssikssikNaviContentFactory(context = {}) {
    return getSsikssikNaviContent({ ...defaultContext, ...context });
  };
}
