# cython: language_level=3
# distutils: language=c++
"""CAN integer loops. Keep Python arbitrary-width integers and rounding semantics."""
import math
from array import array
from cpython.bytes cimport PyBytes_CheckExact, PyBytes_AS_STRING, PyBytes_GET_SIZE
from cpython.bytearray cimport PyByteArray_CheckExact, PyByteArray_AS_STRING, PyByteArray_GET_SIZE
from libc.stdint cimport uint64_t, int64_t, int32_t
from libc.string cimport memcpy
from opendbc.car.carlog import carlog
from opendbc.can.dbc import SignalType

cdef enum:
  # Fields per signal in a compiled layout: lsb, msb, size, little endian, signed.
  LAYOUT_FIELDS = 5
  # Widest signal decoded with C integers; the sign step needs 1 << size to fit in int64.
  LAYOUT_MAX_SIZE = 62

cdef object raw_value(object dat, object sig):
  cdef int i, bits, lsb, msb, size
  cdef int sig_lsb = sig.lsb, sig_msb = sig.msb
  cdef bint little = sig.is_little_endian
  cdef object ret, d
  ret = 0
  i = sig_msb // 8
  bits = sig.size
  while 0 <= i < len(dat) and bits > 0:
    lsb = sig_lsb if (sig_lsb // 8) == i else i * 8
    msb = sig_msb if (sig_msb // 8) == i else (i + 1) * 8 - 1
    size = msb - lsb + 1
    d = (dat[i] >> (lsb - (i * 8))) & (((<object>1) << size) - 1)
    ret |= d << (bits - size)
    bits -= size
    i = i - 1 if little else i + 1
  return ret


def compile_layout(signals):
  """Pack each signal's bit layout for raw_values_layout, or None if any signal needs Python integers.

  Signals wider than LAYOUT_MAX_SIZE bits, or with negative bit positions, stay on raw_values.
  """
  cdef list fields = []
  for sig in signals:
    size = sig.size
    if not 0 < size <= LAYOUT_MAX_SIZE or sig.lsb < 0 or sig.msb < 0:
      return None
    fields.extend((sig.lsb, sig.msb, size, 1 if sig.is_little_endian else 0, 1 if sig.is_signed else 0))
  return array('i', fields).tobytes()


def raw_values_layout(dat, bytes layout not None):
  """raw_values() for a compile_layout() layout, with the same results.

  Returns None, so the caller uses raw_values(), when dat is not exactly bytes/bytearray (a subclass
  may override __getitem__), a signal size is outside 1..62, or a signal's bit walk leaves the
  0..8 bits-per-byte range where raw_value would raise or need Python integers.
  """
  cdef const unsigned char* buf
  cdef Py_ssize_t n, k, count, i
  cdef int lsb, msb, size, bits, lo, hi, width
  cdef bint little
  cdef uint64_t ret, d
  cdef int64_t value
  cdef list result = []
  cdef const char* fields = PyBytes_AS_STRING(layout)
  cdef int32_t f[LAYOUT_FIELDS]
  if PyBytes_CheckExact(dat):
    buf = <const unsigned char*>PyBytes_AS_STRING(dat)
    n = PyBytes_GET_SIZE(dat)
  elif PyByteArray_CheckExact(dat):
    buf = <const unsigned char*>PyByteArray_AS_STRING(dat)
    n = PyByteArray_GET_SIZE(dat)
  else:
    return None
  count = PyBytes_GET_SIZE(layout) // (LAYOUT_FIELDS * sizeof(int32_t))
  for k in range(count):
    memcpy(f, fields + k * LAYOUT_FIELDS * sizeof(int32_t), LAYOUT_FIELDS * sizeof(int32_t))
    lsb = f[0]
    msb = f[1]
    size = f[2]
    little = f[3] != 0
    if size <= 0 or size > LAYOUT_MAX_SIZE:
      return None
    ret = 0
    i = msb // 8
    bits = size
    while 0 <= i < n and bits > 0:
      lo = lsb if (lsb // 8) == i else i * 8
      hi = msb if (msb // 8) == i else (i + 1) * 8 - 1
      width = hi - lo + 1
      if width < 0 or width > 8 or width > bits or lo - i * 8 < 0:
        return None
      d = (buf[i] >> (lo - i * 8)) & ((1 << width) - 1)
      ret |= d << (bits - width)
      bits -= width
      i = i - 1 if little else i + 1
    if f[4] and (ret >> (size - 1)) & 1:
      value = <int64_t>ret - ((<int64_t>1) << size)
      result.append(value)
    else:
      result.append(ret)
  return result


def raw_values(dat, signals):
  cdef object sig, value
  cdef list result = []
  for sig in signals:
    value = raw_value(dat, sig)
    if sig.is_signed:
      value -= ((value >> (sig.size - 1)) & 1) * (1 << sig.size)
    result.append(value)
  return result


cpdef set_value(bytearray msg, object sig, object ival):
  cdef int i, bits, shift, size, mask, lsb = sig.lsb
  cdef bint little = sig.is_little_endian
  i = lsb // 8
  bits = sig.size
  if sig.size < 64:
    ival &= (1 << sig.size) - 1
  while 0 <= i < len(msg) and bits > 0:
    shift = lsb % 8 if (lsb // 8) == i else 0
    size = min(bits, 8 - shift)
    mask = (((<object>1) << size) - 1) << shift
    msg[i] &= ~mask
    msg[i] |= (ival & (((<object>1) << size) - 1)) << shift
    bits -= size
    ival >>= size
    i = i + 1 if little else i - 1


def pack(dbc, dict counters, address, dict values, rx_counter=None):
  msg = dbc.addr_to_msg.get(address)
  if msg is None:
    carlog.error(f"msg not found for {address=}")
    return bytearray()
  dat = bytearray(msg.size)
  counter_set = False
  for name, value in values.items():
    sig = msg.sigs.get(name)
    if sig is None:
      carlog.error(f"unknown signal {name=} in {msg.name}")
      continue
    ival = int(math.floor((value - sig.offset) / sig.factor + 0.5))
    if ival < 0:
      ival = (1 << sig.size) + ival
    set_value(dat, sig, ival)
    if sig.type == SignalType.COUNTER or sig.name == "COUNTER":
      counters[address] = int(value)
      counter_set = True
  sig_counter = next((s for s in msg.sigs.values() if s.type == SignalType.COUNTER or s.name == "COUNTER"), None)
  if sig_counter and not counter_set:
    if address not in counters:
      counters[address] = 0 if rx_counter is None else (int(rx_counter) + 1) % (1 << sig_counter.size)
    set_value(dat, sig_counter, counters[address])
    counters[address] = (counters[address] + 1) % (1 << sig_counter.size)
  sig_checksum = next((s for s in msg.sigs.values() if s.type > SignalType.COUNTER), None)
  if sig_checksum and sig_checksum.calc_checksum:
    checksum = sig_checksum.calc_checksum(address, sig_checksum, dat)
    set_value(dat, sig_checksum, checksum)
  return dat
