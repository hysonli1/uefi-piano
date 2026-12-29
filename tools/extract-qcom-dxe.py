#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure-stdlib extractor turning a stock Qualcomm uefi.elf into LocalBinaries/Binaries/piano.

Never writes into the Binaries submodule; default output is LocalBinaries/Binaries/piano
(gitignored so proprietary Qualcomm DXEs never enter the public repository).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import re
import struct
import sys
import uuid
from pathlib import Path

LZMA_GUID = uuid.UUID("ee4e5898-3914-4259-9d6e-dc7bd79403cf")
MODULE_TYPES = {
    0x05: "DXE_CORE",
    0x07: "DXE_DRIVER",
    0x09: "UEFI_APPLICATION",
}
RAW_FILE_TYPES = (0x01, 0x02)
FFS_TYPE_PAD = 0xF0
FFS_ATTRIB_LARGE_FILE = 0x01

SECTION_GUID_DEFINED = 0x02
SECTION_PE32 = 0x10
SECTION_TE = 0x12
SECTION_DXE_DEPEX = 0x13
SECTION_UI = 0x15
SECTION_FV_IMAGE = 0x17
SECTION_RAW = 0x19

INF_TEMPLATE = """[Defines]
  INF_VERSION                    = 0x0001001B
  BASE_NAME                      = {name}
  FILE_GUID                      = {guid}
  MODULE_TYPE                    = {mtype}
  VERSION_STRING                 = 1.0

[Binaries.AARCH64]
{binaries}
[Depex]
  TRUE
"""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_sections(buf: bytes) -> list[tuple[int | str, bytes]]:
    pos = 0
    out: list[tuple[int | str, bytes]] = []
    while pos + 4 <= len(buf):
        size = int.from_bytes(buf[pos : pos + 3], "little")
        stype = buf[pos + 3]
        hdr_len = 4
        if size == 0xFFFFFF:
            if pos + 8 > len(buf):
                break
            size = struct.unpack_from("<I", buf, pos + 4)[0]
            hdr_len = 8
        if size < hdr_len or pos + size > len(buf):
            break
        body = buf[pos + hdr_len : pos + size]
        out.append((stype, body))
        if stype == SECTION_GUID_DEFINED and len(body) >= 20:
            guid = uuid.UUID(bytes_le=body[:16])
            data_off, _attr = struct.unpack_from("<HH", body, 16)
            rel_off = data_off - hdr_len
            if guid == LZMA_GUID and 0 <= rel_off <= len(body):
                decompressed = lzma.decompress(body[rel_off:])
                out.extend(parse_sections(decompressed))
        elif stype == SECTION_FV_IMAGE:
            out.append(("FV", body))
        pos = (pos + size + 3) & ~3
    return out


def parse_fv(
    buf: bytes,
    drivers: dict[str, dict[str, object]],
    raws: list[tuple[str, bytes, bytes]],
) -> None:
    fvh = buf.find(b"_FVH")
    if fvh < 40:
        return
    hdr = fvh - 40
    if hdr + 48 > len(buf):
        return
    fv_len, _sig, _attrs, hdr_len = struct.unpack_from("<Q4sIH", buf, hdr + 32)
    end = min(hdr + fv_len, len(buf))
    pos = hdr + hdr_len
    while pos + 24 <= end:
        pos = (pos + 7) & ~7
        if pos + 24 > end:
            break
        if buf[pos : pos + 24] == b"\xff" * 24:
            break
        guid_bytes = buf[pos : pos + 16]
        ftype = buf[pos + 18]
        fattrs = buf[pos + 19]
        fsize = int.from_bytes(buf[pos + 20 : pos + 23], "little")
        fhdr = 24
        if fattrs & FFS_ATTRIB_LARGE_FILE:
            if pos + 32 > end:
                break
            fsize = struct.unpack_from("<Q", buf, pos + 24)[0]
            fhdr = 32
        if fsize < fhdr or pos + fsize > end:
            break
        body = buf[pos + fhdr : pos + fsize]
        if ftype != FFS_TYPE_PAD:
            secs = parse_sections(body)
            ui_name = None
            image_kind = None
            image_data = None
            depex_data = None
            raw_data = None
            for stype, sbody in secs:
                if stype == "FV":
                    parse_fv(sbody, drivers, raws)
                elif stype == SECTION_UI:
                    ui_name = sbody.decode("utf-16-le", errors="ignore").rstrip("\x00").strip()
                elif stype in (SECTION_PE32, SECTION_TE):
                    image_kind = "PE32" if stype == SECTION_PE32 else "TE"
                    image_data = sbody
                elif stype == SECTION_DXE_DEPEX:
                    depex_data = sbody
                elif stype == SECTION_RAW:
                    raw_data = sbody
            if ui_name:
                if ftype in RAW_FILE_TYPES:
                    raws.append((ui_name, guid_bytes, raw_data if raw_data is not None else body))
                elif ftype in MODULE_TYPES and image_data is not None and image_kind is not None:
                    drivers[ui_name] = {
                        "name": ui_name,
                        "guid": str(uuid.UUID(bytes_le=guid_bytes)).upper(),
                        "mtype": MODULE_TYPES[ftype],
                        "kind": image_kind,
                        "ext": "efi" if image_kind == "PE32" else "te",
                        "image": image_data,
                        "depex": depex_data,
                    }
        pos += fsize


