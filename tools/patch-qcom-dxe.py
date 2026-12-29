#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Port SM8750/piano binary patches onto extracted Qualcomm DXEs (pure Python stdlib).

Always reads the pristine `<Name>.efi`, writes `<Name>.patched.efi`, updates `<Name>.inf`
to reference the patched binary, and records SHA-256 digests in `patch-report.json`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

CONTEXTS = (12, 24, 48, 96)
DODGE_PAIRS = (
    ("SPMIDxe", "SPMIDxe", "SPMI"),
    ("ButtonsDxe", "ButtonsDxe", "ButtonsDxe"),
    ("UsbConfigDxe", "UsbConfigDxe", "UsbConfigDxe"),
    ("UsbMsdDxe", "UsbMsdDxe", "UsbMsdDxe"),
    ("PmicDxe", "PmicDxeLa", "PmicDxe"),
    ("QcomChargerDxe", "QcomChargerDxeLA", "QcomChargerDxeLA"),
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def mask_insn(insn: int) -> tuple[int, int]:
    op = insn >> 26
    if op in (0b000101, 0b100101):
        return insn & 0xFC000000, 0xFC000000
    if (insn & 0x9F000000) in (0x90000000, 0x10000000):
        return insn & 0x9F00001F, 0x9F00001F
    if (insn & 0x7F800000) == 0x11000000:
        return insn & 0xFFC003FF, 0xFFC003FF
    if (insn & 0x3B000000) == 0x39000000:
        return insn & 0xFFC003FF, 0xFFC003FF
    if (insn & 0x3B000000) == 0x18000000:
        return insn & 0xFF00001F, 0xFF00001F
    if (insn & 0x7E000000) == 0x34000000 or (insn & 0xFF000010) == 0x54000000:
        return insn & 0xFF00001F, 0xFF00001F
    return insn, 0xFFFFFFFF


def read_words(data: bytes, start: int, count: int) -> list[int]:
    return [struct.unpack_from("<I", data, start + 4 * i)[0] for i in range(count)]


def diff_runs(a: bytes, b: bytes) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(a):
        if a[i] != b[i]:
            j = i
            while j < len(a) and a[j] != b[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def find_sig(sig: list[tuple[int, int]], target: bytes) -> list[int]:
    hits: list[int] = []
    n = len(sig)
    limit = len(target) - 4 * n
    for off in range(0, limit, 4):
        ok = True
        for i, (val, msk) in enumerate(sig):
            word = struct.unpack_from("<I", target, off + 4 * i)[0]
            if (word & msk) != val:
                ok = False
                break
        if ok:
            hits.append(off)
            if len(hits) > 1:
                break
    return hits


def port_from_ref(orig: bytes, patched: bytes, pristine: bytes) -> tuple[bytes, int, int]:
    if len(orig) != len(patched):
        return pristine, 0, 1
    target = bytearray(pristine)
    applied = 0
    skipped = 0
    for s, e in diff_runs(orig, patched):
        hits: list[int] = []
        base = 0
        for ctx in CONTEXTS:
            base = max((s & ~3) - 4 * ctx, 0)
            count = min((((e + 3) & ~3) - base) // 4 + ctx, (len(orig) - base) // 4)
            sig = [mask_insn(w) for w in read_words(orig, base, count)]
            hits = find_sig(sig, pristine)
            if len(hits) < 2:
                break
        if not hits:
            for n in (6, 8, 12, 16, 24):
                base = s & ~3
                if base + 4 * n > len(orig):
                    break
                sig = [mask_insn(w) for w in read_words(orig, base, n)]
                hits = find_sig(sig, pristine)
                if len(hits) == 1:
                    break
        if not hits or len(hits) > 1:
            for n in (8, 16, 32, 64):
                lo = max(s - n, 0)
                hi = min(e + n, len(orig))
                window = orig[lo:hi]
                first = pristine.find(window)
                if first >= 0 and pristine.find(window, first + 1) < 0:
                    hits = [first]
                    base = lo
                    break
        if len(hits) != 1:
            skipped += 1
            continue
        t = hits[0] + (s - base)
        if t < 0 or t + (e - s) > len(target):
            skipped += 1
            continue
        target[t : t + (e - s)] = patched[s:e]
        applied += 1
    return bytes(target), applied, skipped


def update_inf(inf_path: Path, name: str) -> None:
    text = inf_path.read_text(encoding="utf-8")
    updated = re.sub(
        rf"\|{re.escape(name)}(?:\.patched)?\.efi\|",
        f"|{name}.patched.efi|",
        text,
    )
    if updated != text:
        inf_path.write_text(updated, encoding="utf-8")


def bl_insn(va: int, to: int) -> bytes:
    return struct.pack("<I", 0x94000000 | (((to - va) // 4) & 0x3FFFFFF))


def bl_target(data: bytes, va: int) -> int:
    off = struct.unpack_from("<I", data, va)[0] & 0x3FFFFFF
    if off & (1 << 25):
        off -= 1 << 26
    return va + off * 4


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        type=Path,
        default=repo_root / "LocalBinaries/Binaries/piano",
        help="Extracted piano binaries directory",
    )
    parser.add_argument(
        "--ref-dodge",
        type=Path,
        default=repo_root / "Binaries/dodge",
        help="Reference dodge binaries directory",
    )
    args = parser.parse_args(argv)

    target_dir = args.target.resolve()
    ref_dir = args.ref_dodge.resolve()
    drv_root = target_dir / "QcomPkg/Drivers"
    if not drv_root.is_dir():
        print(f"patch-qcom-dxe: ERROR: missing {drv_root}", file=sys.stderr)
        return 1

    report: dict[str, object] = {"target": str(target_dir), "drivers": {}}
    drv_reports: dict[str, object] = report["drivers"]  # type: ignore[assignment]

    for ref_folder, ref_name, tgt_name in DODGE_PAIRS:
        orig_p = ref_dir / "QcomPkg/Drivers" / ref_folder / f"{ref_name}.efi"
        pat_p = ref_dir / "QcomPkg/Drivers" / ref_folder / f"{ref_name}.patched.efi"
        tgt_p = drv_root / tgt_name / f"{tgt_name}.efi"
        inf_p = drv_root / tgt_name / f"{tgt_name}.inf"
        if not (orig_p.is_file() and pat_p.is_file() and tgt_p.is_file() and inf_p.is_file()):
            print(f"patch-qcom-dxe: SKIP {tgt_name} (reference or target missing)")
            continue
        pristine = tgt_p.read_bytes()
        out_bytes, applied, skipped = port_from_ref(orig_p.read_bytes(), pat_p.read_bytes(), pristine)
        (drv_root / tgt_name / f"{tgt_name}.patched.efi").write_bytes(out_bytes)
        update_inf(inf_p, tgt_name)
        drv_reports[tgt_name] = {
            "kind": "dodge-port",
            "applied_runs": applied,
            "skipped_runs": skipped,
            "pre_sha256": sha256_bytes(pristine),
            "post_sha256": sha256_bytes(out_bytes),
        }
        print(f"patch-qcom-dxe: {tgt_name}: applied={applied} skipped={skipped}")

    # Essential piano patch 1: TzDxeLA applet flag 0xf5b0: 0x00 -> 0x01
    tz_p = drv_root / "TzDxeLA/TzDxeLA.efi"
    tz_inf = drv_root / "TzDxeLA/TzDxeLA.inf"
    tz_raw = tz_p.read_bytes()
    if len(tz_raw) <= 0xF5B0 or tz_raw[0xF5B0] != 0x00:
        print("patch-qcom-dxe: ERROR: TzDxeLA unexpected byte at 0xf5b0", file=sys.stderr)
        return 1
    tz_mod = bytearray(tz_raw)
    tz_mod[0xF5B0] = 0x01
    (drv_root / "TzDxeLA/TzDxeLA.patched.efi").write_bytes(tz_mod)
    update_inf(tz_inf, "TzDxeLA")
    drv_reports["TzDxeLA"] = {
        "kind": "piano-exact",
        "detail": "0xf5b0: 00 -> 01",
        "pre_sha256": sha256_bytes(tz_raw),
        "post_sha256": sha256_bytes(bytes(tz_mod)),
    }
    print("patch-qcom-dxe: TzDxeLA: 0xf5b0 00 -> 01")

    # Essential piano patch 2: ClockDxe /vcs/vdd_mm -> /vcs/vdd_mx
    clk_p = drv_root / "ClockDxe/ClockDxe.efi"
    clk_inf = drv_root / "ClockDxe/ClockDxe.inf"
    clk_raw = clk_p.read_bytes()
    needle = b"/vcs/vdd_mm\x00"
    if clk_raw.count(needle) != 1:
        print("patch-qcom-dxe: ERROR: ClockDxe /vcs/vdd_mm not found exactly once", file=sys.stderr)
        return 1
    clk_mod = bytearray(clk_raw)
    idx = clk_raw.index(needle) + len(needle) - 2
    clk_mod[idx] = ord("x")
    (drv_root / "ClockDxe/ClockDxe.patched.efi").write_bytes(clk_mod)
    update_inf(clk_inf, "ClockDxe")
    drv_reports["ClockDxe"] = {
        "kind": "piano-exact",
        "detail": "/vcs/vdd_mm -> /vcs/vdd_mx",
        "pre_sha256": sha256_bytes(clk_raw),
        "post_sha256": sha256_bytes(bytes(clk_mod)),
    }
    print("patch-qcom-dxe: ClockDxe: /vcs/vdd_mm -> /vcs/vdd_mx")

    # Essential piano patch 3: UFSDxe link reset before startup (fixes ABL 0x3b/0x55 error)
    ufs_p = drv_root / "UFSDxe/UFSDxe.efi"
    ufs_inf = drv_root / "UFSDxe/UFSDxe.inf"
    ufs_raw = ufs_p.read_bytes()
    if bl_target(ufs_raw, 0x124A8) != 0x11E10 or bl_target(ufs_raw, 0xAFA8) != 0xC678:
        print("patch-qcom-dxe: ERROR: UFSDxe unexpected branch targets at patch sites", file=sys.stderr)
        return 1
    ufs_mod = bytearray(ufs_raw)
    code = {
        0xAFA8: bytes.fromhex("21008052"),
        0xAFAC: bl_insn(0xAFAC, 0xC7A4),
        0x124A4: bytes.fromhex("7fa61239"),
        0x124A8: bytes.fromhex("e00313aa"),
        0x124AC: bytes.fromhex("e1031f2a"),
        0x124B0: bl_insn(0x124B0, 0x111A8),
        0x124B4: bytes.fromhex("e00313aa"),
        0x124B8: bl_insn(0x124B8, 0x11E10),
    }
    for va, ins in code.items():
        ufs_mod[va : va + 4] = ins
    (drv_root / "UFSDxe/UFSDxe.patched.efi").write_bytes(ufs_mod)
    update_inf(ufs_inf, "UFSDxe")
    drv_reports["UFSDxe"] = {
        "kind": "piano-exact",
        "detail": "link reset before startup",
        "pre_sha256": sha256_bytes(ufs_raw),
        "post_sha256": sha256_bytes(bytes(ufs_mod)),
    }
    print("patch-qcom-dxe: UFSDxe: link reset before startup")

    (target_dir / "patch-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
