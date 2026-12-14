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


def test_only_a_new_usb_hello_confirms_installation(setup, monkeypatch):
  _, op, client = setup
  monkeypatch.setattr(u, "transfer", Mock())
  previous = u.PREFIX + "5"
  assert u.server_status(op) == {"state": "unknown", "target": NEW}
  u.observe_version(op, previous)
  assert u.server_status(op)["state"] == "pending"
  assert u.update(op, client, {"ssikssik_update_v1": previous}, lambda: False, Mock())
  pending = u.server_status(op)
  assert pending["version"] == previous and pending["state"] == "confirming"
  # A new provisioning process after the host restart reads the same record.
  fresh = SimpleNamespace(model_root=op.model_root)
  for _ in range(2):
    u.observe_version(fresh, NEW)
    result = u.server_status(fresh)
    assert result["version"] == NEW and result["state"] == "updated" and result["checked"] > 0
  u.observe_version(fresh, previous)
  assert u.server_status(fresh)["state"] == "pending"


@pytest.mark.parametrize("version, state", [(None, "unknown"), ([], "unknown"), ("10.6", "unknown"), (NEW, "installed"),
                                           (OLD, "pending"), (u.BRIDGE, "pending"), (u.PREFIX + "10", "newer"),
                                           ("0.10.4-ssikssik-n16.3", "unsupported")])
def test_version_from_usb_provisioning_only(setup, version, state):
  from openpilot.jetlink_adapter import _adapter_class

  _, op, client = setup
  adapter = _adapter_class()()
  adapter.model_root = op.model_root
  worker = ProvisioningRun(Mock(op=adapter))
  worker.client = client
  worker.loan = Mock(cable=True)
  worker.parts.models.heard.side_effect = lambda hello, sent: hello
  client.hello.return_value = {"runtime_version": NEW, "ssikssik_update_v1": version}
  worker.hello()
  assert u.server_status(op)["state"] == "unknown"
  worker.loan.cable = False
  worker.hello()
  assert u.server_status(op)["state"] == state
  assert worker.loan.note_server.call_count == 2


def test_transfer_failure_is_not_installation(setup, monkeypatch):
  _, op, client = setup
  previous = u.PREFIX + "5"
  u.observe_version(op, previous)
  monkeypatch.setattr(u, "transfer", Mock(side_effect=ValueError("host refused")))
  with pytest.raises(ValueError, match="host refused"):
    u.update(op, client, {"ssikssik_update_v1": previous}, lambda: False, Mock())
  assert u.server_status(op)["state"] == "pending"
  u.observe_version(op, NEW)
  assert u.server_status(op)["state"] == "installed"
  u._version_path(op).write_bytes(b"\xff")
  assert u.server_status(op)["state"] == "unknown"
