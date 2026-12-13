"""EV4 bus 0 navigation records. Check EV4-only fields and the shared parser independently."""
import pytest

from opendbc.can import CANParser
from opendbc.can.dbc import DBC
from opendbc.car import Bus
from opendbc.car.hyundai.carstate import EV4_NAVI_RX_DBC
from opendbc.car.hyundai.tests.test_speed_camera import _make_real_canfd_navi
from opendbc.car.hyundai.values import CAR


@pytest.mark.parametrize('address,offset,raw,expected', [
  (0x241, 16, (1 << 29, 3 << 29), (45, 135)),
  (0x418, 8, (35123456, 127654321), (35.123456, 127.654321)),
  (0x241, 16, (0, 0), (0, 0)),
])
def test_position_copies(address, offset, raw, expected):
  parser = CANParser('kia_ev4_rx_bus0', [(address, 0)], 0)
  data = bytearray(32)
  data[offset:offset + 8] = b''.join(v.to_bytes(4, 'little') for v in raw)
  parser.update([(1_000_000_000, [(address, bytes(data), 0)])])
  values = parser.vl[address]
  assert (values['LATITUDE'], values['LONGITUDE']) == pytest.approx(expected, abs=1e-7)


@pytest.mark.parametrize('address,kind,length,byte,shift', [
  (0x093, 'PROLONG', 24, 15, 3),
  (0x094, 'PROSHORT', 32, 15, 2),
  (0x098, 'PROSHORT', 16, 15, 2),
  (0x099, 'SEGMENT', 24, 13, 5),
  (0x09A, 'STUB', 24, 15, 0),
  (0x363, 'POS', 16, 10, 2),
])
def test_record_counter_wrap(address, kind, length, byte, shift):
  rx = CANParser('kia_ev4_rx_bus0', [(address, 0)], 0)
  ev4 = CANParser('hyundai_canfd_generated', [(address, 0)], 0, dbc_rx_signals=EV4_NAVI_RX_DBC)
  field = f'{kind}_CYCLIC_COUNTER'
  for tick, value in enumerate((2, 3, 0, 1), start=1):
    data = bytearray(length)
    data[10] = 1  # Path 8 for POSITION. Bit 82 belongs to its record counter.
    if address == 0x363:
      data[14] = 3 << 2
    data[byte] |= value << shift
    frame = [(tick * 100_000_000, [(address, bytes(data), 0)])]
    rx.update(frame)
    ev4.update(frame)
    assert rx.vl[address][field] == value
    assert ev4.vl[address][field if address == 0x099 else 'EV4_' + field] == value
    if address == 0x363:
      assert ev4.vl[address]['MAP_LANE_COUNT'] == 3
      assert 'EV4_MAP_LANE_COUNT' not in ev4.vl[address]
      assert ev4.vl[address]['POS_PATH_INDEX_RAW'] == rx.vl[address]['POS_PATH_INDEX_RAW'] == 8


@pytest.mark.parametrize('dbc', ['kia_ev4_rx_bus0', 'hyundai_canfd_generated'])
def test_logged_second_road_records(dbc):
  parser = CANParser(dbc, [(0x099, 0), (0x09A, 0)], 0, dbc_rx_signals=EV4_NAVI_RX_DBC if dbc == 'hyundai_canfd_generated' else None)
  # Independent frames with an all-FF first slot.
  parser.update([(1_000_000_000, [
    (0x099, bytes.fromhex('8f3ea6ffffffffffffffffffffffffffc62739391710fcff'), 0),
    (0x09A, bytes.fromhex('3ef85effffffffffffffffffffffffffc52739a9a10625e2'), 0),
  ])])
  seg, stub = parser.vl[0x099], parser.vl[0x09A]
  assert seg['SEGMENT_OFFSET'] == stub['STUB_OFFSET'] == 8191
  assert seg['SEGMENT_PATH_INDEX_2'] == stub['STUB_PATH_INDEX_2'] == 9
  assert seg['SEGMENT_OFFSET_2'] == 1990
  assert stub['STUB_OFFSET_2'] == 1989
  assert seg['SEGMENT_FUNCTIONAL_ROAD_CLASS_2'] == stub['STUB_ROAD_CLASS_RAW_2'] == 1
  assert seg['SEGMENT_CALCULATED_ROUTE_2'] == stub['STUB_ROUTE_FLAG_2'] == 0
  assert (seg['SEGMENT_FOW_2'], seg['SEGMENT_LANE_COUNT_2'], seg['SEGMENT_CYCLIC_COUNTER_2']) == (7, 1, 0)
  assert (stub['STUB_FOW_2'], stub['STUB_LANE_COUNT_RAW_2'], stub['STUB_CYCLIC_COUNTER_2']) == (5, 2, 2)


