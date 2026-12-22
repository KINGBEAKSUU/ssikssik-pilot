"""Read-only turn guidance over the C4 camera viewport."""
import itertools
import math
import time

import pyray as rl

from openpilot.selfdrive.ui.b1_badge import current_status as b1_status
from openpilot.selfdrive.ui.mici.onroad.blind_spot_indicators import COMPACT_WIDTH, SIDE_MARGIN
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets.label import gui_label

KIND_LABELS = {
  "turn": tr_noop("Turn"), "fork": tr_noop("Fork"), "merge": tr_noop("Merge"),
  "off ramp": tr_noop("Exit ramp"), "on ramp": tr_noop("Entry ramp"), "arrive": tr_noop("Destination"),
  "roundabout": tr_noop("Roundabout"), "rotary": tr_noop("Roundabout"), "notification": tr_noop("Notice"),
  "continue": tr_noop("Continue straight"),
}
ACCENT = rl.Color(155, 230, 185, 255)
PANEL_BACKGROUND = rl.Color(7, 13, 18, 205)
INSTRUCTION_ROUNDNESS = 0.40  # 18.4 px radius inside the 24.5 px C4 screen corners.


def current_instruction(sm, started_frame, now):
  name = "navInstructionCarrot"
  if not (sm.valid[name] and sm.alive[name] and sm.recv_frame[name] > 0 and sm.recv_frame[name] >= started_frame
          and 0 <= now - sm.logMonoTime[name] * 1e-9 < 2):
    return None
  inst = sm[name]
  if (inst.maneuverType in ("", "invalid") or not math.isfinite(inst.maneuverDistance) or inst.maneuverDistance < 0):
    return None
  return inst


def distance_text(meters: float, metric: bool) -> str:
  if metric:
    return f"{round(meters / 10) * 10} m" if meters < 1000 else f"{meters / 1000:.1f} km"
  return f"{round(meters / 0.3048 / 50) * 50} ft" if meters < 300 else f"{meters / 1609.344:.1f} mi"


def _fit_size(font, text, width, maximum):
  return min(maximum, int(maximum * width / max(1, measure_text_cached(font, text, maximum).x)))


def _instruction_labels(x, y, font, distance, caption):
  # Keep the digits large and scale both parts together on longer distances.
  number, unit = distance.split()
  # Inset both lines 14 px and reserve the first 44 px for the arrow.
  inset, arrow_width = 14, 44
  caption_width = 224 - 2 * inset
  width, gap = caption_width - arrow_width, 6
  left = x + inset + arrow_width
  digits, units = 54, 36
  total = measure_text_cached(font, number, digits).x + measure_text_cached(font, unit, units).x
  scale = min(1., (width - gap) / max(1, total))
  digits, units = max(1, int(digits * scale)), max(1, int(units * scale))
  offset = measure_text_cached(font, number, digits).x + gap
  # Wanted Sans digits and units share a baseline 0.34 em below the line centre.
  baseline = (digits - units) * 0.34
  caption_size = max(17, _fit_size(font, caption, caption_width, 28))
  return (
    (rl.Rectangle(left, y, offset, 58), number, digits, rl.WHITE),
    (rl.Rectangle(left + offset, y + baseline, width - offset, 58), unit, units, rl.WHITE),
    (rl.Rectangle(x + inset, y + 54, caption_width, 32), caption, caption_size, ACCENT),
  )


def _draw_arrow(x, y, kind, modifier):
  # Keep the round joins inside the top row. An unsided fork must not imply a turn.
  if kind in ("roundabout", "rotary", "arrive", "notification"):
    symbol = {"roundabout": "O", "rotary": "O", "arrive": "END", "notification": "i"}[kind]
    size = _fit_size(gui_app.font(FontWeight.SEMI_BOLD), symbol, 44, 48)
    gui_label(rl.Rectangle(x - 22, y - 24, 44, 48), symbol, size, ACCENT, FontWeight.SEMI_BOLD, alignment=TextAlignment.CENTER)
    return
  if modifier == "uturn":
    shape = [(9, 14), (9, -6), (5, -11), (-5, -11), (-9, -6), (-9, 6), (-14, 0), (-9, 6), (-4, 0)]
  elif modifier.endswith(("left", "right")):
    side = -1 if modifier.endswith("left") else 1
    shape = [(-9*side, 14), (-9*side, -4), (-2*side, -9), (9*side, -9), (3*side, -15), (9*side, -9), (3*side, -3)]
  elif modifier == "straight":
    shape = [(0, 14), (0, -12), (-6, -5), (0, -12), (6, -5)]
  elif kind == "fork":
    shape = [(0, 14), (0, 1), (-11, -11), (0, 1), (11, -11)]
  else:
    return
  points = [rl.Vector2(x + px * 1.2, y + py * 1.2) for px, py in shape]
  for a, b in itertools.pairwise(points):
    rl.draw_line_ex(a, b, 6.5, ACCENT)
  for point in points:
    rl.draw_circle_v(point, 3.25, ACCENT)


