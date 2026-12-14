"""Ev4ForkLane using the production RX overlays and serialized CarState."""
import pytest

from opendbc.can import CANParser
from opendbc.car import structs
from opendbc.car.hyundai.carstate import CANFD_NAVI_TBT_DBC, EV4_NAVI_RX_DBC
from opendbc.car.hyundai.ev4_fork_lane import Ev4ForkLane
from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum


def packet(address, value, *, bad=False):
  data = bytearray({0x094: 32, 0x099: 24, 0x09A: 24, 0x363: 16, 0x364: 16, 0x2A3: 24}[address])
  data[8:16] = value.to_bytes(8, 'little')
  data[16:] = bytes([255]) * (len(data) - 16)
  if address == 0x2A3:
    data[22:] = bytes(2)
  data[:2] = (hkg_can_fd_checksum(address, None, data) ^ int(bad)).to_bytes(2, 'little')
  return address, bytes(data), 0


def segment(off=700, count=1, path=8, calc=1):
  return packet(0x099, off | path << 13 | calc << 22 | 1 << 24 | 3 << 32 | count << 36)


def leg(off, kind, angle, count, *, route=1, path=8):
  return packet(0x09A, off | path << 13 | kind << 24 | 1 << 32 | route << 35 | (angle & 255) << 40 | 3 << 48 | count << 52)


def taper(start=500, raw=6, length=100, kind=1, *, bad=False):
  return packet(0x094, start | 8 << 13 | length << 23 | kind << 33 | raw << 43 | 16 << 53, bad=bad)


class Approach:
  def __init__(self):
    self.cp = CANParser('hyundai_canfd_generated', [(a, 0) for a in (0x099, 0x09A, 0x094, 0x363, 0x364, 0x2A3)],
                        0, dbc_overlay=CANFD_NAVI_TBT_DBC, dbc_rx_signals=EV4_NAVI_RX_DBC)
    self.receiver = Ev4ForkLane()
    self.now = 1_000_000_000

  def step(self, *frames, ms=100, traveled=0., turn=4, remaining=None, lane=2, count=2, base=2,
           live=True, reset=0, source=1, age=0, pending=False, route=1, projected=False, pos_path=8, speed=25.):
    self.now += ms * 1_000_000
    self.cp.update([self.now, [*frames, packet(0x363, pos_path << 13 | base << 50), packet(0x364, 1)]])
    ret = structs.CarState(vEgo=speed, vehicleNaviMainline=True, vehicleNaviTurnSource=source,
                           vehicleNaviStockTbtMonoTime=0 if projected else self.now - age * 1_000_000,
                           vehicleNaviTurnDistanceUnconfirmed=pending, vehicleNaviCurveRouteState=route, vehicleNaviTurnInfo=turn,
                           vehicleNaviTurnDistance=700 - traveled if remaining is None else remaining,
                           vehicleNaviCurrentLane=lane, vehicleNaviLaneCount=count, vehicleNaviMappedLaneCount=base)
    self.receiver.update(self.cp, traveled, ret, live=live, reset_time=reset)
    with structs.CarState.from_bytes(ret.to_bytes()) as state:
      self.opening = state.vehicleNaviForkLaneOpeningMonoTime
      return state.vehicleNaviForkLane, state.vehicleNaviForkLaneHold

  def right(self, *zone):
    self.step(segment(), leg(700, 0xA9, 15, 1), *zone)
    return self.step(leg(700, 0x49, 0, 2), ms=400)


def test_right_waits_for_both_taper_and_stable_camera():
  a = Approach()
  assert a.right(taper()) == (3, True)
  assert a.step(traveled=200, count=3) == (3, True)
  assert a.step(traveled=300, count=3, ms=300) == (3, True)
  assert a.step(traveled=500, count=3) == (3, False)
  assert a.step(traveled=530, count=3, lane=3, ms=300) == (3, True)
  assert a.step(traveled=535, count=3, lane=3, ms=250) == (3, True)


def test_same_fork_cannot_drop_hold_during_camera_renumbering():
  a = Approach()
  assert a.right(taper()) == (3, True)
  for lane, count in ((2, 3), (3, 3), (2, 3), (2, 2), (2, 3)):
    for _ in range(5):
      assert a.step(traveled=490, lane=lane, count=count, ms=50) == (3, True)
  assert a.step(traveled=500, count=3, ms=50) == (3, False)


def test_left_two_through_lanes():
  a = Approach()
  a.step(segment(count=2), leg(700, 0xA9, -7, 2), turn=3, lane=3, count=4, base=4)
  assert a.step(leg(700, 0x49, 2, 2), ms=400, turn=3, lane=3, count=4, base=4) == (2, False)
  assert a.step(turn=3, lane=2, count=4, base=4) == (2, True)
  assert a.step(ms=250, turn=3, lane=2, count=4, base=4) == (2, True)
  assert a.step(turn=3, lane=2, count=5, base=4) == (2, True)


