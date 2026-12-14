import base64
import hashlib
from unittest.mock import patch

import pytest

import ssikssik_update as receiver


@pytest.fixture
def root(tmp_path, monkeypatch):
  monkeypatch.setattr(receiver, "ROOT", tmp_path)
  (tmp_path / "current/bin").mkdir(parents=True)
  (tmp_path / "current/VERSION").write_text(receiver.BRIDGE)
  (tmp_path / "current/bin/usb-install.sh").write_text(f"version={receiver.PREFIX}3\nsha256={'0'*64}\n")
  monkeypatch.setattr(receiver.signal, "signal", lambda *args: None)
  return tmp_path


@pytest.mark.parametrize("reason", ["valid", "corrupt", "cancel", "older", "unknown", "untrusted", "oversized"])
def test_receiver(root, reason, monkeypatch):
  version = receiver.PREFIX + ("3" if reason == "older" else "5")
  digest = hashlib.sha256(b"test").hexdigest()
  packets = ["start " + version, "data " + base64.b64encode(b"bad" if reason == "corrupt" else b"test").decode(),
             "data ", "cancel" if reason == "cancel" else "apply " + version]
  if reason == "oversized":
    monkeypatch.setattr(receiver, "MAX_BYTES", 3)
  with patch("builtins.input", side_effect=packets), patch.object(receiver, "queue") as queue, \
       patch.object(receiver, "trusted_release", return_value=("different" if reason == "unknown" else version, digest)) as verify:
    if reason == "untrusted":
      verify.side_effect = receiver.ssl.SSLError()
    if reason == "valid":
      receiver.main()
      queue.assert_called_once()
      folder = queue.call_args.args[0]
      assert (folder / "install.sh").read_text() == f"version={version}\nsha256={digest}\n"
      assert next(folder.glob("*.tar.gz")).read_bytes() == b"test"
    else:
      with pytest.raises((ValueError, receiver.ssl.SSLError)):
        receiver.main()
      queue.assert_not_called()
      assert not list(root.glob(".usb-update-*"))

def test_version_order():
  assert receiver.revision(receiver.BRIDGE) < receiver.revision(receiver.PREFIX + "5")
  assert receiver.revision(receiver.PREFIX + "10") > receiver.revision(receiver.PREFIX + "9")
  for invalid in ("0.10.4-ssikssik-n16.6", receiver.PREFIX + "05", receiver.PREFIX + "4", receiver.PREFIX + "6/"):
    with pytest.raises(ValueError):
      receiver.revision(invalid)
