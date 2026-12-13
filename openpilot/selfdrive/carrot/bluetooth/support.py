"""Local OS capability check. BlueZ being stopped is normal while the radio is off."""
from functools import cache
from pathlib import Path


@cache
def c4_image_required(root=Path('/')):
  try:
    model = (root / 'sys/firmware/devicetree/base/model').read_bytes().rstrip(b'\0\n')
    if model != b'comma mici' or (root / 'VERSION').read_text().strip() != '20.8':
      return False
  except OSError:
    return False
  return not (root / 'usr/comma/bluetooth-radio').is_file() or not (root / 'usr/libexec/bluetooth/bluetoothd').is_file()