def test_delayed_profile_and_mainline_expansion():
  a = Approach()
  assert a.right() == (0, False)
  assert a.step(taper()) == (3, True)
  assert a.step(lane=3, count=3, base=3) == (0, False)
  assert a.step(lane=3, count=3, base=3, ms=250) == (4, True)
  assert a.step(lane=3, count=4, base=3, traveled=515) == (4, True)
  assert a.step(lane=3, count=4, base=3, traveled=520, ms=250) == (4, False)


def test_consecutive_exits_wait_for_selected_opening():
  a = Approach()
  a.step(leg(300, 0xA9, 0, 2), taper(100))
  assert a.step(leg(300, 0x49, 11, 1), ms=350) == (0, False)
  assert a.right(taper(200, length=250)) == (3, True)
  a.step(count=3, traveled=200)
  assert a.step(count=3, traveled=300, ms=300) == (3, True)
  assert a.step(count=3, traveled=341) == (3, False)


def test_short_exit_observation_includes_camera_debounce_but_never_releases_early():
  a = Approach()
  assert a.right(taper(648, length=26)) == (3, True)
  assert a.step(traveled=641, count=3) == (3, True)
  assert not a.opening
  assert a.step(traveled=643, count=3, ms=80) == (3, True)
  start = a.now
  assert a.opening == start
  assert a.step(traveled=648, count=3, ms=160) == (3, True)
  assert a.opening == start
  assert a.step(traveled=649, count=3, ms=20) == (3, False)
  assert a.opening == start
  assert a.step(traveled=650, count=3, lane=3) == (3, True)
  assert not a.opening


def test_short_exit_requires_continuous_observation_and_actual_taper():
  a = Approach()
  a.right(taper(600, length=50))
  a.step(traveled=595, count=3)
  first = a.opening
  assert first
  a.step(traveled=596, count=2)
  assert not a.opening
  a.step(traveled=597, count=3)
  assert a.opening > first
  assert a.step(traveled=599, count=3, ms=300) == (3, True)
  assert a.step(traveled=600, count=3) == (3, False)
  a.step(traveled=601, count=3, projected=True)
  assert not a.opening


@pytest.mark.parametrize('zone,inputs', [
  (taper(598, length=51), {}), (taper(600, length=44), {}), (taper(600, length=50), {'remaining': 155}),
  (taper(600, length=50), {'speed': 0}), (taper(600, length=50), {'speed': float('nan')}),
  (taper(600, length=50), {'speed': 10}), (taper(600, length=50), {'lane': 1}),
  (taper(600, length=50), {'lane': 3}), (taper(600, length=50), {'pending': True}),
])
def test_no_short_exit_observation_without_close_match(zone, inputs):
  a = Approach()
  a.right(zone)
  a.step(traveled=595, count=3, **inputs)
  assert not a.opening


def test_short_exit_does_not_use_camera_expansion_at_earlier_exit():
  a = Approach()
  a.step(leg(570, 0xA9, 0, 2))
  a.step(leg(570, 0x49, 11, 1), ms=350)
  a.right(taper(600, length=50))
  a.step(count=3, traveled=595)
  assert a.step(count=3, traveled=600, ms=300) == (0, False)  # two nearby forks are ambiguous
  assert not a.opening


@pytest.mark.parametrize('fault', [
  {'turn': 3}, {'remaining': 910}, {'remaining': 0}, {'remaining': float('nan')}, {'traveled': 200, 'remaining': 670},
  {'lane': 0}, {'count': 15}, {'base': 0}, {'route': 0}, {'source': 2}, {'age': 451}, {'age': -1}, {'live': False},
  {'pending': True}, {'projected': True}, {'pos_path': 0}, {'ms': 451}, {'ms': -10}, {'traveled': -1.}, {'traveled': float('nan')},
])
def test_missing_or_conflicting_input(fault):
  a = Approach()
  assert a.right(taper()) == (3, True)
  assert a.step(**fault) == (0, False)


@pytest.mark.parametrize('zone', [taper(length=70), taper(raw=7), taper(raw=1023), taper(kind=2), taper(bad=True)])
def test_no_inference_from_bad_zone(zone):
  assert Approach().right(zone) == (0, False)


@pytest.mark.parametrize('reset', [
  [segment(calc=2, path=0), segment()], [segment(calc=0)], [segment(path=9)],
  [packet(0x363, 0)], [packet(0x364, 2)], [packet(0x2A3, 9), packet(0x2A3, 0x42)],
  [packet(0x2A3, 0x42 | 0xffff << 8), packet(0x2A3, 0x42)],
])
def test_do_not_recover_old_fork_after_reset(reset):
  a = Approach()
  assert a.right(taper()) == (3, True)
  assert a.step(*reset) == (0, False)
  assert a.step(ms=300) == (0, False)


@pytest.mark.parametrize('primary', [leg(700, 0xA9, 15, 1, route=0), leg(700, 0xA9, 15, 1, path=9),
                                     leg(700, 0xA9, 15, 2), leg(700, 0xA9, -8, 1)])
def test_needs_matching_selected_leg(primary):
  a = Approach()
  a.step(segment(), primary, taper())
  assert a.step(leg(700, 0x49, 0, 2), ms=350) == (0, False)
