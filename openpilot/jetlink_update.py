"""Runs only inside the offroad USB provisioning process, never in modeld."""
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

TARGET = "0.10.4-ssikssik-n16.4"
SHA256 = "dab503864450b237198c8773520edc72146e225ec75f91659cb827d789a1e957"
HOST = "raw.githubusercontent.com"
ATTEMPT = Path("/dev/shm/ssikssik-jetlink-upgrade")
BLOCK = 64 << 10


def permitted(op, stopped):
  return (not stopped() and op.get(USB_KEY) is True and op.get("IsOffroad") is True
          and op.get("IsOnroad") is False and gadget.pending_shutdown() is None)


def download(dest, check):
  url = f"https://github.com/ssikssik/ssikssik-jetson/releases/download/v{TARGET}/jetlink-server-{TARGET}-linux-aarch64.tar.gz"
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
  if sha.hexdigest() != SHA256:
    raise ValueError("incorrect Jetlink release digest")
  dest.seek(0)


def transfer(source, exchange, progress):
  # The Jetson does TLS itself. Relay only to the fixed GitHub endpoint.
  reply = exchange("start " + TARGET)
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
  if exchange("apply " + TARGET) != "queued":
    raise ValueError("server restart not confirmed")


def update(op, client, hello, stopped, progress):
  version = hello.get("ssikssik_update_v1")
  if not isinstance(version, str) or not re.fullmatch(r"0\.10\.4-ssikssik-n16\.[1-9][0-9]{0,5}", version):
    return False
  if int(version.rsplit(".", 1)[1]) >= int(TARGET.rsplit(".", 1)[1]) or not permitted(op, stopped):
    return False
  if hello.get("engine_state") in ("building", "loading") or client.name != "provision":
    return False
  if ATTEMPT.exists() and ATTEMPT.read_text() == TARGET and 0 <= time.time() - ATTEMPT.stat().st_mtime < 1800:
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
    download(source, check)
    check()
    with tempfile.NamedTemporaryFile(dir=ATTEMPT.parent, delete=False) as mark:
      mark.write(TARGET.encode())
    Path(mark.name).replace(ATTEMPT)
    transfer(source, exchange, progress)
  progress.report("waiting", 1., "젯링크 서버 재시작 중")
  return True
