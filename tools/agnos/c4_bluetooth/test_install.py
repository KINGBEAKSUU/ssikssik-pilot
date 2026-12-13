import json
from types import SimpleNamespace as NS

import pytest

from tools.agnos.c4_bluetooth import install as bt


def test_release_has_only_paired_ab_images():
  boot, system = bt.images()
  assert [boot['name'], system['name']] == ['boot', 'system']
  assert not boot['sparse'] and system['sparse']
  for part in (boot, system):
    assert part['has_ab'] and part['url'].endswith(f"/agnos-{bt.VARIANT}/{part['name']}.img.xz")
    assert part['size'] > part['compressed_size'] > 0
    for key in ('hash', 'hash_raw', 'compressed_hash'):
      assert len(bytes.fromhex(part[key])) == 32


def test_reject_manifest_change(monkeypatch, tmp_path):
  fake = tmp_path / 'manifest'
  fake.write_text(bt.MANIFEST.read_text().replace('boot.img.xz', 'other.img.xz'))
  monkeypatch.setattr(bt, 'MANIFEST', fake)
  with pytest.raises(RuntimeError):
    bt.images()


class Messages(dict):
  def __init__(self):
    super().__init__(deviceState=NS(started=False),
                     pandaStates=[NS(harnessStatus='notConnected', ignitionLine=False, ignitionCan=False, controlsAllowed=False,
                                     canState0=NS(totalRxCnt=0), canState1=NS(totalRxCnt=0), canState2=NS(totalRxCnt=0))])
    self.valid = dict.fromkeys(self, True)
    self.seen = dict.fromkeys(self, True)
    self.logMonoTime = dict.fromkeys(self, 10**9)


@pytest.mark.parametrize('field', ['harnessStatus', 'ignitionLine', 'ignitionCan', 'controlsAllowed'])
def test_active_vehicle_blocks_installation(field):
  sm = Messages()
  assert bt.disconnected(sm, 10**9) == (0, 0, 0)
  setattr(sm['pandaStates'][0], field, 'normal' if field == 'harnessStatus' else True)
  with pytest.raises(RuntimeError):
    bt.disconnected(sm, 10**9)


@pytest.mark.parametrize('reason', ['stale', 'future', 'invalid', 'missing', 'started'])
def test_unconfirmed_state_is_refused(reason):
  sm = Messages()
  if reason == 'stale':
    sm.logMonoTime['pandaStates'] = 0
  elif reason == 'future':
    sm.logMonoTime['deviceState'] = 3 * 10**9
  elif reason == 'invalid':
    sm.valid['deviceState'] = False
  elif reason == 'missing':
    sm['pandaStates'] = []
  else:
    sm['deviceState'].started = True
  with pytest.raises(RuntimeError):
    bt.disconnected(sm, 2 * 10**9)


def test_reject_can_activity(monkeypatch):
  from openpilot.cereal import messaging
  sm = Messages()
  sm.updated = sm.valid
  sm.logMonoTime = dict.fromkeys(sm, bt.time.monotonic_ns())
  def receive(_):
    sm['pandaStates'][0].canState2.totalRxCnt += 1
  sm.update = receive
  monkeypatch.setattr(bt, 'board', lambda: 0)
  monkeypatch.setattr(messaging, 'SubMaster', lambda _: sm)
  with pytest.raises(RuntimeError, match='CAN'):
    bt.guard(0)


def test_reject_mixed_slot(monkeypatch):
  stock = json.loads(bt.STOCK.read_text())
  monkeypatch.setattr(bt, 'matches', lambda slot, pair: pair[0]['hash_raw'] == stock[-2]['hash_raw'] and
                      pair[1]['hash_raw'] == bt.BT1['system'][1])
  with pytest.raises(RuntimeError):
    bt.previous(1, stock)


@pytest.mark.parametrize('active', [0, 1])
@pytest.mark.parametrize('failure', [None, 'download', 'flash', 'readback', 'reconnect'])
def test_switch_requires_both_files_and_readback(active, failure, monkeypatch, tmp_path):
  calls = []
  monkeypatch.setattr(bt, 'RELEASE', tmp_path / 'release')
  monkeypatch.setattr(bt, 'board', lambda: active)
  monkeypatch.setattr(bt, 'verify_layout', lambda *_: None)
  monkeypatch.setattr(bt, 'previous', lambda slot, parts: 'stock')
  monkeypatch.setattr(bt, 'matches', lambda slot, parts: slot == 1 - active and failure != 'readback')

  def download(p, log):
    calls.append('download:' + p['name'])
    return NS(stat=lambda: NS(st_size=p['compressed_size']), digest='bad' if failure == 'download' and p['sparse'] else p['compressed_hash'])

  def guard(slot):
    assert slot == active
    if failure == 'reconnect' and 'flash:system' in calls:
      raise RuntimeError

  def flash(slot, p, log):
    assert slot != active and calls[:2] == ['download:boot', 'download:system']
    calls.append('flash:' + p['name'])
    if failure == 'flash':
      raise RuntimeError

  monkeypatch.setattr(bt, 'guard', guard)
  monkeypatch.setattr(bt.agnos, 'download_to_cache', download)
  monkeypatch.setattr(bt.agnos, 'file_checksum', lambda obj: obj.digest)
  monkeypatch.setattr(bt.subprocess, 'run', lambda argv, **kw: calls.append(argv))
  monkeypatch.setattr(bt.agnos, 'clear_partition_hash', lambda slot, p: calls.append(('clear', slot)))
  monkeypatch.setattr(bt.agnos, 'extract_compressed_image', flash)
  monkeypatch.setattr(bt.agnos, 'swap', lambda _, slot, log: calls.append(('swap', slot)))
  if failure:
    with pytest.raises(RuntimeError):
      bt.switch('install')
    assert not any(c[0] == 'swap' for c in calls)
    if failure == 'download':
      assert calls == ['download:boot', 'download:system']
  else:
    bt.switch('install')
    assert calls[2:] == [['abctl', '--set_unbootable', str(1 - active)], 'flash:boot', ('clear', 1 - active),
                        'flash:system', ('swap', 1 - active)]


def test_verify_exact_image_length_ignoring_marker(tmp_path, monkeypatch):
  import hashlib
  path = tmp_path / 'system'
  monkeypatch.setattr(bt.agnos, 'get_partition_path', lambda slot, part: str(path))
  part = {'hash_raw': hashlib.sha256(b'image').hexdigest(), 'size': 5}
  path.write_bytes(b'image' + bytes(64))
  assert bt.matches(0, [part])
  path.write_bytes(b'imagX' + bytes(64))
  assert not bt.matches(0, [part])
  path.write_bytes(b'image')
  assert not bt.matches(0, [dict(part, size=6)])
