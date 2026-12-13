from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import pyray as rl

from openpilot import jetlink_adapter
from openpilot.cereal import messaging
from openpilot.selfdrive.ui.mici.layouts.main import MiciMainLayout
from openpilot.selfdrive.ui.mici.onroad import hud_renderer, navigation
from openpilot.selfdrive.ui.mici.onroad.navigation import current_instruction, distance_text


@pytest.mark.parametrize("phase,state", [
  ("off", None), ("connecting", "joining"), ("preparing", "joining"), ("prepared", "ready"),
  ("waiting", "ready"), ("active", "running"), ("reconnecting", "retrying"),
  ("failed", "unavailable"), ("unavailable", "unavailable"),
])
def test_jetson_uses_one_wordmark_in_the_bottom_corner(monkeypatch, phase, state):
  monkeypatch.setattr(jetlink_adapter, "hooks", lambda: NS(status=lambda: NS(phase=phase)))
  badge = jetlink_adapter.hud_badge()
  assert badge == (("jetSON", state) if state else None)
  ui = NS(started=True, jetlink_badge=badge, usbgpu_active=False, usbgpu_recovery_badge=None,
          sm={"carState": NS(rightBlindspot=False), "carrotMan": NS(vehicleNaviAvailable=False)})
  monkeypatch.setattr(hud_renderer, "ui_state", ui)
  draw = Mock(return_value=rl.Rectangle(469.35, 208.775, 70.65, 27.225))
  monkeypatch.setattr(hud_renderer, "draw_jetlink_badge", draw)
  hud = NS(_jetson_wordmark=object(), _status_timer_visible=False)
  rect = rl.Rectangle(12, 4, 536, 240)
  assert hud_renderer.HudRenderer.draw_corner_badges(hud, rect) == (37 if state else 0)
  if state:
    draw.assert_called_once_with(hud._jetson_wordmark, hud_renderer.JETLINK_COLORS[state], 540, 236)
  else:
    draw.assert_not_called()
  draw.reset_mock()
  assert not hud_renderer.HudRenderer.draw_corner_badges(hud, rect, alert=object())
  draw.assert_not_called()


@pytest.mark.parametrize("vehicle,remote,external,jetson,expected", [
  (True, "", False, True, ["vNAVI", "jetSON"]),
  (True, "", False, False, ["vNAVI"]),
  (False, "", False, True, ["jetSON"]),
  (False, "", False, False, []),
  (True, "phone", False, True, ["NAVI", "jetSON"]),
  (True, "", True, True, ["NAVI", "jetSON"]),
  (True, "", True, False, ["NAVI"]),
  (False, "", True, True, ["NAVI", "jetSON"]),
])
def test_navigation_anchors_the_corner_and_only_moves_jetson_when_visible(monkeypatch, vehicle, remote, external, jetson, expected):
  class Messages(dict):
    alive = valid = {"carrotMan": True, "carrotNavi": True}

  sm = Messages(carState=NS(rightBlindspot=False), carrotMan=NS(vehicleNaviAvailable=vehicle, remote=remote),
                carrotNavi=NS(connected=external))
  ui = NS(started=True, sm=sm, jetlink_badge=("jetSON", "running") if jetson else None,
          usbgpu_active=False, usbgpu_recovery_badge=None)
  monkeypatch.setattr(hud_renderer, "ui_state", ui)
  hud = NS(_jetson_wordmark=NS(width=246, height=87, label="jetSON"),
           _navi_wordmark=NS(width=246, height=87, label="NAVI"),
           _vnavi_wordmark=NS(width=246, height=87, label="vNAVI"), _status_timer_visible=False)
  rect = rl.Rectangle(12, 4, 536, 240)
  frames, labels = [], []
  monkeypatch.setattr(rl, "draw_rectangle_rounded", lambda *args: None)
  monkeypatch.setattr(rl, "draw_rectangle_rounded_lines_ex", lambda bounds, *args: frames.append(bounds))
  monkeypatch.setattr(rl, "draw_texture_ex", lambda texture, pos, angle, scale, color: labels.append((texture.label, color)))
  draw = hud_renderer.HudRenderer.draw_corner_badges
  assert draw(hud, rect) == (0, 37, 68)[len(expected)]
  assert [label for label, _ in labels] == expected
  for i, (label, color) in enumerate(labels):
    assert frames[i].width == pytest.approx(70.65)
    assert frames[i].height == pytest.approx(27.225)
    assert frames[i].x + frames[i].width == pytest.approx(540)
    assert frames[i].y + frames[i].height == pytest.approx(236 if i == 0 else frames[0].y - 4)
    rgba = {"vNAVI": (199, 125, 255, 230), "NAVI": (244, 172, 54, 230), "jetSON": (0, 255, 0, 230)}[label]
    assert (color.r, color.g, color.b, color.a) == rgba

  labels.clear()
  assert not draw(hud, rect, alert=object())
  hud._status_timer_visible = True
  assert not draw(hud, rect)
  hud._status_timer_visible = False
  sm["carState"].rightBlindspot = True
  assert not draw(hud, rect)
  assert not labels


