from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.canfd_signals import Ev4StopMotion, ev4_stop_motion
from opendbc.car.hyundai.stopping import CanfdStopping, StopPhase
from opendbc.car.hyundai.tests.test_stopping import make_cs, send, step


def motion(frame, reverse=False, stationary=False):
  return Ev4StopMotion(1_000_000_000 + frame * 20_000_000, reverse, stationary)


def taper():
  ctrl = CanfdStopping()
  ctrl.final_taper = True
  return ctrl


def test_ev4_taper_carries_braking_across_stop_request_and_eases_at_rest():
  ctrl = taper()
  value = -.15
  for i in range(65):
    stopped = i >= 20
    cmd = step(ctrl, speed=.02 if stopped else .09, previous_value=value, ev4_motion=motion(i, stationary=stopped))
    assert cmd.stop_req == 1 and cmd.raw == cmd.value
    assert value <= cmd.value + 1e-9 <= value + .010001
    if i < 29:
      assert cmd.value == -.15
    value = cmd.value
  assert value == 0. and ctrl.phase == StopPhase.held


def test_ev4_weak_taper_after_pedal_release_rebuilds_braking_without_step():
  ctrl = taper()
  value = 0.
  for i in range(11):
    cmd = step(ctrl, speed=.15, previous_value=value, accel=-.02*(i+1), ev4_motion=motion(i))
    assert cmd.stop_req == 0 and cmd.raw == cmd.value
    assert value - .020001 <= cmd.value <= value
    value = cmd.value
  assert value == -.15


def test_ev4_reverse_needs_distinct_samples_and_scales_with_speed():
  ctrl = taper()
  for i in (0, 0, 0, 8):
    cmd = step(ctrl, speed=.10, previous_value=-.15, ev4_motion=motion(i, reverse=True))
    assert cmd.stop_req == 1 and cmd.value == -.15
  for i in range(9, 32):
    cmd = step(ctrl, speed=.14, previous_value=cmd.value, ev4_motion=motion(i, reverse=True))
    assert cmd.stop_req == 1 and -.5 <= cmd.value < -.15
  assert cmd.value == -.5
  for i in range(32, 72):
    cmd = step(ctrl, speed=.04, previous_value=cmd.value, ev4_motion=motion(i, reverse=True))
  assert cmd.value == pytest.approx(-.15)
  assert step(ctrl, held=True, ev4_motion=motion(72)).value == 0.
  assert step(ctrl, ev4_motion=motion(73, reverse=True)).value == 0.


@pytest.mark.parametrize("reset", ["driver", "departure", "missing", "forward"])
def test_ev4_reverse_history_does_not_cross_interruptions(reset):
  ctrl = taper()
  for i in (1, 2):
    step(ctrl, previous_value=-.15, ev4_motion=motion(i, reverse=True))
  cmd = step(ctrl, previous_value=-.15, active=reset != "driver", requested=reset != "departure",
             ev4_motion=None if reset == "missing" else motion(3))
  if reset in ("driver", "departure"):
    assert cmd is None
  elif reset == "missing":
    assert cmd.value == 0.
  assert step(ctrl, previous_value=-.15, ev4_motion=motion(4, reverse=True)).value == -.15


@pytest.mark.parametrize("skip", ["off", "other_car", "smooth_lead", "urgent", "held", "stationary"])
def test_ev4_handoff_does_not_override_existing_stop_modes(skip):
  ctrl = taper()
  ctrl.final_taper = skip != "off"
  cmd = step(ctrl, speed=.02, previous_value=0. if skip == "stationary" else -.15, held=skip == "held",
             accel=-1.2 if skip == "urgent" else -.5, smooth_lead_stop=skip == "smooth_lead",
             ev4_motion=None if skip == "other_car" else motion(1, stationary=skip == "stationary"))
  assert cmd.stop_req == 1 and cmd.raw == cmd.value == 0.


@pytest.mark.parametrize("camera", [True, False])
@pytest.mark.parametrize("block", ["none", "brakePressed", "gasPressed", "brakeHoldActive", "parkingBrake", "invalid", "reverse", "soft", "disabled"])
def test_ev4_packed_stop_keeps_driver_and_vehicle_interlocks(camera, block):
  cs, ctrl = make_cs(), taper()
  cs.ev4_stop_motion = motion(1)
  first = send(camera, ctrl, cs, previous_value=-.15)
  assert first["StopReq"] == 1 and first["aReqValue"] == pytest.approx(-.15)
  if block == "invalid":
    cs.out.canValid = False
  elif block == "reverse":
    cs.out.gearShifter = "reverse"
  elif block == "soft":
    cs.softHoldActive = 1
    cs.out.brakePressed = True
  elif block not in ("none", "disabled"):
    setattr(cs.out, block, True)
  final = send(camera, ctrl, cs, previous_value=-.15, enabled=block != "disabled")
  assert final["StopReq"] == int(block in ("none", "soft"))
  assert final["aReqRaw"] == final["aReqValue"] == pytest.approx(-.15 if block == "none" else 0.)


@pytest.mark.parametrize("direction", [0x00, 0x20, 0x50, 0x60, 0x80, 0x90, 0xa0, 0xaf, 0xf0])
def test_ev4_reverse_uses_both_direction_fields_only(direction):
  packets = {0xA0: bytes(7) + bytes([direction]) + bytes(16), 0x175: bytes(24), 0x60: bytes(32)}
  vals = {"WHEEL_SPEEDS": {}, "TCS": {"ESC_StdStillVal": 1}, "ESP_STATUS": {"AVH_Sta": 0}}
  now = 1_000_000_000
  parser = NS(bus_timeout=False, dat=packets, vl=vals, ts_nanos={k: {"COUNTER": now} for k in vals})
  assert ev4_stop_motion(parser, now) == Ev4StopMotion(now, direction in (0xa0, 0xaf), direction == 0)
  for name, address in zip(vals, packets, strict=True):
    parser.ts_nanos[name]["COUNTER"] = now - 60_000_001
    assert ev4_stop_motion(parser, now) is None
    parser.ts_nanos[name]["COUNTER"] = now
    saved = packets[address]
    packets[address] = saved[:-1]
    assert ev4_stop_motion(parser, now) is None
    packets[address] = saved
  parser.bus_timeout = True
  assert ev4_stop_motion(parser, now) is None
