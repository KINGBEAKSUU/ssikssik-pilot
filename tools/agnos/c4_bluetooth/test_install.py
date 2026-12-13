import json
from types import SimpleNamespace as NS

import pytest

from tools.agnos.c4_bluetooth import install as bt


@pytest.fixture(autouse=True)
def isolated_marker(tmp_path, monkeypatch):
  monkeypatch.setattr(bt.support, 'BT2_MARKER', tmp_path / 'migration')
  monkeypatch.setattr(bt.support, 'boot_id', lambda: 'boot-1')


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
                     peripheralState=NS(pandaType='cuatro', voltage=12300),
                     pandaStates=[NS(pandaType='cuatro', harnessStatus='notConnected', ignitionLine=False, ignitionCan=False, controlsAllowed=False,
                                     canState0=NS(totalRxCnt=0), canState1=NS(totalRxCnt=0), canState2=NS(totalRxCnt=0))])
    self.valid = dict.fromkeys(self, True)
    self.seen = dict.fromkeys(self, True)
    self.logMonoTime = dict.fromkeys(self, 10**9)


@pytest.mark.parametrize('field', ['harnessStatus', 'ignitionLine', 'ignitionCan', 'controlsAllowed'])
def test_active_vehicle_blocks_installation(field):
  sm = Messages()
  assert bt.parked_snapshot(sm, 10**9) == (('notConnected', 0, 0, 0),)
  setattr(sm['pandaStates'][0], field, 'invalid' if field == 'harnessStatus' else True)
  with pytest.raises(RuntimeError):
    bt.parked_snapshot(sm, 10**9)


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
    bt.parked_snapshot(sm, 2 * 10**9)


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
@pytest.mark.parametrize('failure', [None, 'download', 'flash', 'readback', 'reconnect', 'silent_wake', 'ignition_on', 'voltage_drop'])
def test_switch_requires_both_files_and_readback(active, failure, monkeypatch, tmp_path):
  calls = []
  monkeypatch.setattr(bt, 'RELEASE', tmp_path / 'release')
  monkeypatch.setattr(bt, 'board', lambda: active)
  monkeypatch.setattr(bt, 'verify_layout', lambda *_: None)
  monkeypatch.setattr(bt, 'previous', lambda slot, parts: 'stock')
  monkeypatch.setattr(bt, 'matches', lambda slot, parts: 'flash:system' in calls and slot == 1 - active and failure != 'readback')

  def download(p, log):
    calls.append('download:' + p['name'])
    return NS(stat=lambda: NS(st_size=p['compressed_size']), digest='bad' if failure == 'download' and p['sparse'] else p['compressed_hash'])

  def guard(slot):
    assert slot == active
    sm = Messages()
    p = sm['pandaStates'][0]
    p.harnessStatus = 'normal'
    if 'flash:system' in calls:
      if failure == 'reconnect':
        p.harnessStatus = 'notConnected'
      elif failure == 'silent_wake':
        p.canState0.totalRxCnt += 1
      elif failure == 'ignition_on':
        p.ignitionCan = True
      elif failure == 'voltage_drop':
        sm['peripheralState'].voltage = 11000
    return bt.parked_snapshot(sm, 10**9)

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
  monkeypatch.setattr(bt.agnos, 'swap', lambda _, slot, log, before_activate: calls.append(('swap', slot)))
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


@pytest.mark.parametrize('harness', ['normal', 'flipped'])
def test_parked_car_accepts_both_harness_orientations(harness):
  from openpilot.cereal import messaging
  sm = Messages()
  for name in sm:
    msg = messaging.new_message(name, 1, valid=True) if name == 'pandaStates' else messaging.new_message(name, valid=True)
    sm[name] = getattr(msg, name)
  sm['peripheralState'].pandaType = 'cuatro'
  sm['peripheralState'].voltage = 12320
  p = sm['pandaStates'][0]
  p.pandaType = 'cuatro'
  p.harnessStatus = harness
  p.canState0.totalRxCnt = 10451
  assert bt.parked_snapshot(sm, 10**9) == ((harness, 10451, 0, 0),)


