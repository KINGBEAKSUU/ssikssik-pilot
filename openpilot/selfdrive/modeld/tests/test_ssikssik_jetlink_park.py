"""No hardware. Exercise an ignition-on maintenance window and the USB handoff."""
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from jetlink.comma import gadget
from jetlink.openpilot import joining
from jetlink.openpilot.link import Link
from jetlink.openpilot.provision import ProvisioningRun
from openpilot import jetlink_adapter as bridge, jetlink_park as park
from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.jetlink_models import FAIRY, N16_KR8_SHA, choose_model, selected_sha


class State(dict):
  def __init__(self):
    super().__init__((k, getattr(messaging.new_message(k), k)) for k in ('carState', 'carControl', 'selfdriveState'))
    self.valid = dict.fromkeys(self, True)
    self['carState'].gearShifter = 'park'
    self['carState'].standstill = self['carState'].canValid = True

  def tick(self, now):
    self.logMonoTime = dict.fromkeys(self, now)
    return self


@pytest.fixture
def window(tmp_path, monkeypatch):
  for name in ('PARK', 'REQUEST', 'DONE'):
    monkeypatch.setattr(park, name, tmp_path / name)
  params = Params(str(tmp_path / 'params'))
  params.put_bool('IsOnroad', True)
  params.put_bool(bridge.USB_KEY, True)
  clock = Mock(return_value=10**10)
  monkeypatch.setattr(park, 'time', SimpleNamespace(monotonic_ns=clock))
  sm, monitor = State(), park.ParkMonitor()
  assert not monitor.update(sm.tick(clock()), params)
  assert not park.editable(params)
  clock.return_value += 550_000_000
  assert not monitor.update(sm.tick(clock()), params)
  assert park.editable(params) and not park.servicing()
  return params, clock, sm, monitor


@pytest.mark.parametrize('key,field,value', [
  ('carState', 'gearShifter', 'drive'), ('carState', 'gearShifter', 'reverse'), ('carState', 'gearShifter', 'neutral'),
  ('carState', 'gearShifter', 'unknown'), ('carState', 'canValid', False), ('carState', 'standstill', False),
  ('carState', 'vEgo', 0.5), ('carControl', 'latActive', True), ('carControl', 'longActive', True),
  ('selfdriveState', 'active', True), ('selfdriveState', 'enabled', True),
])
def test_leave_park_cancels_transfer(window, key, field, value):
  params, clock, sm, monitor = window
  park.request()
  run = ProvisioningRun(Mock())
  run.allowed = park.servicing
  assert not run.stop
  clock.return_value += 160_000_000
  assert monitor.update(sm.tick(clock()), params)
  setattr(sm[key], field, value)
  assert not monitor.update(sm, params)
  assert run.stop and not park.editable(params)
  assert params.get_bool("IsOnroad") and not params.get_bool("IsOffroad")


def test_expired_and_invalid_park(window):
  params, clock, sm, monitor = window
  clock.return_value += 600_000_000
  assert not park.editable(params)
  assert not park.stationary(sm, clock())
  sm.valid['carState'] = False
  assert not park.stationary(sm.tick(clock()), clock())


def test_choose_during_same_ignition_and_preserve_newer_request(window):
  params, clock, sm, monitor = window
  session = bridge.DriveModelSelection()
  session.update(params, True)
  assert choose_model(params, N16_KR8_SHA)
  assert selected_sha(params) == FAIRY
  session.update(params, True)
  assert selected_sha(params) == N16_KR8_SHA and park.servicing()
  first = park.pending()
  clock.return_value += 160_000_000
  assert monitor.update(sm.tick(clock()), params)
  park.request()
  park.complete(first)
  assert park.servicing()
  park.complete(park.pending())
  clock.return_value += 160_000_000
  assert not monitor.update(sm.tick(clock()), params)
  assert not park.servicing()


def test_explicit_retry_of_same_model_in_park(window):
  params, _, _, _ = window
  assert selected_sha(params) == FAIRY
  assert choose_model(params, FAIRY)
  assert park.servicing()


def test_release_client_before_loan():
  events = []
  link = Link(Mock())
  link.client, link.loan = Mock(), Mock()
  link.client.close.side_effect = lambda: events.append('client')
  link.loan.close.side_effect = lambda: events.append('loan')
  link.release()
  link.release()
  assert events == ['client', 'loan']


@pytest.mark.parametrize('running', [True, False])
def test_exclusive_handoff_and_rejoin(monkeypatch, tmp_path, running):
  monkeypatch.setattr(gadget, 'MODELD', tmp_path / 'state')
  monkeypatch.setattr(gadget, 'host_attached', lambda: True)
  monkeypatch.setattr(joining, 'SMALL_WARMUP_FRAMES', 0)
  monkeypatch.setattr(joining, 'background_thread', lambda: None)
  released = threading.Event()
  client = Mock(dead=False)
  small, big = Mock(), Mock(client=client, held=False, behind=None)
  small.run.return_value, big.run.return_value = 'small', 'big'
  connect = Mock(return_value=(client, None))
  state = joining.JoiningModelState(small, connect, lambda *_: big, release=released.set, reset_small=small.reset,
                                    progress=Mock(), log=Mock(), in_control=lambda: False)

  def wait_ready():
    deadline = time.monotonic() + 2
    while not state.big_model_available and time.monotonic() < deadline:
      time.sleep(.005)
    assert state.big_model_available

  try:
    wait_ready()
    if running:
      assert state.run(None, None, {}) == 'big'
    state.pause_for_service(True)
    assert state.run(None, None, {}) == 'small'
    assert released.wait(2) and connect.call_count == 1
    assert small.reset.call_count == int(running)
    assert state._drops == state._lags == 0
    state.pause_for_service(False)
    wait_ready()
    assert state.run(None, None, {}) == 'big' and connect.call_count == 2
  finally:
    state.close()
    state._thread.join(2)
