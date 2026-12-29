#!/usr/bin/env python3
"""Add Intel W30 top-parameter NOR variants to the pinned QEMU chip table.

Data source: Intel 290702-011 (June 2005), tables 36–45.
https://datasheet.octopart.com/PH28F640W30BD70A-Micron-datasheet-11733754.pdf
This only enables chip models. It does not establish the C60 flash wiring
or convert a logical fullflash into a physical NOR dump.
"""
import argparse
import struct
from pathlib import Path

def le16(x):
    return struct.pack("<H", x)

def erase_region(count, size):
    assert count > 0 and size % 256 == 0
    return le16(count - 1) + le16(size // 256)

def pri_region(partitions, regions):
    # PRI 1.3, Tables 43–45: per-bank concurrency and erase geometry.
    return (le16(partitions) + bytes([0x11, 0, 0, len(regions)])
            + b"".join(erase_region(n, size) + bytes([0x64, 0, 1, 3])
                       for n, size in regions))

def tables(mib):
    assert mib in (8, 16)
    banks = mib * 2
    blocks = banks * 8 - 1
    cfi = (bytes.fromhex("51 52 59 03 00 39 00 00 00 00 00 "
                         "17 19 B4 C6 04 00 0A 00 04 00 03 00")
           + bytes([23 if mib == 8 else 24, 1, 0, 0, 0, 2])
           + erase_region(blocks, 65536) + erase_region(8, 8192)
           + bytes(4))
    pri = (bytes.fromhex("50 52 49 31 33 E6 03 00 00 01 03 00 18 C0 "
                         "01 80 00 03 03 03 04 01 02 03 07 02")
           + pri_region(banks - 1, [(8, 65536)])
           + pri_region(1, [(7, 65536), (8, 8192)]))
    return cfi, pri

def check(mib, cfi, pri):
    size = mib * 1024 * 1024
    assert len(cfi) == 0x39 - 0x10 and len(pri) == 0x77 - 0x39
    assert cfi[0:3] == b"QRY" and pri[:5] == b"PRI13"
    assert int.from_bytes(cfi[3:5], "little") == 3
    assert int.from_bytes(cfi[5:7], "little") == 0x39
    assert (1 << cfi[0x27 - 0x10]) == size
    def decode_region(data, offset):
        n, step = struct.unpack_from("<HH", data, offset)
        return n + 1, step * 256
    all_blocks = [decode_region(cfi, 0x2D - 0x10 + 4*i)
                  for i in range(cfi[0x2C - 0x10])]
    assert all_blocks == [(mib * 16 - 1, 65536), (8, 8192)]
    assert sum(n * step for n, step in all_blocks) == size
    offset = 0x52 - 0x39
    count = pri[offset]
    offset += 1
    bank_sizes, sequence = [], []
    for _ in range(count):
        banks = int.from_bytes(pri[offset:offset+2], "little")
        regions = pri[offset+5]
        offset += 6
        bank = []
        for _ in range(regions):
            n, step = decode_region(pri, offset)
            bank.extend([step] * n)
            offset += 8
        bank_sizes.extend([sum(bank)] * banks)
        sequence.extend(bank * banks)
    assert offset == len(pri)
    assert bank_sizes == [512 * 1024] * (mib * 2)
    assert sequence == [65536] * (mib * 16 - 1) + [8192] * 8
    assert sum(sequence) == size
    print(f"W30 {mib} MiB: {len(bank_sizes)} banks, {len(sequence)} sectors, {len(cfi)} CFI bytes, {len(pri)} PRI bytes")

def c_array(name, data):
    lines = ["    " + ", ".join(f"0x{x:02X}" for x in data[i:i+16]) + ","
             for i in range(0, len(data), 16)]
    return "static const uint8_t " + name + "[] = {\n" + "\n".join(lines) + "\n};\n"

def apply(root):
    tables_src = root / "hw/block/cfi-flash/parts.c"
    kconfig = root / "hw/board/Kconfig"
    original = tables_src.read_text(encoding="utf-8")
    kcfg = kconfig.read_text(encoding="utf-8")
    anchor = "static const CFIFlashChip flashes[] = {"
    select_anchor = "    select PSRAM\n"
    assert original.count(anchor) == 1
    assert kcfg.count(select_anchor) == 1
    assert "flash_0089_8854_cfi" not in original
    assert "flash_0089_8856_cfi" not in original
    arrays, rows = [], []
    for mib, pid in ((8, 0x8854), (16, 0x8856)):
        cfi, pri = tables(mib)
        check(mib, cfi, pri)
        prefix = f"flash_0089_{pid:04x}"
        arrays.extend([c_array(prefix+"_cfi", cfi), c_array(prefix+"_pri", pri)])
        rows.append(f"""    {{
        .vid            = 0x0089,
        .pid            = {{ 0x{pid:04X} }},
        .cfi            = {prefix}_cfi,
        .cfi_size       = ARRAY_SIZE({prefix}_cfi),
        .pri            = {prefix}_pri,
        .pri_size       = ARRAY_SIZE({prefix}_pri),
        .rcr            = 0xBFCF,
        .ecr            = 0xFFFF,
        .indicator_bits = 0x0000,
    }},\n""")
    # RCR defaults: datasheet Table 28 (reserved bits zero).
    # ECR unavailable on W30: unimplemented read value.
    replacement = ("/* Intel W30 top parameter devices; datasheet 290702-011 */\n"
                   + "".join(arrays) + anchor + "\n" + "".join(rows))
    tables_src.write_text(original.replace(anchor, replacement, 1), encoding="utf-8")
    if "select CFI_FLASH" not in kcfg:
        kconfig.write_text(kcfg.replace(select_anchor, select_anchor + "    select CFI_FLASH if C166\n", 1),
                           encoding="utf-8")
    print("Applied W30 chip definitions and enabled CFI_FLASH for generic C166 board")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path, help="Pinned qemu-pmb887x source root; omit for data-only checks")
    args = parser.parse_args()
    if args.qemu:
        apply(args.qemu)
    else:
        for mib in (8, 16):
            check(mib, *tables(mib))