def test_logged_tbt_copy_is_distinct_from_next_distance():
  parser = CANParser('hyundai_canfd_generated', [(0x2A3, 0)], 0, dbc_overlay='hyundai_canfd_navi_tbt_24')
  data = bytes.fromhex('7d39620000000000b20000003800f1303116380003000000')
  assert parser.update([(1_000_000_000, [(0x2A3, data, 0)])]) == {0x2A3}
  tbt = parser.vl[0x2A3]
  assert tbt['TBT_DISTANCE_TURN_POINT_COPY'] == tbt['TBT_DISTANCE_TURN_POINT'] == 56
  assert (tbt['TBT_SCALE_COPY'], tbt['TBT_DIST_DECIMAL_COPY']) == (1, 3)
  assert (tbt['TBT_NEXT_DISTANCE'], tbt['TBT_NEXT_SCALE'], tbt['TBT_NEXT_DIST_DECIMAL']) == (3, 1, 6)


@pytest.mark.parametrize('model', [CAR.KIA_EV4, CAR.KIA_PV5, CAR.KIA_EV6, CAR.KIA_EV9, CAR.HYUNDAI_IONIQ_5])
def test_ev4_navigation_supplement_is_powertrain_only(monkeypatch, model):
  common = DBC('hyundai_canfd_generated')
  supplement = DBC(EV4_NAVI_RX_DBC)
  addresses = {0x093, 0x094, 0x098, 0x099, 0x09A, 0x363}
  assert supplement.addr_to_msg.keys() == addresses
  assert sum(len(msg.sigs) for msg in supplement.addr_to_msg.values()) == 30
  _, parsers = _make_real_canfd_navi(monkeypatch, model)
  for bus in (Bus.pt, Bus.cam, Bus.alt):
    parser = parsers[bus]
    for addr, extra in supplement.addr_to_msg.items():
      base = common.addr_to_msg[addr]
      msg = parser.dbc.addr_to_msg[addr]
      assert (msg.name, msg.size) == (base.name, base.size)
      assert parser.dbc.name_to_msg[msg.name] is msg
      assert not (base.sigs.keys() & extra.sigs.keys())
      if bus == Bus.pt and model == CAR.KIA_EV4:
        assert msg.sigs == base.sigs | extra.sigs
        assert parser.vl[addr].keys() == msg.sigs.keys()
      else:
        assert msg.sigs == base.sigs
    tbt = bus == Bus.pt and model in (CAR.KIA_EV4, CAR.KIA_PV5)
    assert parser.dbc.addr_to_msg[0x2A3].size == (24 if tbt else 32)
  assert 'EV4_MAP_LANE_COUNT' not in common.addr_to_msg[0x363].sigs
  assert common.addr_to_msg[0x363].sigs['POS_CYCLIC_COUNTER'].start_bit == 83
  assert supplement.addr_to_msg[0x363].sigs['EV4_POS_CYCLIC_COUNTER'].start_bit == 82
  assert 'EV4_POS_CYCLIC_COUNTER' not in DBC('hyundai_canfd_generated', overlay='hyundai_canfd_navi_tbt_24').addr_to_msg[0x363].sigs