@pytest.mark.parametrize('reason', ['power', 'missing_voltage', 'unknown', 'invalid', 'stale', 'can', 'line', 'controls', 'started'])
def test_connected_vehicle_interlocks(reason):
  sm = Messages()
  p = sm['pandaStates'][0]
  p.harnessStatus = 'normal'
  if reason == 'power':
    sm['peripheralState'].voltage = 11799
  elif reason == 'missing_voltage':
    sm['peripheralState'].voltage = 0
  elif reason == 'unknown':
    p.pandaType = 'unknown'
  elif reason == 'invalid':
    sm.valid['peripheralState'] = False
  elif reason == 'stale':
    sm.logMonoTime['peripheralState'] = 0
  elif reason == 'can':
    p.ignitionCan = True
  elif reason == 'line':
    p.ignitionLine = True
  elif reason == 'controls':
    p.controlsAllowed = True
  else:
    sm['deviceState'].started = True
  with pytest.raises(RuntimeError):
    bt.parked_snapshot(sm, 2 * 10**9)


def test_activation_retry_rechecks_vehicle(monkeypatch, tmp_path):
  attempts = []
  sm = Messages()
  sm['pandaStates'][0].harnessStatus = 'flipped'
  manifest = tmp_path / 'manifest'
  manifest.write_text('[]')

  def first_attempt(cmd, **kwargs):
    attempts.append(cmd)
    sm['pandaStates'][0].ignitionLine = True
    return 'activation unsuccessful'

  monkeypatch.setattr(bt.agnos, 'SWAP_RETRY_DELAY', 0)
  monkeypatch.setattr(bt.subprocess, 'check_output', first_attempt)
  with pytest.raises(RuntimeError, match='시동'):
    bt.agnos.swap(str(manifest), 1, bt.logging, before_activate=lambda: bt.parked_snapshot(sm, 10**9))
  assert attempts == [['abctl', '--set_active', '1']]


def test_rollback_stays_blocked_if_vehicle_wakes_during_hashing(tmp_path, monkeypatch):
  release = tmp_path / 'release'
  release.write_text('VARIANT=' + bt.VARIANT + '\n')
  monkeypatch.setattr(bt, 'RELEASE', release)
  monkeypatch.setattr(bt, 'board', lambda: 1)
  monkeypatch.setattr(bt, 'verify_layout', lambda *_: None)
  monkeypatch.setattr(bt, 'previous', lambda *_: 'stock')
  monkeypatch.setattr(bt, 'matches', lambda *_: True)
  samples = iter([100, 100, 101])
  monkeypatch.setattr(bt, 'guard', lambda slot: (('normal', next(samples), 0, 0),))
  monkeypatch.setattr(bt.agnos, 'swap', lambda *args, **kwargs: pytest.fail('unexpected swap'))
  with pytest.raises(RuntimeError, match='CAN'):
    bt.switch('rollback')


@pytest.mark.parametrize('pending', [None, 'DoReboot', 'DoShutdown', 'ForcePowerDown', 'DoUninstall'])
def test_parked_guard_accepts_quiet_samples_but_not_pending_power_change(monkeypatch, tmp_path, pending):
  from openpilot.cereal import messaging
  sm = Messages()
  sm.updated = sm.valid
  sm['pandaStates'][0].harnessStatus = 'normal'
  for name, value in [('IsOffroad', b'1'), ('IsOnroad', b'0'), ('IsEngaged', b'0')]:
    (tmp_path / name).write_bytes(value)
  if pending:
    (tmp_path / pending).write_bytes(b'1')

  def receive(_):
    sm.logMonoTime = dict.fromkeys(sm, sm.logMonoTime['pandaStates'] + 500_000_000)

  sm.update = receive
  monkeypatch.setattr(bt, 'board', lambda: 1)
  monkeypatch.setattr(bt, 'Path', lambda name: tmp_path if name == '/data/params/d' else pytest.fail(name))
  monkeypatch.setattr(messaging, 'SubMaster', lambda _: sm)
  monkeypatch.setattr(bt.time, 'monotonic_ns', lambda: sm.logMonoTime['pandaStates'])
  if pending:
    with pytest.raises(RuntimeError, match='종료'):
      bt.guard(1)
  else:
    assert bt.guard(1) == (('normal', 0, 0, 0),)


@pytest.mark.parametrize(('variant', 'expected'), [('20.8', 'waiting'), ('20.8-ssikssik-bt1', 'waiting'),
                                                  ('20.8-ssikssik-bt2', None), ('20.8-other', None), (None, None)])
