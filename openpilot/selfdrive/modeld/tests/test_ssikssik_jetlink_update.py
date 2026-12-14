import base64
import hashlib
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openpilot import jetlink_update as u
from jetlink.openpilot.provision import ProvisioningRun

OLD = "0.10.4-ssikssik-n16.4"
NEW = "0.10.4-ssikssik-0.6"


@pytest.fixture
def setup(tmp_path, monkeypatch):
  state = {u.USB_KEY: True, "IsOffroad": True, "IsOnroad": False}
  op = SimpleNamespace(get=state.get, model_root=lambda: tmp_path)
  client = Mock()
  client.name = "provision"
  monkeypatch.setattr(u, "TARGET", NEW)
  monkeypatch.setattr(u, "ATTEMPT", tmp_path / "attempt")
  monkeypatch.setattr(u.gadget, "pending_shutdown", lambda: None)
  monkeypatch.setattr(u, "download", lambda f, check, version, digest: f.write(b"x" * 70000))
  return state, op, client


@pytest.mark.parametrize("version", [None, OLD[:-1]+"2beta", NEW, OLD[:-1]+"10", "0.10.5-ssikssik-n16.1"])
def test_ignore_legacy_current_and_newer(setup, version):
  _, op, client = setup
  assert not u.update(op, client, {"ssikssik_update_v1": version}, lambda: False, Mock())
  assert not u.ATTEMPT.exists()


@pytest.mark.parametrize("key,value", [("IsOnroad", True), ("IsOnroad", None), ("IsOffroad", False), (u.USB_KEY, False)])
def test_offroad_only(setup, key, value):
  state, op, client = setup
  state[key] = value
  assert not u.update(op, client, {"ssikssik_update_v1": OLD}, lambda: False, Mock())
  assert not u.ATTEMPT.exists()


def test_digest_fails_closed(monkeypatch):
  response = io.BytesIO(b"corrupt")
  response.geturl = lambda: "https://github.com/"
  monkeypatch.setattr(u.urllib.request, "urlopen", lambda *a, **kw: response)
  monkeypatch.setattr(u, "SHA256", hashlib.sha256(b"valid").hexdigest())
  with pytest.raises(ValueError):
    u.download(io.BytesIO(), lambda: None, NEW, u.SHA256)


@pytest.mark.parametrize("cancel", [True, False])
def test_check_again_before_activation(setup, monkeypatch, cancel):
  state, op, client = setup
  commands = []
  def send(msg, seq, data, timeout):
    assert msg == u.P.Msg.HELLO_REQ
    assert set(data["client"]) == {"name", "nonce", "ssikssik_update"}
    assert data["client"]["name"] == "provision"
    commands.append(data["client"]["ssikssik_update"])
  def receive(*args):
    if cancel and commands[-1] == "data ":
      state["IsOnroad"] = True
    value = ["tls YQ==", "next", "next", "next", "verified", "queued"][len(commands)-1]
    return SimpleNamespace(payload=json.dumps({"ssikssik_update": value}).encode())
  client.t.send_json.side_effect = send
  client._expect.side_effect = receive
  relay = io.BytesIO()
  relay.sendall = Mock()
  relay.recv = Mock(return_value=b"reply")
  monkeypatch.setattr(u.socket, "create_connection", lambda *a, **kw: relay)
  args = (op, client, {"ssikssik_update_v1": OLD}, lambda: False, Mock())
  if cancel:
    with pytest.raises(InterruptedError):
      u.update(*args)
    assert commands[-1] == "data "
  else:
    assert u.update(*args)
    assert commands[-1] == "apply " + u.BRIDGE
    assert not u.update(*args)
  assert b"".join(base64.b64decode(s[5:]) for s in commands[2:4]) == b"x" * 70000


def test_two_automatic_hops_with_separate_hashes(setup, monkeypatch):
  _, op, client = setup
  download, transfer = Mock(), Mock()
  monkeypatch.setattr(u, "download", download)
  monkeypatch.setattr(u, "transfer", transfer)
  for current, wanted, sha in [(OLD, u.BRIDGE, u.BRIDGE_SHA256), (u.BRIDGE, NEW, u.SHA256)]:
    assert u.update(op, client, {"ssikssik_update_v1": current}, lambda: False, Mock())
    assert download.call_args.args[2:] == (wanted, sha)
    assert transfer.call_args.args[-1] == wanted
    assert not u.update(op, client, {"ssikssik_update_v1": current}, lambda: False, Mock())
  assert u.next_release(u.PREFIX + "5") == (NEW, u.SHA256)
  assert u.next_release(NEW) is None
  assert u.next_release(u.PREFIX + "10") is None
  monkeypatch.setattr(u, "TARGET", u.PREFIX + "10")
  assert u.next_release(u.PREFIX + "9") == (u.TARGET, u.SHA256)
  assert u.next_release(OLD) == (u.BRIDGE, u.BRIDGE_SHA256)


def test_restart_skips_engine_request():
  class Adapter:
    def update_server(self, *args):
      return True
  parts = Mock()
  parts.op = Adapter()
  parts.settings.mode.return_value = "usb"
  parts.settings.offroad.return_value = True
  worker = ProvisioningRun(parts)
  worker.loan = SimpleNamespace(cable=False)
  worker.hello = Mock(return_value={})
  assert not worker.provision()
  assert worker.restarting
  parts.models.adopt.assert_not_called()
