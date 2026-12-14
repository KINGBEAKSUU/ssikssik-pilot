from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.tests.test_bus_lane_overtake import _car, _cm, _helper, _model, _radar

State = log.LaneChangeState


def _step(h, car, radar, *, valid=True):
  h.update(car, _model(), True, .1, _cm(), radar, assistant_valid=valid)


def _track(distance, relative, *, left=False):
  return SimpleNamespace(status=True, dRel=distance, vRel=relative, dPath=3.5 if left else -3.5)


def _queue(direction):
  h, car, radar = _helper(), _car(lane=2 if direction == "pass" else 1), _radar()
  h.keepRightLaneTime = 15
  if direction == "return":
    h.auto_overtake_return_pending = True
    h.auto_overtake_return_wait_timer = 5.
    h.auto_overtake_return_clear_timer = 3.
  elif direction == "keep":
    h.keep_right_lane1_timer = 15.
    h.keep_right_clear_timer = 3.
  for _ in range(25):
    _step(h, car, radar)
    if h.lane_change_state == State.preLaneChange:
      break
  assert h.lane_change_state == State.preLaneChange
  return h, car, radar


@pytest.mark.parametrize("distance, relative", [(43.8, -1.8), (69.8, -3.7), (70.1, -2.2), (82.7, -3.), (50.9, -.4)])
@pytest.mark.parametrize("source", ["leadsRight", "leadsRight2", "leadRight", "leadsCutIn", "vision"])
def test_return_waits_when_closing_on_right_lane(distance, relative, source):
  h, car, radar, model = _helper(), _car(v_kph=90.), _radar(), _model()
  obj = _track(distance, relative)
  if source == "vision":
    model.leadsV3 = [SimpleNamespace(prob=.9, x=[distance], y=[3.4], v=[car.vEgo + relative])]
  else:
    setattr(radar, source, obj if source == "leadRight" else [obj])
  assert not h._auto_overtake_return_right_safe(car, model, radar)
  assert h._auto_overtake_return_right_safe(car, _model(), _radar())


@pytest.mark.parametrize("direction", ["return", "keep"])
def test_return_rechecks_right_and_requires_clear_interval(direction):
  h, car, radar = _queue(direction)
  radar.leadsRight = [_track(70., -2.2)]
  _step(h, car, radar)
  assert h.lane_change_state == State.off and not h.ssikssik_lane_change_count
  radar.leadsRight = [_track(75., 1.5)]
  # Retrying an aborted pass return also restarts its five-second minimum wait.
  for _ in range(99 if direction == "return" else 59):
    _step(h, car, radar)
    assert h.lane_change_state == State.off
  for _ in range(4):
    _step(h, car, radar)
  assert h.lane_change_state == State.laneChangeStarting
  assert h.lane_change_direction == log.LaneChangeDirection.right


@pytest.mark.parametrize("left", [False, True])
def test_projected_rear_track_beyond_display_range(left):
  h, car, radar = _helper(), _car(), _radar()
  clear = h._auto_overtake_left_safe if left else h._auto_overtake_return_right_safe
  obj = _track(-35., 8., left=left)
  setattr(radar, "leadsLeft2" if left else "leadsRight2", [obj])
  assert not clear(car, _model(), radar)
  obj.vRel = -2.
  assert clear(car, _model(), radar)


def test_pass_waits_for_left_car_to_pull_further_ahead():
  h, car, radar = _helper(), _car(v_kph=97.), _radar()
  radar.leadsLeft = [_track(34.3, 6.3, left=True)]
  assert not h._auto_overtake_left_safe(car, _model(), radar)
  radar.leadsLeft[0].dRel = 50.
  assert h._auto_overtake_left_safe(car, _model(), radar)


@pytest.mark.parametrize("distance, relative", [(125.9, -5.5), (105.4, -2.4), (27.1, 1.)])
def test_no_pass_for_distant_or_pulling_away_lead(distance, relative):
  h, car = _helper(), _car(v_kph=95.)
  h.autoOvertakeFastSpeedDiffKph = 7
  radar = _radar(v_lead_kph=95. + 3.6 * relative, d_rel=distance)
  radar.leadOne.vRel = relative
  for _ in range(125):
    _step(h, car, radar)
    assert not h.auto_overtake_in_progress
  assert h.auto_overtake_slow_timer == h.auto_overtake_fast_timer == 0.


@pytest.mark.parametrize("source", ["hda", "hda_section", "cam", "section", "school"])
def test_speed_limit_is_not_evidence_of_a_slow_lead(source):
  h, car, radar, nav = _helper(), _car(v_kph=83.5), _radar(v_lead_kph=83.), _cm()
  h.autoOvertakeFastSpeedDiffKph = 7
  nav.desiredSource, nav.desiredSpeed = source, 88
  for _ in range(125):
    h.update(car, _model(), True, .1, nav, radar)
    assert not h.auto_overtake_in_progress
  radar.leadOne.vLead = 70. / 3.6
  for _ in range(20):
    h.update(car, _model(), True, .1, nav, radar)
  assert h.auto_overtake_in_progress


@pytest.mark.parametrize("fault", ["lost", "changed", "vision_only"])
def test_fast_pass_rechecks_confirmed_lead(fault):
  h, car, radar = _queue("pass")
  if fault == "lost":
    radar.leadOne.status = False
  elif fault == "changed":
    radar.leadOne.radarTrackId += 1
  else:
    radar.leadOne.radar = False
  _step(h, car, radar)
  assert not h.auto_overtake_in_progress and h.lane_change_state == State.off