def lane_position_text(sm, started_frame, now):
  unknown = tr("Lane unknown")
  for name in ("carState", "modelV2"):
    if not (sm.valid[name] and sm.alive[name] and sm.recv_frame[name] > 0 and sm.recv_frame[name] >= started_frame
            and 0 <= now - sm.logMonoTime[name] * 1e-9 < 0.5):
      return unknown
  if not sm["carState"].canValid:
    return unknown
  pos = sm["modelV2"].meta.lanePosition
  lane, count = pos.currentLane, pos.laneCount
  if not 1 <= lane < 15 or (count and not lane <= count < 15):
    return unknown
  if pos.sensorEstimate:
    # The same minimum confidence and lane count as the highway fallback.
    if not 65 <= pos.confidencePercent <= 100 or count < 2:
      return unknown
    return tr("Est. lane {lane} / {total}").format(lane=lane, total=count)
  # Camera and map may agree on the current lane but disagree on the total.
  return tr("Lane {lane} / {total}").format(lane=lane, total=count or "?")


def _obd_side_visible(sm, now_ns: int) -> bool:
  from openpilot.selfdrive.ui.mici.onroad.hud_renderer import obd_side_rows
  obd = sm["obdData"]
  ev = obd.profile == "ev" and sm.alive["obdData"]
  return bool(obd_side_rows(
    obd.tires, obd.tiresMonoTime, now_ns,
    obd.battTempMax if ev else math.nan,
    obd.packVoltage if ev else math.nan,
    obd.packPower if ev else math.nan,
    obd.availDischargePower if ev else math.nan,
    obd.availChargePower if ev else math.nan,
  ))


def draw_navigation(rect, ui):
  now = time.monotonic()
  inst = current_instruction(ui.sm, ui.started_frame, now)
  debug = ui.show_lane_position
  if inst is None and not debug:
    return
  lowered = b1_status()
  y = rect.y + (84 if lowered else 4)
  if lowered and not debug and ui.sm["carState"].rightBlindspot:
    return
  # The lane row ends above the three corner badges. Toggling it must not move the panel.
  if lowered:
    # Below B1, reserve the compact blind-spot warning area with or without the lane row.
    right_margin = SIDE_MARGIN + COMPACT_WIDTH + 4
  elif ui.obd_ble_dongle and _obd_side_visible(ui.sm, time.monotonic_ns()):
    right_margin = 92
  else:
    right_margin = 4
  x = rect.x + rect.width - 224 - right_margin
  if inst is not None:
    _draw_instruction(x, y, inst, ui.is_metric)
    y += 96
  if debug:
    bounds = rl.Rectangle(x, y, 224, 34)
    rl.draw_rectangle_rounded(bounds, 0.35, 8, PANEL_BACKGROUND)
    gui_label(bounds, lane_position_text(ui.sm, ui.started_frame, now), 22, rl.WHITE,
              FontWeight.SEMI_BOLD, alignment=TextAlignment.CENTER)


def _draw_instruction(x, y, inst, metric):
  kind, modifier = inst.maneuverType, inst.maneuverModifier
  label = inst.maneuverPrimaryText or inst.maneuverSecondaryText
  if not label:
    label = tr("U-turn") if modifier == "uturn" else tr(KIND_LABELS.get(kind, "Turn"))
  rl.draw_rectangle_rounded(rl.Rectangle(x, y, 224, 92), INSTRUCTION_ROUNDNESS, 8, PANEL_BACKGROUND)
  _draw_arrow(x + 32, y + 30, kind, modifier)
  distance = distance_text(inst.maneuverDistance, metric)
  font = gui_app.font(FontWeight.SEMI_BOLD)
  for bounds, value, size, color in _instruction_labels(x, y, font, distance, label):
    gui_label(bounds, value, size, color, FontWeight.SEMI_BOLD)
