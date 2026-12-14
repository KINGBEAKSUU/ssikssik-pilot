"""Parked USB updates and their read-only status for the web model selector."""
import base64
import hashlib
import json
import re
import socket
import tempfile
import time
import urllib.request
from pathlib import Path

from jetlink import protocol as P
from jetlink.comma import gadget
from openpilot.jetlink_adapter import USB_KEY

# n16.4 authenticates only n16.* releases. Keep its bridge immutable.
LEGACY = "0.10.4-ssikssik-n16.4"
BRIDGE = "0.10.4-ssikssik-n16.5"
BRIDGE_SHA256 = "ea72ded63bacb266cb8d4880cdb390f7c7017b919280c0af7d4bc55cadcdc220"
PREFIX = "0.10.4-ssikssik-0."
TARGET = PREFIX + "6"
SHA256 = "6df7d401e27145b9ae7270103788ccfb4158ea9cd438f0ab1ecf873772c55eb4"
HOST = "raw.githubusercontent.com"
ATTEMPT = Path("/dev/shm/ssikssik-jetlink-upgrade")
BLOCK = 64 << 10


def permitted(op, stopped):
  return (not stopped() and op.get(USB_KEY) is True and op.get("IsOffroad") is True
          and op.get("IsOnroad") is False and gadget.pending_shutdown() is None)


def next_release(current):
  if current == LEGACY:
    return BRIDGE, BRIDGE_SHA256
  if current == BRIDGE:
    return TARGET, SHA256
  if isinstance(current, str) and re.fullmatch(re.escape(PREFIX) + r"[1-9][0-9]{0,5}", current):
    if 5 <= int(current[len(PREFIX):]) < int(TARGET[len(PREFIX):]):
      return TARGET, SHA256
  return None


def _version_path(op):
  return Path(op.model_root()) / "jetlink" / "server-version.json"


def _read_version(op):
  try:
    return gadget.read_record(_version_path(op)) or {}
  except ValueError:
    return {}


def _save_version(op, record):
  try:
    gadget.write_record(_version_path(op), record)
  except OSError:
    # Display-only bookkeeping must never interrupt a transfer or its restart.
    gadget.log.warning("jetlink: could not save the server version")


def _known_version(value):
  return isinstance(value, str) and re.fullmatch(r"0\.10\.4-ssikssik-(?:n16\.|0\.)[1-9][0-9]{0,5}", value) is not None


def observe_version(op, version):
  """Only a real provisioning HELLO can confirm an installation, including after a reboot."""
  old = _read_version(op)
  version = version if _known_version(version) else None
  automatic = bool(version and (old.get("queued") == version or
                                (old.get("version") == version and old.get("automatic") is True)))
  _save_version(op, {"version": version, "checked": int(time.time()), "automatic": automatic})


def server_status(op):
  """Read the last USB report even while modeld owns the link. Never probe the host."""
  record = _read_version(op)
  version = record.get("version")
  checked = record.get("checked")
  if not _known_version(version) or type(checked) is not int or not 0 < checked < 10**11:
    return {"state": "unknown", "target": TARGET}
  if version == TARGET:
    state = "updated" if record.get("automatic") is True else "installed"
  elif release := next_release(version):
    state = "confirming" if record.get("queued") == release[0] else "pending"
  elif version.startswith(PREFIX) and int(version[len(PREFIX):]) > int(TARGET[len(PREFIX):]):
    state = "newer"
  else:
    state = "unsupported"
  return {"version": version, "checked": checked, "target": TARGET, "state": state}


def download(dest, check, version, digest):
  url = f"https://github.com/ssikssik/ssikssik-jetson/releases/download/v{version}/jetlink-server-{version}-linux-aarch64.tar.gz"
  sha = hashlib.sha256()
  with urllib.request.urlopen(url, timeout=4) as response:
    if not response.geturl().startswith("https://"):
      raise ValueError("insecure release redirect")
    while True:
      check()
      chunk = response.read(BLOCK)
      if not chunk:
        break
      if dest.tell() + len(chunk) > 64 << 20:
        raise ValueError("oversized server release")
      sha.update(chunk)
      dest.write(chunk)
  if sha.hexdigest() != digest:
    raise ValueError("incorrect Jetlink release digest")
  dest.seek(0)


def transfer(source, exchange, progress, version):
  # The Jetson does TLS itself. Relay only to the fixed GitHub endpoint.
  reply = exchange("start " + version)
  if not reply.startswith("tls "):
    raise ValueError("receiver unavailable")
  with socket.create_connection((HOST, 443), timeout=3) as relay:
    for _ in range(64):
      if reply == "next":
        break
      if not reply.startswith("tls "):
        raise ValueError("release verification failed")
      relay.sendall(base64.b64decode(reply[4:], validate=True))
      data = relay.recv(16384)
      reply = exchange("tls " + base64.b64encode(data).decode())
    else:
      raise ValueError("release verification timed out")

  size = source.seek(0, 2)
  source.seek(0)
  while chunk := source.read(BLOCK):
    if exchange("data " + base64.b64encode(chunk).decode()) != "next":
      raise ValueError("server transfer interrupted")
    progress.report("upload", source.tell() / size, "젯링크 서버 전송 중")
  if exchange("data ") != "verified":
    raise ValueError("Jetson verification failed")
  if exchange("apply " + version) != "queued":
    raise ValueError("server restart not confirmed")


def update(op, client, hello, stopped, progress):
  release = next_release(hello.get("ssikssik_update_v1"))
  if release is None or not permitted(op, stopped):
    return False
  version, digest = release
  if hello.get("engine_state") in ("building", "loading") or client.name != "provision":
    return False
  if ATTEMPT.exists() and ATTEMPT.read_text() == version and 0 <= time.time() - ATTEMPT.stat().st_mtime < 1800:
    return False

  def check():
    if not permitted(op, stopped):
      raise InterruptedError("left the offroad update window")

  def exchange(line):
    check()
    seq = client._next_seq()
    # Update packets never carry inference frames. A normal hello renegotiates
    # model capabilities after a cancelled transfer or a server restart.
    fields = {"name": client.name, "nonce": client.nonce, "ssikssik_update": line}
    client.t.send_json(P.Msg.HELLO_REQ, seq, {"client": fields}, timeout=2.)
    msg = client._expect(P.Msg.HELLO_RESP, seq, 6.)
    return json.loads(bytes(msg.payload))["ssikssik_update"]

  progress.report("download", 0., "젯링크 서버 업데이트 확인 중")
  root = Path(op.model_root()) / "jetlink"
  root.mkdir(parents=True, exist_ok=True)
  with tempfile.TemporaryFile(dir=root) as source:
    download(source, check, version, digest)
    check()
    with tempfile.NamedTemporaryFile(dir=ATTEMPT.parent, delete=False) as mark:
      mark.write(version.encode())
    Path(mark.name).replace(ATTEMPT)
    transfer(source, exchange, progress, version)
  # "queued" only means the receiver accepted the package. Keep the previous
  # version until the restarted server identifies itself on the next hello.
  _save_version(op, {**_read_version(op), "queued": version})
  progress.report("waiting", 1., "젯링크 서버 재시작 중")
  return True