def collect_referenced_drivers(repo_root: Path) -> set[str]:
    refs: set[str] = set()
    inc_dir = repo_root / "Platforms/Xiaomi/pianoPkg/Include"
    for inc_name in ("APRIORI.inc", "DXE.inc"):
        inc_path = inc_dir / inc_name
        if not inc_path.is_file():
            continue
        for line in inc_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lstrip().startswith("#"):
                continue
            match = re.search(r"Binaries/piano/QcomPkg/Drivers/([^/]+)/", line)
            if match:
                refs.add(match.group(1))
    return refs


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uefi_elf", type=Path, help="Path to stock piano uefi.elf")
    parser.add_argument(
        "--out",
        type=Path,
        default=repo_root / "LocalBinaries/Binaries/piano",
        help="Output directory (default: LocalBinaries/Binaries/piano)",
    )
    parser.add_argument(
        "--verify-includes",
        action="store_true",
        help="Fail if any driver referenced by APRIORI.inc/DXE.inc is missing",
    )
    args = parser.parse_args(argv)

    uefi_path = args.uefi_elf.resolve()
    if not uefi_path.is_file():
        print(f"extract-qcom-dxe: ERROR: file not found: {uefi_path}", file=sys.stderr)
        return 1

    data = uefi_path.read_bytes()
    if data.find(b"_FVH") < 40:
        print("extract-qcom-dxe: ERROR: no firmware volume (_FVH) found", file=sys.stderr)
        return 1

    drivers: dict[str, dict[str, object]] = {}
    raws: list[tuple[str, bytes, bytes]] = []
    parse_fv(data, drivers, raws)
    if not drivers:
        print("extract-qcom-dxe: ERROR: extracted 0 drivers", file=sys.stderr)
        return 1

    out_dir = args.out.resolve()
    drivers_dir = out_dir / "QcomPkg/Drivers"
    raw_dir = out_dir / "RawFiles"
    drivers_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    driver_hashes: dict[str, str] = {}
    for name in sorted(drivers):
        entry = drivers[name]
        drv_dir = drivers_dir / name
        drv_dir.mkdir(parents=True, exist_ok=True)
        ext = str(entry["ext"])
        kind = str(entry["kind"])
        img_bytes = bytes(entry["image"])  # type: ignore[arg-type]
        img_path = drv_dir / f"{name}.{ext}"
        img_path.write_bytes(img_bytes)
        driver_hashes[name] = sha256_bytes(img_bytes)

        bin_lines: list[str] = []
        depex = entry["depex"]
        if depex is not None:
            (drv_dir / f"{name}.depex").write_bytes(bytes(depex))  # type: ignore[arg-type]
            bin_lines.append(f"  DXE_DEPEX|{name}.depex|*")
        bin_lines.append(f"  {kind}|{name}.{ext}|*")
        (drv_dir / f"{name}.inf").write_text(
            INF_TEMPLATE.format(
                name=name,
                guid=entry["guid"],
                mtype=entry["mtype"],
                binaries="\n".join(bin_lines) + "\n",
            ),
            encoding="utf-8",
        )

    raw_hashes: dict[str, str] = {}
    raw_inc_lines: list[str] = []
    for name, guid_bytes, payload in raws:
        (raw_dir / name).write_bytes(payload)
        raw_hashes[name] = sha256_bytes(payload)
        raw_inc_lines.append(
            f"  FILE FREEFORM = {str(uuid.UUID(bytes_le=guid_bytes)).upper()} {{\n"
            f'    SECTION UI = "{name}"\n'
            f"    SECTION RAW = Binaries/piano/RawFiles/{name}\n"
            f"  }}\n"
        )
    (out_dir / "RAW.inc").write_text("\n".join(raw_inc_lines), encoding="utf-8")

    missing: list[str] = []
    if args.verify_includes:
        refs = collect_referenced_drivers(repo_root)
        missing = sorted(refs - set(drivers.keys()))
        if missing:
            print(f"extract-qcom-dxe: ERROR: missing referenced drivers: {missing}", file=sys.stderr)
            return 1

    manifest = {
        "source": str(uefi_path),
        "source_size": len(data),
        "source_sha256": sha256_bytes(data),
        "driver_count": len(drivers),
        "raw_count": len(raws),
        "missing_includes": missing,
        "drivers_sha256": driver_hashes,
        "raws_sha256": raw_hashes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"extract-qcom-dxe: {len(drivers)} drivers, {len(raws)} raw files -> {out_dir}")
    if args.verify_includes:
        print(f"extract-qcom-dxe: verified all {len(collect_referenced_drivers(repo_root))} APRIORI/DXE includes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
