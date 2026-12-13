from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.navigation.mapsd import area_preview, stock_area_requested
from openpilot.selfdrive.navigation.renderer import MapRenderer, Position
from openpilot.selfdrive.navigation.tests.test_vehicle_navi_route import _FakeMapboxArchive, _gps


class SM(dict):
  pass


def parked_ev4():
  sm = SM(carState=NS(canValid=True, vehicleNaviTurnSource=1, vehicleNaviTurnDisplayType=2, vehicleNaviTurnInfo=-1),
          carrotMan=NS(vehicleNaviAvailable=True, externalRouteActive=False, nGoPosDist=0, nGoPosTime=0),
          carrotNavi=NS(connected=False))
  sm.valid = sm.alive = dict.fromkeys(sm, True)
  sm.recv_time = dict.fromkeys(sm, 9.9)
  return sm


def test_parked_off_route_without_turn_or_known_street():
  sm = parked_ev4()
  assert stock_area_requested(sm, 10., None, True, True, False)
  assert stock_area_requested(sm, 10., None, True, True, True)
  assert not stock_area_requested(sm, 10., object(), True, True, False)
  assert not stock_area_requested(sm, 10., None, False, True, False)
  assert not stock_area_requested(sm, 10., None, True, False, False)
  assert not stock_area_requested(sm, 11., None, True, True, False)


@pytest.mark.parametrize('key,attr,value', [
  ('carState', 'vehicleNaviTurnDisplayType', 8), ('carState', 'vehicleNaviTurnDisplayType', 3),
  ('carState', 'canValid', False), ('carState', 'vehicleNaviTurnSource', 2),
  ('carrotMan', 'vehicleNaviAvailable', False), ('carrotMan', 'externalRouteActive', True),
  ('carrotMan', 'nGoPosDist', 12), ('carrotNavi', 'connected', True),
])
def test_no_area_preview_on_cancel_or_other_route(key, attr, value):
  sm = parked_ev4()
  setattr(sm[key], attr, value)
  assert not stock_area_requested(sm, 10., None, True, True, False)


def test_area_does_not_snap_to_road_or_create_model_route():
  gps = _gps(speed=0.)
  road = ([(110, -100), (110, 160)], 'street', 'none', False)
  renderer = MapRenderer(_FakeMapboxArchive([road]))
  image, status = area_preview(renderer, gps)
  plain = renderer.render(Position(gps.latitude, gps.longitude, gps.bearing))
  assert status == 'area' and plain.complete and not plain.valid and not plain.route_present
  assert np.array_equal(image, plain.image)
  assert image[:, 235:241].any() and not image[:, 150:210].any()


def test_empty_offscreen_or_missing_tiles_are_not_an_area_map():
  gps = _gps()
  archive = _FakeMapboxArchive([([(250, -100), (250, 160)], 'street', 'none', False)])
  assert area_preview(MapRenderer(archive), gps) == (None, 'no_roads')
  archive.get = lambda *args: None
  assert area_preview(MapRenderer(archive), gps) == (None, 'tiles')
