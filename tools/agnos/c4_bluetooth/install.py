"""콤마 4 블루투스 시험판을 설치하거나 복귀합니다. 인수가 없으면 이미지 구성만 확인합니다."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import time

from openpilot.common.repo_update import repo_lock
from openpilot.common.utils import atomic_write
from openpilot.selfdrive.ssikssik.bluetooth import support
from openpilot.system.hardware.tici import agnos

MANIFEST = Path(__file__).with_name('agnos-bt2.json')
MANIFEST_HASH = '86355acb1d654138735bcda8b56450b6d6bf3fb162e03507a398f663e1b62800'
STOCK = Path(agnos.__file__).with_name('agnos-stock-20.8.json')
RELEASE = Path('/etc/ssikssik-bluetooth-release')
VARIANT = '20.8-ssikssik-bt2'
BT1 = {'boot': (44640256, 'caedc5996d12d8dcbbbd9c24253f9b427d26634982c1ace1f570f22ba06fcd92'),
       'system': (2147483648, 'd479c8548729858ac1bdfeef157916e4bd71ed5b404b77fef69fbc679a890661')}


def require(ok, reason):
  if not ok:
    raise RuntimeError(reason)


def images():
  raw = MANIFEST.read_bytes()
  require(hashlib.sha256(raw).hexdigest() == MANIFEST_HASH, '이미지 목록의 체크섬이 다릅니다.')
  return json.loads(raw)


def board():
  model = Path('/sys/firmware/devicetree/base/model').read_bytes().rstrip(b'\0\n')
  require(model == b'comma mici' and Path('/VERSION').read_text().strip() == '20.8', '콤마 4 AGNOS 20.8 전용입니다.')
  current = subprocess.check_output(['abctl', '--boot_slot'], text=True, timeout=5).strip()
  require(current in ('_a', '_b'), '현재 부팅 슬롯을 확인할 수 없습니다.')
  return int(current == '_b')


def parked_snapshot(sm, now):
  for name in ('deviceState', 'pandaStates', 'peripheralState'):
    require(sm.valid[name] and sm.seen[name] and 0 <= now - sm.logMonoTime[name] < 2_000_000_000, f'{name} 최신 상태가 없습니다.')
  require(not sm['deviceState'].started and len(sm['pandaStates']), '주행 상태이거나 판다 정보가 없습니다.')
  snapshot = []
  for p in sm['pandaStates']:
    harness = str(p.harnessStatus)
    require(harness in ('notConnected', 'normal', 'flipped') and str(p.pandaType) != 'unknown', '차량 연결 상태를 확인할 수 없습니다.')
    require(not (p.ignitionLine or p.ignitionCan or p.controlsAllowed), '주차 후 시동과 주행보조를 꺼 주세요.')
    if harness != 'notConnected':
      from openpilot.system.hardware.power_monitoring import VBATT_PAUSE_CHARGING
      power = sm['peripheralState']
      require(str(power.pandaType) != 'unknown' and power.voltage >= 1000 * VBATT_PAUSE_CHARGING, '차량 전압이 낮거나 확인할 수 없습니다.')
    snapshot.append((harness, p.canState0.totalRxCnt, p.canState1.totalRxCnt, p.canState2.totalRxCnt))
  return tuple(snapshot)


def guard(active):
  from openpilot.cereal import messaging
  require(board() == active, '부팅 슬롯이 바뀌었습니다.')
  sm = messaging.SubMaster(['deviceState', 'pandaStates', 'peripheralState'])
  first = None
  end = time.monotonic() + 6.
  while time.monotonic() < end:
    sm.update(250)
    if not all(sm.seen.values()) or not sm.updated['pandaStates']:
      continue
    sample = parked_snapshot(sm, time.monotonic_ns())
    if first is None:
      first = sample, sm.logMonoTime['pandaStates']
    require(first[0] == sample, '차량 연결이 바뀌었거나 CAN 수신이 있습니다. 전장품이 꺼진 뒤 다시 시도하세요.')
    if sm.logMonoTime['pandaStates'] - first[1] >= 1_000_000_000:
      params = Path('/data/params/d')
      require(all((params / k).read_bytes() == v for k, v in [('IsOffroad', b'1'), ('IsOnroad', b'0'), ('IsEngaged', b'0')]),
              '시동과 주행보조가 꺼진 상태를 확인할 수 없습니다.')
      for key in ('DoShutdown', 'DoReboot', 'DoUninstall', 'ForcePowerDown'):
        require(not (params / key).exists() or (params / key).read_bytes() == b'0', '종료 또는 재시작이 예정돼 있습니다.')
      return sample
  raise RuntimeError('최근 판다 상태를 충분히 확인하지 못했습니다.')


def matches(slot, parts):
  # The running system partition may only be opened read-only. Ignore the OTA marker.
  for part in parts:
    digest = hashlib.sha256()
    remaining = part['size']
    with open(agnos.get_partition_path(slot, part), 'rb') as f:
      while remaining:
        chunk = f.read(min(remaining, 1024 * 1024))
        if not chunk:
          return False
        digest.update(chunk)
        remaining -= len(chunk)
    if digest.hexdigest() != part['hash_raw']:
      return False
  return True


def verify_layout(active, stock, parts):
  # Check both sides and sysfs before any writes. Never update the bootloader or radio firmware.
  require([p['name'] for p in stock] == ['xbl', 'xbl_config', 'abl', 'aop', 'devcfg', 'boot', 'system'], '공식 파티션 구성이 다릅니다.')
  mounted = {line.split()[2] for line in Path('/proc/self/mountinfo').read_text().splitlines()}
  seen = set()
  for slot in (active, 1 - active):
    for part in [*stock[:-2], *parts]:
      dev = Path(agnos.get_partition_path(slot, part))
      label = part['name'] + agnos.slot_number_to_suffix(slot)
      require(dev.is_block_device() and dev.stat().st_rdev not in seen, f'{label} 장치 중복 또는 누락')
      number = dev.stat().st_rdev
      seen.add(number)
      if slot != active:
        require(f'{os.major(number)}:{os.minor(number)}' not in mounted, f'{label} 사용 중')
      sysfs = Path('/sys/class/block') / dev.resolve().name
      require('PARTNAME=' + label in (sysfs / 'uevent').read_text().splitlines(), f'{label} 대상 불일치')
      require(int((sysfs / 'size').read_text()) * 512 >= part['size'] + (0 if part['full_check'] else 64), f'{label} 공간 부족')
    require(matches(slot, stock[:-2]), '두 슬롯의 부트로더가 공식 20.8과 일치해야 합니다. 부트로더는 변경하지 않습니다.')


def previous(slot, stock):
  original = stock[-2:]
  bt1 = [dict(part, size=BT1[part['name']][0], hash_raw=BT1[part['name']][1]) for part in original]
  for name, pair in (('공식 20.8', original), ('20.8-ssikssik-bt1', bt1)):
    if matches(slot, pair):
      return name
  raise RuntimeError('복귀할 공식 20.8 또는 bt1 이미지 쌍을 확인할 수 없습니다.')


def mark(value):
  with atomic_write(str(support.BT2_MARKER), overwrite=True) as f:
    f.write(value + '\n')
    f.flush()
    os.fsync(f.fileno())
  directory = os.open(support.BT2_MARKER.parent, os.O_RDONLY)
  try:
    os.fsync(directory)
  finally:
    os.close(directory)


def switch(mode):
  if mode == 'auto':
    if support.bt2_status() != 'waiting':
      return
    mode = 'install'
  require(mode in ('check', 'install', 'rollback'), '지원하지 않는 작업입니다.')
  active = board()
  target = 1 - active
  stock = json.loads(STOCK.read_bytes())
  parts = images()
  running = RELEASE.is_file() and f'VARIANT={VARIANT}' in RELEASE.read_text().splitlines()
  print(f"현재 슬롯 {agnos.slot_number_to_suffix(active)} / 대상 슬롯 {agnos.slot_number_to_suffix(target)}", flush=True)
  first = guard(active) if mode != 'check' else None

  def recheck():
    # Compare cumulative counters across long downloads and writes, not only within each sample.
    require(guard(active) == first, '설치 중 차량 연결이 바뀌었거나 CAN을 수신했습니다. 다시 확인하세요.')

  if running:
    require(matches(active, parts), '현재 bt2 이미지 검증 실패')
    if mode != 'rollback':
      print('현재 bt2 사용 중')
      return
  verify_layout(active, stock, parts)
  require(mode != 'rollback' or running, 'bt2에서만 이전 슬롯으로 복귀할 수 있습니다.')
  source = previous(target if running else active, stock)
  print(f'복귀 이미지 검증 완료 — {source}')
  if mode == 'check':
    print('bt2 설치 가능한 이미지 구성입니다.')
    return

  recheck()
  if mode == 'install' and not matches(target, parts):
    # Download both files and verify their pinned hashes before touching the inactive slot.
    for part in parts:
      cached = agnos.download_to_cache(part, logging)
      require(cached and cached.stat().st_size == part['compressed_size'] and agnos.file_checksum(cached) == part['compressed_hash'],
              '다운로드 검증 실패')
    recheck()
    subprocess.run(['abctl', '--set_unbootable', str(target)], check=True, timeout=10)
    for part in parts:
      recheck()
      if not part['full_check']:
        agnos.clear_partition_hash(target, part)
      # No intermediate OTA success marker. Only the full readback below authorizes a switch.
      agnos.extract_compressed_image(target, part, logging)
    print('기록 확인 중', flush=True)
    require(matches(target, parts), '기록한 슬롯의 전체 내용이 이미지와 다릅니다.')
  elif mode == 'rollback':
    require(previous(target, stock) == source, '이전 슬롯이 바뀌었습니다.')
  recheck()
  require(agnos.manifest_digest(MANIFEST) == MANIFEST_HASH, '설치 중 이미지 목록이 바뀌었습니다.')

  def activate_check():
    recheck()
    # Persist the hold before abctl. A failed boot must not cause an automatic reflash loop.
    mark('rollback' if mode == 'rollback' else 'switching')

  agnos.swap(str(MANIFEST), target, logging, before_activate=activate_check)
  if mode == 'install':
    mark('ready ' + support.boot_id())
  print('설치 완료. 다음 재부팅 때 적용됩니다.')


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  args = parser.add_mutually_exclusive_group()
  args.add_argument('--auto', dest='mode', action='store_const', const='auto', help=argparse.SUPPRESS)
  args.add_argument('--install', dest='mode', action='store_const', const='install', help='비활성 슬롯의 기존 OS를 bt2로 교체하고 다음 부팅에 사용')
  args.add_argument('--rollback', dest='mode', action='store_const', const='rollback', help='검증된 이전 슬롯으로 복귀')
  parser.set_defaults(mode='check')
  mode = parser.parse_args().mode
  logging.basicConfig(level=logging.INFO)
  try:
    with repo_lock(), agnos.acquire_update_lock():
      switch(mode)
  except (OSError, RuntimeError, subprocess.SubprocessError) as e:
    if mode == 'auto':
      logging.warning('bt2 자동 설치 보류 — %s', e)
      return
    parser.exit(1, f'작업 중단 — {e}\n')


if __name__ == '__main__':
  main()
