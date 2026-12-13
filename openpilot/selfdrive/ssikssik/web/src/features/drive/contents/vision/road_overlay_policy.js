import { DriveVisionHudModel } from "./hud_model.js";

export function createRoadOverlayPolicy(options = {}) {
  const hudModel = options.hudModel || DriveVisionHudModel;
  if (!hudModel?.isLaneMode || !hudModel?.isLongActive) return null;

  function resolve(overlayState, hudState) {
    // Geometry follows the actual planner result, never the requested mode
    // alone. The HUD icon separately acknowledges requested/fallback state.
    const laneModeState = hudModel.resolveLaneModeState?.(hudState);
    const laneMode = laneModeState?.pathActive ?? hudModel.isLaneMode(hudState);
    const model = overlayState?.modelV2 || null;
    const lateralPlan = overlayState?.lateralPlan || null;
    const lanePath = lateralPlan?.position;
    const hasLanePath = Array.isArray(lanePath?.x) && lanePath.x.length > 2;
    const selectedPath = {
      model,
      pathData: laneMode && hasLanePath ? lanePath : model?.position || null,
      pathSource: laneMode && hasLanePath ? "lateralPlan" : "modelV2",
      laneMode,
    };

    // Classic overlay only. The WIP-FR renderer draws its own path and lane colors.
    const isCruiseOff = !hudModel.isLongActive(overlayState);
    const colorIndex = isCruiseOff ? 1 : 12;
    const pathStyle = {
      mode: 9,
      colorIndex,
      paletteIndex: colorIndex % 10,
      emphasisStroke: colorIndex >= 10 || Boolean(hudState?.carState?.brakeLights),
      strokeColor: hudState?.carState?.brakeLights
        ? "rgba(255, 76, 76, 0.96)"
        : "rgba(255, 255, 255, 0.92)",
      isCruiseOff,
      laneMode,
    };

    return { selectedPath, pathStyle };
  }

  return Object.freeze({ resolve });
}

export const DriveVisionRoadOverlayPolicy = Object.freeze({ create: createRoadOverlayPolicy });

export function installDriveVisionRoadOverlayPolicyFacade(target = globalThis) {
  target.DriveVisionRoadOverlayPolicy = DriveVisionRoadOverlayPolicy;
  return DriveVisionRoadOverlayPolicy;
}