def test_migration_eligible_images(variant, expected, monkeypatch):
  monkeypatch.setattr(bt.support, 'c4_variant', lambda: variant)
  assert bt.support.bt2_status() == expected


def test_auto_existing_pair_activate_once_and_hold_on_fallback(monkeypatch, tmp_path):
  monkeypatch.setattr(bt.support, 'c4_variant', lambda: '20.8')
  monkeypatch.setattr(bt, 'RELEASE', tmp_path / 'release')
  monkeypatch.setattr(bt, 'board', lambda: 0)
  monkeypatch.setattr(bt, 'guard', lambda _: (('normal', 101, 30, 7),))
  monkeypatch.setattr(bt, 'verify_layout', lambda *_: None)
  monkeypatch.setattr(bt, 'previous', lambda *_: 'stock')
  monkeypatch.setattr(bt, 'matches', lambda slot, parts: slot == 1)
  monkeypatch.setattr(bt.agnos, 'download_to_cache', lambda *_: pytest.fail('unnecessary download'))
  monkeypatch.setattr(bt.agnos, 'clear_partition_hash', lambda *_: None)
  calls = []

  def activate(cmd, **kw):
    assert bt.support.BT2_MARKER.read_text().strip() == 'switching'
    calls.append(cmd)
    return 'setting lun as boot lun'

  monkeypatch.setattr(bt.subprocess, 'check_output', activate)
  monkeypatch.setattr(bt.subprocess, 'run', lambda *_args, **_kw: pytest.fail('unexpected command'))
  bt.switch('auto')
  assert bt.support.bt2_status() == 'ready'
  bt.switch('auto')
  monkeypatch.setattr(bt.support, 'boot_id', lambda: 'boot-2')
  assert bt.support.bt2_status() == 'paused'
  bt.switch('auto')
  assert calls == [['abctl', '--set_active', '1']]


@pytest.mark.parametrize('mode', ['rollback', 'switching', 'bad-status'])
def test_migration_does_not_repeat_after_rollback_or_interruption(mode, monkeypatch):
  monkeypatch.setattr(bt.support, 'c4_variant', lambda: '20.8-ssikssik-bt1')
  bt.mark(mode)
  monkeypatch.setattr(bt, 'board', lambda: pytest.fail('must not start migration'))
  bt.switch('auto')
  assert bt.support.bt2_status() == 'paused'


def test_only_eligible_boards_schedule_migration_offroad(monkeypatch):
  from openpilot.system.manager import process_config as config
  status = ['waiting']
  monkeypatch.setattr(config, 'bt2_status', lambda: status[0])
  monkeypatch.setattr(config, 'TICI', False)
  assert not config.BluetoothOSUpdate().enabled
  monkeypatch.setattr(config, 'TICI', True)
  now = [10.]
  monkeypatch.setattr(config, 'time', NS(monotonic=lambda: now[0]))
  job = config.BluetoothOSUpdate()
  assert job.enabled and job.cmdline[-1] == '--auto'
  assert not job.pending(True, None, None)
  assert not job.pending(False, None, None)
  now[0] += 15
  assert job.pending(False, None, None)
  assert not job.pending(False, None, None)
  now[0] += 120
  assert job.pending(False, None, None)
  job.proc = object()
  assert job.pending(False, None, None)
  assert not job.pending(True, None, None)
  job.proc = None
  status[0] = 'ready'
  assert not job.pending(False, None, None)
  now[0] += 15
  assert not job.pending(False, None, None)
  assert not job.enabled and not config.BluetoothOSUpdate().enabled


@pytest.mark.parametrize('variant', ['20.8', '20.8-ssikssik-bt1', '20.8-ssikssik-bt2'])
def test_same_version_images_are_distinguished(tmp_path, variant):
  dt = tmp_path / 'sys/firmware/devicetree/base'
  dt.mkdir(parents=True)
  (dt / 'model').write_bytes(b'comma mici\0')
  (tmp_path / 'VERSION').write_text('20.8\n')
  if variant != '20.8':
    (tmp_path / 'etc').mkdir()
    (tmp_path / 'etc/ssikssik-bluetooth-release').write_text(f'VARIANT={variant}\nDEVICE=mici\n')
  assert bt.support.c4_variant(tmp_path) == variant
