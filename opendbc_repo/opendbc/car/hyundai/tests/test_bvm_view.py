import pytest

from opendbc.car import structs
from opendbc.car.hyundai.tests.test_steering_handover_controller import setup_controller, step


@pytest.mark.parametrize("gear,view", [("drive", 4), ("reverse", 0), ("reverse", 1)])
def test_retired_camera_settings_cannot_request_a_view(monkeypatch, gear, view):
  controller, cs, cc, settings = setup_controller(monkeypatch)
  settings.update(CanfdBvmView=view, CanfdBvmAltTime=2, CanfdBvmReverse=2)
  cs.out.gearShifter = getattr(structs.CarState.GearShifter, gear)
  for _ in range(101):  # cover initial load and two periodic settings refreshes
    _, messages = step(controller, cs, cc)
    assert all(addr != 0x400 for addr, _, _ in messages)
