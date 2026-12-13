import asyncio
import importlib.util
from pathlib import Path
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.ssikssik.bluetooth.model import DEFAULT_MAPPING, atomic_json, config, read_json

MAC = '66:C0:0C:7B:6E:71'


def test_setup_while_driving_origin_mapping_and_no_http_command_endpoint(tmp_path, monkeypatch):
  spec = importlib.util.spec_from_file_location('bluetooth_feature_test', Path(__file__).parents[2] / 'server/features/bluetooth.py')
  feature = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(feature)
  monkeypatch.setattr(feature, 'RUNTIME', tmp_path)
  monkeypatch.setattr(feature, 'CONFIG_PATH', tmp_path / 'config.json')
  monkeypatch.setattr(feature, 'config', lambda: config(tmp_path / 'config.json'))
  second = '00:11:22:33:44:55'
  operations = []

  class Client:
    async def scan(self):
      operations.append('scan')

    async def start_pair(self, mac):
      operations.append(('pair', mac))

    async def device_action(self, mac, action):
      operations.append((action, mac))

    async def snapshot(self):
      return {'devices': [{'address': MAC, 'paired': True}, {'address': second, 'paired': True}]}

    async def close(self):
      pass

  monkeypatch.setattr(feature, 'Bluez', Client)
  monkeypatch.setattr(feature, 'obd_dongle', lambda: '')
  async def enabled():
    return True
  monkeypatch.setattr(feature, 'radio_enabled', enabled)

  async def run():
    app = web.Application()
    feature.register(app)
    async with TestClient(TestServer(app)) as client:
      result = await client.get('/api/bluetooth')
      assert result.status == 200
      assert (await result.json())['radioEnabled']
      payload = {'devices': {MAC: {'profile': 'yiser-j6', 'enabled': True, 'mapping': DEFAULT_MAPPING}}}
      # No reader heartbeat yet. A live reader, including during assisted driving, is required.
      assert (await client.post('/api/bluetooth/config', json=payload)).status == 409
      atomic_json(tmp_path / 'status.json', {'time': time.monotonic(), 'started': True, 'stationary': False})
      assert (await client.post('/api/bluetooth/config', json=payload, headers={'Origin': 'https://evil.example'})).status == 403
      assert (await client.post('/api/bluetooth/config', data='{}')).status == 415
      for op in ('scan', 'pair', 'connect', 'disconnect'):
        assert (await client.post('/api/bluetooth/' + op, json={'address': MAC})).status == 200
      assert operations == ['scan', ('pair', MAC), ('connect', MAC), ('disconnect', MAC)]
      assert (await client.post('/api/bluetooth/config', json=payload)).status == 200
      for channel in ('cruise', 'lane', 'blinker', 'attention'):
        assert not (tmp_path / f'{channel}.json').exists()
      second_device = {'profile': 'generic', 'enabled': False, 'mapping': {'key:115@double': 'carrotCruise'}}
      assert (await client.post('/api/bluetooth/device-config', json={'address': second, 'device': second_device})).status == 200
      assert feature.config()['devices'][MAC]['mapping'] == DEFAULT_MAPPING
      assert feature.config()['devices'][second]['mapping'] == second_device['mapping']
      # Saving one device cannot replace the other device's mapping.
      payload['devices'][MAC]['mapping'] = {'1@long': 'carrotCruise'}
      assert (await client.post('/api/bluetooth/device-config', json={'address': MAC, 'device': payload['devices'][MAC]})).status == 200
      assert feature.config()['devices'][second]['mapping'] == second_device['mapping']
      atomic_json(tmp_path / 'cruise.json', {'events': [{'address': MAC}, {'address': second}]})
      assert (await client.post('/api/bluetooth/learn', json={'address': MAC, 'enabled': True})).status == 200
      assert read_json(tmp_path / 'cruise.json')['events'] == [{'address': MAC}, {'address': second}]
      assert MAC in read_json(tmp_path / 'cancelled.json')
      assert (await client.post('/api/bluetooth/fire', json={'action': 'accelCruise'})).status == 404
      payload['devices'][MAC]['mapping'] = {'up': 'unrestrictedCommand'}
      assert (await client.post('/api/bluetooth/config', json=payload)).status == 400
      payload['devices'][MAC]['mapping'] = DEFAULT_MAPPING
      for heartbeat in ({'time': time.monotonic() - 3}, {'time': time.monotonic(), 'stopped': True}):
        atomic_json(tmp_path / 'status.json', {**heartbeat, 'stationary': True})
        assert (await client.post('/api/bluetooth/config', json=payload)).status == 409
        assert (await client.post('/api/bluetooth/scan', json={})).status == 409
      assert feature.config()['devices'][MAC]['mapping'] == {'1@long': 'carrotCruise'}
  asyncio.run(run())