@pytest.mark.parametrize("direction", ["pass", "return", "keep"])
@pytest.mark.parametrize("override", ["gasPressed", "brakePressed", "steeringPressed", "stale"])
def test_no_automatic_pulse_survives_override_or_stale_radar(direction, override):
  h, car, radar = _queue(direction)
  if override != "stale":
    setattr(car, override, True)
  for _ in range(130):
    _step(h, car, radar, valid=override != "stale")
    assert h.lane_change_state == State.off and not h.ssikssik_lane_change_count
  assert not (h.auto_overtake_in_progress or h.auto_overtake_return_in_progress or h.keep_right_in_progress)


@pytest.mark.parametrize("direction", ["pass", "return", "keep"])
@pytest.mark.parametrize("executing", [False, True])
def test_countersteer_cancels_both_automatic_paths(direction, executing):
  h, car, radar = _queue(direction)
  if executing:
    _step(h, car, radar)
    assert h.lane_change_state == State.laneChangeStarting
  car.steeringPressed, car.steeringTorque = True, -2. if direction == "pass" else 2.
  _step(h, car, radar)
  assert h.lane_change_state == State.off and not h.auto_overtake_return_pending
  car.steeringPressed, car.steeringTorque = False, 0.
  for _ in range(500):
    _step(h, car, radar)
    assert not (h.auto_overtake_in_progress or h.auto_overtake_return_in_progress or h.keep_right_in_progress)


def test_pedal_or_input_gap_does_not_abort_ongoing_lateral_move():
  h, car, radar = _queue("pass")
  _step(h, car, radar)
  car.gasPressed = True
  _step(h, car, radar, valid=False)
  assert h.lane_change_state == State.laneChangeStarting and h.auto_overtake_in_progress


def test_keep_right_completion_observes_configured_pass_cooldown():
  h, car, radar = _queue("keep")
  _step(h, car, radar)
  h.lane_change_state = State.laneChangeFinishing
  h.lane_change_ll_prob = .995
  car.vehicleNaviCurrentLane = 2
  _step(h, car, radar)
  assert h.auto_overtake_cooldown == h.autoOvertakeCooldown
  for _ in range(80):
    _step(h, car, radar)
    assert not h.auto_overtake_in_progress
  for _ in range(50):
    _step(h, car, radar)
  assert h.auto_overtake_in_progress


@pytest.mark.parametrize("pending", [False, True])
def test_driver_holding_left_prevents_other_automatic_right_retry(pending):
  h, car, radar = _helper(), _car(lane=1), _radar()
  h.keepRightLaneTime = 15
  h.auto_overtake_return_pending = pending
  h.keep_right_lane1_timer = 0. if pending else 14.
  car.steeringPressed, car.steeringTorque = True, 2.
  _step(h, car, radar)
  car.steeringPressed, car.steeringTorque = False, 0.
  for _ in range(700):
    _step(h, car, radar)
    assert not h.auto_overtake_return_pending
    assert h.lane_change_state == State.off
  for _ in range(900):
    _step(h, car, radar)
    if h.lane_change_state == State.laneChangeStarting:
      break
  assert h.keep_right_in_progress and h.lane_change_direction == log.LaneChangeDirection.right


def test_manual_lever_still_works_during_automatic_hold():
  h, car, radar = _helper(), _car(), _radar()
  h.ev4_auto_lane_hold = 60.
  _step(h, car, radar)
  car.leftBlinker = True
  car.leftBlinkerStalkCount += 1
  for _ in range(4):
    _step(h, car, radar)
  assert h.lane_change_state == State.laneChangeStarting
  assert h.lane_change_direction == log.LaneChangeDirection.left and not h.auto_overtake_in_progress


def test_keep_right_checks_rear_approach_with_passing_disabled(monkeypatch):
  h, car, radar = _helper(), _car(lane=1), _radar()
  h.autoOvertakeEnabled = False
  h.keepRightLaneTime = 15
  for i in range(9):
    monkeypatch.setattr("time.monotonic", lambda i=i: 100. + i * .05)
    car.rightRearLongDist = 24.9 - i * .2
    _step(h, car, radar)
  assert not h._auto_overtake_return_right_safe(car, _model(), radar)


def test_rightmost_lane_blocks_stale_return_despite_open_geometry():
  h, car, radar = _helper(), _car(lane=2, count=2), _radar()
  assert not h._auto_overtake_return_right_safe(car, _model(), radar)
  car.vehicleNaviCurrentLane = 1
  assert h._auto_overtake_return_right_safe(car, _model(), radar)


def test_radar_fault_cancels_queued_keep_right():
  h, car, radar = _queue("keep")
  radar.radarErrors.radarFault = True
  _step(h, car, radar)
  assert not h.keep_right_in_progress and not h.ssikssik_lane_change_count
  assert h.lane_change_state == State.off


def test_countersteering_a_lamp_only_right_change_also_prevents_automatic_retry():
  h, car, radar = _helper(), _car(lane=1), _radar()
  h.keepRightLaneTime = 15
  _step(h, car, radar)
  car.rightBlinker = True
  for _ in range(4):
    _step(h, car, radar)
  assert h.lane_change_state == State.laneChangeStarting and not h.keep_right_in_progress
  car.steeringPressed, car.steeringTorque = True, 2.
  _step(h, car, radar)
  assert h.lane_change_state == State.off
  car.rightBlinker = car.steeringPressed = False
  car.steeringTorque = 0.
  for _ in range(500):
    _step(h, car, radar)
    assert not h.keep_right_in_progress
