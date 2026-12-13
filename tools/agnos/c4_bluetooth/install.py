"""콤마 4 블루투스 시험판을 수동으로 설치하거나 복귀합니다. 인수가 없으면 이미지 구성만 확인합니다."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import time

from openpilot.system.hardware.tici import agnos

MANIFEST = Path(__file__).with_name('agnos-bt2.json')
MANIFEST_HASH = '86355acb1d654138735bcda8b56450b6d6bf3fb162e03507a398f663e1b62800'
STOCK = Path(agnos.__file__).with_name('agnos.json')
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


def disconnected(sm, now):
  for name in ('deviceState', 'pandaStates'):
    require(sm.valid[name] and sm.seen[name] and 0 <= now - sm.logMonoTime[name] < 2_000_000_000, f'{name} 최신 상태가 없습니다.')
  require(not sm['deviceState'].started and len(sm['pandaStates']), '주행 상태이거나 판다 정보가 없습니다.')
  counters = []
  for p in sm['pandaStates']:
    require(str(p.harnessStatus) == 'notConnected' and not (p.ignitionLine or p.ignitionCan or p.controlsAllowed),
            '차량 하네스를 분리하고 별도 전원을 연결하세요.')
    counters.extend((p.canState0.totalRxCnt, p.canState1.totalRxCnt, p.canState2.totalRxCnt))
  return tuple(counters)


def guard(active):
  from openpilot.cereal import messaging
  require(board() == active, '부팅 슬롯이 바뀌었습니다.')
  sm = messaging.SubMaster(['deviceState', 'pandaStates'])
  first = None
  end = time.monotonic() + 6.
  while time.monotonic() < end:
    sm.update(250)
    if not sm.seen['deviceState'] or not sm.updated['pandaStates']:
      continue
    counters = disconnected(sm, time.monotonic_ns())
    if first is None:
      first = counters, sm.logMonoTime['pandaStates']
    require(first[0] == counters, 'CAN 수신이 감지되었습니다.')
    if sm.logMonoTime['pandaStates'] - first[1] >= 1_000_000_000:
      params = Path('/data/params/d')
      require(all((params / k).read_bytes() == v for k, v in [('IsOffroad', b'1'), ('IsOnroad', b'0'), ('IsEngaged', b'0')]),
              '시동과 주행보조가 꺼진 상태를 확인할 수 없습니다.')
      return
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


def switch(mode):
  active = board()
  target = 1 - active
  stock = json.loads(STOCK.read_bytes())
  parts = images()
  running = RELEASE.is_file() and f'VARIANT={VARIANT}' in RELEASE.read_text().splitlines()
  print(f"현재 슬롯 {agnos.slot_number_to_suffix(active)} / 대상 슬롯 {agnos.slot_number_to_suffix(target)}", flush=True)
  verify_layout(active, stock, parts)
  if running:
    require(matches(active, parts), '현재 bt2 이미지 검증 실패')
    if mode == 'install':
      print('이미 bt2가 설치되어 있습니다.')
      return
  require(mode != 'rollback' or running, 'bt2에서만 이전 슬롯으로 복귀할 수 있습니다.')
  source = previous(target if running else active, stock)
  print(f'복귀 이미지 검증 완료 — {source}')
  if mode == 'check':
    print('현재 bt2 사용 중' if running else 'bt2 설치 가능한 이미지 구성입니다.')
    return

  guard(active)
  if mode == 'install':
    # Download both files and verify their pinned hashes before touching the inactive slot.
    for part in parts:
      cached = agnos.download_to_cache(part, logging)
      require(cached and cached.stat().st_size == part['compressed_size'] and agnos.file_checksum(cached) == part['compressed_hash'],
              '다운로드 검증 실패')
    guard(active)
    subprocess.run(['abctl', '--set_unbootable', str(target)], check=True, timeout=10)
    for part in parts:
      guard(active)
      if not part['full_check']:
        agnos.clear_partition_hash(target, part)
      # No intermediate OTA success marker. Only the full readback below authorizes a switch.
      agnos.extract_compressed_image(target, part, logging)
    require(matches(target, parts), '기록한 슬롯의 전체 내용이 이미지와 다릅니다.')
  else:
    require(previous(target, stock) == source, '이전 슬롯이 바뀌었습니다.')
  guard(active)
  require(agnos.manifest_digest(MANIFEST) == MANIFEST_HASH, '설치 중 이미지 목록이 바뀌었습니다.')
  agnos.swap(str(MANIFEST), target, logging)
  print('슬롯 전환 완료. 별도 전원을 유지한 채 콤마 메뉴에서 재부팅하세요.')


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  args = parser.add_mutually_exclusive_group()
  args.add_argument('--install', dest='mode', action='store_const', const='install', help='비활성 슬롯의 기존 OS를 bt2로 교체하고 다음 부팅에 사용')
  args.add_argument('--rollback', dest='mode', action='store_const', const='rollback', help='검증된 이전 슬롯으로 복귀')
  parser.set_defaults(mode='check')
  mode = parser.parse_args().mode
  logging.basicConfig(level=logging.INFO)
  try:
    with agnos.acquire_update_lock():
      switch(mode)
  except (OSError, RuntimeError, subprocess.SubprocessError) as e:
    parser.exit(1, f'작업 중단 — {e}\n')


if __name__ == '__main__':
  main()