@pytest.mark.parametrize("valid,alive,frame,age,kind,distance,shown", [
  (True, True, 10, 0.1, "fork", 350, True), (True, True, 11, 0.1, "arrive", 0, True),
  (False, True, 10, 0, "turn", 10, False), (True, False, 10, 0, "turn", 10, False),
  (True, True, 9, 0, "turn", 10, False), (True, True, 10, 2, "turn", 10, False),
  (True, True, 10, -1, "turn", 10, False), (True, True, 10, 0, "invalid", 10, False),
  (True, True, 10, 0, "turn", float("nan"), False), (True, True, 10, 0, "turn", -1, False),
])
def test_guidance_tracks_the_published_maneuver(valid, alive, frame, age, kind, distance, shown):
  name = "navInstructionCarrot"
  msg = messaging.new_message(name)
  msg.navInstructionCarrot.maneuverType = kind
  msg.navInstructionCarrot.maneuverPrimaryText = "강남대로·남부순환로"
  msg.navInstructionCarrot.maneuverDistance = distance
  class Messages(dict):
    pass
  sm = Messages(navInstructionCarrot=msg.as_reader().navInstructionCarrot)
  sm.valid, sm.alive = {name: valid}, {name: alive}
  sm.recv_frame, sm.logMonoTime = {name: frame}, {name: int((100-age) * 1e9)}
  result = current_instruction(sm, 10, 100.)
  assert (result is not None) == shown
  if shown:
    assert result.maneuverPrimaryText == "강남대로·남부순환로"


@pytest.mark.parametrize("wayon", [False, True])
def test_guidance_leaves_room_for_the_obd_column_above_the_badges(monkeypatch, wayon):
  ui = NS(sm=NS(alive={"obdData": True}), started_frame=0, new_ui=wayon, share_data=False, is_metric=True,
          obd_ble_dongle=True, jetlink_badge=("jetSON", "running"), usbgpu_active=False, usbgpu_recovery_badge=None)
  inst = NS(maneuverType="turn", maneuverModifier="right", maneuverPrimaryText="강남대로", maneuverDistance=350)
  monkeypatch.setattr(navigation, "current_instruction", lambda *_: inst)
  monkeypatch.setattr(navigation, "b1_status", lambda: False)
  monkeypatch.setattr(navigation, "_draw_arrow", Mock())
  monkeypatch.setattr(navigation, "gui_app", Mock())
  monkeypatch.setattr(navigation, "measure_text_cached", lambda *_: NS(x=100))
  monkeypatch.setattr(navigation, "gui_label", Mock())
  draw = Mock()
  monkeypatch.setattr(rl, "draw_rectangle_rounded", draw)
  navigation.draw_navigation(rl.Rectangle(0, 0, 536 if wayon else 476, 240), ui)
  panel = draw.call_args.args[0]
  assert panel.x + panel.width < 536 - 87


@pytest.mark.parametrize("meters,metric,text", [(350, True, "350 m"), (1200, True, "1.2 km"),
                                              (100, False, "350 ft"), (1609, False, "1.0 mi")])
def test_distance_units(meters, metric, text):
  assert distance_text(meters, metric) == text


@pytest.mark.parametrize("alerts,trip,index", [(False, False, 1), (False, True, 2), (True, False, 0), (True, True, 0)])
def test_home_selection_preserves_alerts_and_trip_summary(alerts, trip, index):
  obj = object.__new__(MiciMainLayout)
  pages = [NS(is_visible=True, active_alerts=lambda: alerts), NS(is_visible=True, title="info"), NS(is_visible=True, title="trip")]
  obj._alerts_layout, obj._info_layout, obj._home_layout = pages
  obj._trip = NS(visible=lambda _: trip)
  obj._rect = rl.Rectangle(0, 0, 536, 240)
  obj._scroller = Mock(items=pages)
  obj._sync_offroad_scroll()
  obj._scroller.scroll_panel.set_offset.assert_called_once_with(-536 * index)
