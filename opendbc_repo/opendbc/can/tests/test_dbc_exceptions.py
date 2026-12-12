import pytest

from opendbc.can import CANDefine, CANPacker, CANParser
from opendbc.can.tests import TEST_DBC


class TestCanParserPackerExceptions:
  def test_civic_exceptions(self):
    dbc_file = "honda_civic_touring_2016_can_generated"
    dbc_invalid = dbc_file + "abcdef"
    msgs = [("STEERING_CONTROL", 50)]
    with pytest.raises(FileNotFoundError):
      CANParser(dbc_invalid, msgs, 0)
    with pytest.raises(FileNotFoundError):
      CANPacker(dbc_invalid)
    with pytest.raises(FileNotFoundError):
      CANDefine(dbc_invalid)
    with pytest.raises(KeyError):
      CANDefine(TEST_DBC)

    parser = CANParser(dbc_file, msgs, 0)
    with pytest.raises(IndexError):
      parser.update([b''])

    # Everything is supposed to work below
    CANParser(dbc_file, msgs, 0)
    CANParser(dbc_file, [], 0)
    CANPacker(dbc_file)
    CANDefine(dbc_file)


@pytest.mark.parametrize('address,name,size,field,start', [
  (867, 'CANFD_NAVI_POSITION_363', 16, 'MAP_LANE_COUNT', 114),
  (867, 'CANFD_NAVI_POSITION_363', 16, 'OUT_OF_BOUNDS', 127),
  (867, 'CANFD_NAVI_POSITION_363', 8, 'EXTRA', 0),
  (867, 'OTHER_LAYOUT', 16, 'EXTRA', 0),
  (2047, 'MISSING', 16, 'EXTRA', 0),
])
def test_invalid_receive_supplement(tmp_path, address, name, size, field, start):
  path = tmp_path / 'extra.dbc'
  path.write_text(f'BO_ {address} {name}: {size} XXX\n SG_ {field} : {start}|4@1+ (1,0) [0|15] "" XXX\n')
  with pytest.raises(ValueError):
    CANParser('hyundai_canfd_generated', [], 0, dbc_rx_signals=str(path))