def test_obd_dongle_pick_is_a_scanned_device_saved_by_address(tmp_path, monkeypatch):
  import sys
  import types
  spec = importlib.util.spec_from_file_location('bluetooth_feature_obd_test', Path(__file__).parents[2] / 'server/features/bluetooth.py')
  feature = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(feature)
  monkeypatch.setattr(feature, 'RUNTIME', tmp_path)
  monkeypatch.setattr(feature, 'CONFIG_PATH', tmp_path / 'config.json')
  monkeypatch.setattr(feature, 'config', lambda: config(tmp_path / 'config.json'))
  store = {}

  class Params:
    def get(self, key):
      return store.get(key)

    def put(self, key, value):
      store[key] = value

    def remove(self, key):
      store.pop(key, None)

  monkeypatch.setitem(sys.modules, 'openpilot.common.params', types.SimpleNamespace(Params=Params))

  removed = []

  class Client:
    async def snapshot(self):  # an unpaired BLE dongle: no pairing is needed to pick it
      return {'devices': [{'address': MAC, 'name': 'OBDII', 'paired': False}]}

    async def device_action(self, mac, action):
      removed.append((mac, action))

    async def close(self):
      pass

  monkeypatch.setattr(feature, 'Bluez', Client)

  async def enabled():
    return True
  monkeypatch.setattr(feature, 'radio_enabled', enabled)

  async def run():
    app = web.Application()
    feature.register(app)
    async with TestClient(TestServer(app)) as client:
      assert (await client.post('/api/bluetooth/obd-select', json={'address': MAC})).status == 409
      atomic_json(tmp_path / 'status.json', {'time': time.monotonic(), 'started': True, 'stationary': False})
      assert (await client.post('/api/bluetooth/obd-select', json={'address': '00:11:22:33:44:55'})).status == 400  # not scanned
      assert (await client.post('/api/bluetooth/obd-select', json={'address': 'bad'})).status == 400
      assert (await client.post('/api/bluetooth/obd-select', json={'address': MAC.lower()})).status == 200
      assert store == {'ObdBleAddress': MAC}
      assert (await (await client.get('/api/bluetooth')).json())['obd'] == {'address': MAC}
      assert (await client.post('/api/bluetooth/obd-forget', json={})).status == 200
      assert store == {} and (await (await client.get('/api/bluetooth')).json())['obd'] == {'address': ''}
      # Delete (forget) is the Wi-Fi style reset: BlueZ entry and the OBD2 pick both go.
      assert (await client.post('/api/bluetooth/obd-select', json={'address': MAC})).status == 200
      assert (await client.post('/api/bluetooth/forget', json={'address': MAC})).status == 200
      assert store == {} and removed == [(MAC, 'forget')]
  asyncio.run(run())


def test_c4_os_detection(tmp_path):
  from openpilot.selfdrive.ssikssik.bluetooth.support import c4_image_required
  for model, version, radio, daemon, expected in [
    ('comma mici', '20.8', False, False, True),
    ('comma mici', '20.8', True, False, True),
    ('comma mici', '20.8', True, True, False),
    ('comma tici', '20.8', False, False, False),
    ('comma mici', '19.8', False, False, False),
  ]:
    root = tmp_path / f'{model}-{version}-{radio}-{daemon}'
    dt = root / 'sys/firmware/devicetree/base'
    dt.mkdir(parents=True)
    (dt / 'model').write_bytes(model.encode() + b'\0')
    (root / 'VERSION').write_text(version + '\n')
    for present, path in [(radio, 'usr/comma/bluetooth-radio'), (daemon, 'usr/libexec/bluetooth/bluetoothd')]:
      if present:
        (root / path).parent.mkdir(parents=True)
        (root / path).touch()
    assert c4_image_required(root) is expected


def test_missing_image_and_radio_off_are_distinct(tmp_path, monkeypatch):
  spec = importlib.util.spec_from_file_location('bluetooth_feature_test', Path(__file__).parents[2] / 'server/features/bluetooth.py')
  feature = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(feature)
  monkeypatch.setattr(feature, 'RUNTIME', tmp_path)
  monkeypatch.setattr(feature, 'config', lambda: {})
  monkeypatch.setattr(feature, 'obd_dongle', lambda: '')
  calls = []

  async def disabled():
    calls.append('radio')
    return False

  monkeypatch.setattr(feature, 'radio_enabled', disabled)
  monkeypatch.setattr(feature, 'c4_image_required', lambda: True)
  monkeypatch.setattr(feature, 'bt2_status', lambda: 'waiting')

  async def run():
    app = web.Application()
    feature.register(app)
    app.cleanup_ctx.clear()  # keep the background monitor and updater out of the API test
    async with TestClient(TestServer(app)) as client:
      atomic_json(tmp_path / 'status.json', {'time': time.monotonic(), 'stationary': True})
      status = await (await client.get('/api/bluetooth')).json()
      assert status['imageRequired'] and not status['available'] and 'error' not in status
      assert status['bt2Status'] == 'waiting'
      monkeypatch.setattr(feature, 'bt2_status', lambda: 'ready')
      updated = await (await client.get('/api/bluetooth')).json()
      assert updated['bt2Status'] == 'ready' and not updated['radioEnabled']
      for op in ('radio', 'scan', 'pair', 'connect', 'obd-select', 'b1-register'):
        response = await client.post('/api/bluetooth/' + op, json={'enabled': True})
        assert response.status == 409 and 'OS' in await response.text()
      assert not calls
      monkeypatch.setattr(feature, 'c4_image_required', lambda: False)
      status = await (await client.get('/api/bluetooth')).json()
      assert calls == ['radio'] and not status['imageRequired'] and not status['radioEnabled']
      assert not status['available'] and 'error' not in status

  asyncio.run(run())


def test_pairing_agent_renews_only_after_bluez_restarts(monkeypatch):
  from unittest.mock import AsyncMock
  from openpilot.selfdrive.ssikssik.bluetooth import bluez
  client = bluez.Bluez()
  client.locate = AsyncMock(return_value='/org/bluez/hci0/dev_66_C0_0C_7B_6E_71')
  client.call = AsyncMock()
  client.router = AsyncMock()
  client.router.send_and_get_reply.side_effect = [(':1.2',), (':1.2',), (':1.3',)]
  monkeypatch.setattr(bluez, 'unwrap_msg', lambda msg: msg)

  async def run():
    for expected in (1, 1, 2):
      await client.start_pair(MAC)
      await client.pair_task
      assert client.pair['state'] == 'paired'
      assert sum(call.args[2] == 'RegisterAgent' for call in client.call.await_args_list) == expected

  asyncio.run(run())
