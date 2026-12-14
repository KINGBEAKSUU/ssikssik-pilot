"""Wayon/sunnypilot BSM presentation with current-session input validation.

Adapted from sunnypilot, Copyright (c) 2021-, Haibin Wen,
sunnypilot, and a number of other contributors.
See docs/third_party/sunnypilot-bsm-license.md for the upstream license.
"""
import pyray as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app

SIDE_MARGIN = 20
COMPACT_WIDTH = 80
COMPACT_TOP = 142


class BlindSpotIndicators:
  def __init__(self):
    self._left = gui_app.texture('icons_mici/onroad/blind_spot_left.png', 108, 128)
    self._right = gui_app.texture('icons_mici/onroad/blind_spot_left.png', 108, 128, flip_x=True)
    self._right_compact = gui_app.texture('icons_mici/onroad/blind_spot_left.png', COMPACT_WIDTH, 90, flip_x=True)
    self._left_alpha = FirstOrderFilter(0, 0.15, 1 / gui_app.target_fps)
    self._right_alpha = FirstOrderFilter(0, 0.15, 1 / gui_app.target_fps)
    self.reset()

  def reset(self):
    self._left_alpha.x = self._right_alpha.x = 0
    self._started_frame = ui_state.started_frame

  def update(self):
    if self._started_frame != ui_state.started_frame:
      self.reset()
    sm = ui_state.sm
    if not (ui_state.started and sm.valid['carState'] and sm.alive['carState'] and
            sm.recv_frame['carState'] > 0 and sm.recv_frame['carState'] >= ui_state.started_frame):
      self.reset()
      return
    self._left_alpha.update(float(sm['carState'].leftBlindspot))
    self._right_alpha.update(float(sm['carState'].rightBlindspot))

  @property
  def left_visible(self) -> bool:
    return self._left_alpha.x > 0.01

  @property
  def right_opacity(self) -> float:
    return self._right_alpha.x if self._right_alpha.x > 0.01 else 0.

  @property
  def detected(self) -> bool:
    return self.left_visible or self.right_opacity > 0.

  def render(self, rect: rl.Rectangle, *, compact_right: bool = False):
    # Keep the same layout through the entire fade, including after the detection clears.
    right = self._right_compact if compact_right else self._right
    for texture, alpha, x, y in ((self._left, self._left_alpha.x, rect.x + SIDE_MARGIN, 100),
                                 (right, self.right_opacity, rect.x + rect.width - SIDE_MARGIN - right.width, COMPACT_TOP if compact_right else 100)):
      if alpha > 0.01:
        rl.draw_texture_ex(texture, rl.Vector2(int(x), int(rect.y + y)), 0., 1., rl.Color(255, 255, 255, int(255 * alpha)))
