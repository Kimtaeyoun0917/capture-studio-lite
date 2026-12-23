"""Tiny Windows minidump inspector (no dependencies).

Used by the CI verification to report the faulting module and the versions of
loaded Qt / VC runtime DLLs when a self-test process crashes with a native
exception (e.g. 0xC0000005).
"""

import struct
import sys

MODULE_LIST_STREAM = 4
EXCEPTION_STREAM = 6


def read_minidump_string(data, rva):
    if not rva:
        return ""
    (length,) = struct.unpack_from("<I", data, rva)
    raw = data[rva + 4 : rva + 4 + length]
    return raw.decode("utf-16-le", errors="replace")


def parse(path):
    with open(path, "rb") as f:
        data = f.read()
    sig, version, nstreams, streams_rva = struct.unpack_from("<IIII", data, 0)
    if sig != 0x504D444D:  # 'MDMP'
        raise SystemExit(f"not a minidump: {path}")
    streams = {}
    for i in range(nstreams):
        stype, dsize, rva = struct.unpack_from("<III", data, streams_rva + i * 12)
        streams[stype] = (dsize, rva)

    modules = []
    if MODULE_LIST_STREAM in streams:
        _, rva = streams[MODULE_LIST_STREAM]
        (count,) = struct.unpack_from("<I", data, rva)
        off = rva + 4
        for _ in range(count):
            base, size, checksum, timestamp, name_rva = struct.unpack_from("<QIIII", data, off)
            fv_ms, fv_ls = struct.unpack_from("<II", data, off + 24 + 8)
            name = read_minidump_string(data, name_rva)
            ver = f"{fv_ms >> 16}.{fv_ms & 0xFFFF}.{fv_ls >> 16}.{fv_ls & 0xFFFF}"
            modules.append({"base": base, "size": size, "name": name, "version": ver})
            off += 108

    code = flags = addr = num_params = None
    if EXCEPTION_STREAM in streams:
        _, rva = streams[EXCEPTION_STREAM]
        code, flags = struct.unpack_from("<II", data, rva + 8)
        addr = struct.unpack_from("<Q", data, rva + 24)[0]
        num_params = struct.unpack_from("<I", data, rva + 32)[0]

    print(f"dump: {path}")
    print(f"exception_code=0x{code:08X} exception_address=0x{addr:016X} num_params={num_params}")
    fault = None
    for m in modules:
        if m["base"] <= addr < m["base"] + m["size"]:
            fault = m
            break
    if fault:
        print(f"FAULTING_MODULE: {fault['name']} version={fault['version']} offset=0x{addr - fault['base']:X}")
    else:
        print("FAULTING_MODULE: (address not inside any loaded module)")

    interesting = ("qt5", "pyqt5", "msvcp140", "vcruntime140", "ucrtbase", "python3", "python311", "qwindows", "qoffscreen", "qwindowsvistastyle", "pil", "sqlite3")
    print("loaded (interesting):")
    for m in modules:
        low = m["name"].replace("\\", "/").lower()
        base = low.rsplit("/", 1)[-1]
        if any(k in base for k in interesting):
            print(f"  {m['name']}  version={m['version']}  base=0x{m['base']:X}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: parse_minidump.py <file.dmp>")
    parse(sys.argv[1])
