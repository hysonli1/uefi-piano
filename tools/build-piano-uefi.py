#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone macOS/Linux EDK2 CLANGPDB builder for uefi-piano (zero stuart/mono/nasm).

Mirrors UniXNU/scripts/unixnu/firmware.py: builds BaseTools on demand, temporarily
applies Mu_Basecore patches and reverts them in `finally`, verifies exact FD size
(0x300000), compiles BootShim, and packs out/Mu-piano-fastboot.img (header v4).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REQUIRED_CLANGPDB_TOOLS = ("clang", "lld-link", "llvm-lib", "llvm-rc", "llvm-objcopy")
CLANG_CANDIDATES = (
    Path("/opt/local/libexec/llvm-20/bin"),
    Path("/opt/homebrew/opt/llvm/bin"),
    Path("/usr/local/opt/llvm/bin"),
)
MU_PATCHES = (
    "Auth-Service.patch",
    "Boot-Manager.patch",
    "Timer.patch",
    "Usb-Bus.patch",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_clang_bin(explicit: Path | None) -> Path:
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit.expanduser().resolve())
    if os.environ.get("CLANG_BIN"):
        candidates.append(Path(os.environ["CLANG_BIN"]).expanduser().resolve())
    candidates.extend(CLANG_CANDIDATES)
    for d in candidates:
        if all((d / name).is_file() and os.access(d / name, os.X_OK) for name in REQUIRED_CLANGPDB_TOOLS):
            versions = []
            for tool in ("clang", "lld-link"):
                out = subprocess.check_output([str(d / tool), "--version"], text=True, stderr=subprocess.STDOUT)
                m = re.search(r"\b(\d+)\.\d+\.\d+\b", out)
                versions.append(m.group(1) if m else "")
            if versions[0] and versions[0] == versions[1]:
                return d
    raise RuntimeError(
        "No matching CLANGPDB LLVM directory found (need clang, lld-link, llvm-lib, llvm-rc, llvm-objcopy "
        "with matching major version). Pass --clang-bin or set CLANG_BIN."
    )


def ensure_basetools(mu_basecore: Path, jobs: int) -> None:
    genfw = mu_basecore / "BaseTools/Source/C/bin/GenFw"
    if genfw.is_file():
        return
    print("== build-piano-uefi: building Mu_Basecore BaseTools C tools")
    targets = [
        "makerootdir", "Common", "VfrCompile", "EfiRom", "GenFfs", "GenFv",
        "GenFw", "GenSec", "GenCrc32", "LzmaCompress", "TianoCompress",
        "VolInfo", "DevicePath", "GenStm",
    ]
    brotli_hdr = mu_basecore / "BaseTools/Source/C/BrotliCompress/brotli/c/common/constants.h"
    if brotli_hdr.is_file():
        targets.append("BrotliCompress")
    subprocess.run(
        ["make", "-C", str(mu_basecore / "BaseTools/Source/C"), f"-j{jobs}", *targets],
        check=True,
    )


def prepare_conf(repo_root: Path, mu_basecore: Path) -> Path:
    conf_dir = repo_root / ".edk2-conf"
    conf_dir.mkdir(parents=True, exist_ok=True)
    for name in ("target", "tools_def", "build_rule"):
        dst = conf_dir / f"{name}.txt"
        src = mu_basecore / "BaseTools/Conf" / f"{name}.template"
        if not dst.is_file():
            shutil.copy2(src, dst)
    return conf_dir


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("RELEASE", "DEBUG"), default="RELEASE")
    qcom_group = parser.add_mutually_exclusive_group()
    qcom_group.add_argument("--qcom-dxe", dest="qcom_dxe", action="store_true", default=True)
    qcom_group.add_argument("--no-qcom-dxe", dest="qcom_dxe", action="store_false")
    parser.add_argument("--unixnu", type=Path, default=None, help="Optional UniXNU checkout for UNIXNU=1")
    parser.add_argument("--clang-bin", type=Path, default=None, help="LLVM directory for CLANGPDB")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    parser.add_argument("--clean", action="store_true", help="Clean Build/pianoPkg before building")
    args = parser.parse_args(argv)

    cfg = tomllib.loads((repo_root / "Resources/Configs/piano.toml").read_text(encoding="utf-8"))
    fd_base = int(cfg["uefi_fd"]["base"])
    fd_size = int(cfg["uefi_fd"]["size"])
    fd_blocks = fd_size // 0x1000
    requires_hdr = 1 if cfg.get("boot_shim", {}).get("requires_kernel_header", False) else 0
    boot_hdr_ver = int(cfg.get("boot_image", {}).get("header_version", 4))

    local_bins = repo_root / "LocalBinaries/Binaries/piano"
    if args.qcom_dxe:
        if not (local_bins / "RAW.inc").is_file() or not (local_bins / "QcomPkg/Drivers/UFSDxe/UFSDxe.patched.efi").is_file():
            print(
                "build-piano-uefi: ERROR: QCOM DXEs missing or unpatched in LocalBinaries/Binaries/piano.\n"
                "Run:\n"
                "  python3 tools/extract-qcom-dxe.py <stock uefi.elf> --verify-includes\n"
                "  python3 tools/patch-qcom-dxe.py",
                file=sys.stderr,
            )
            return 1

    clang_bin = resolve_clang_bin(args.clang_bin)
    print(f"== build-piano-uefi: CLANG_BIN={clang_bin}")
    mu_basecore = repo_root / "Mu_Basecore"
    ensure_basetools(mu_basecore, args.jobs)
    conf_dir = prepare_conf(repo_root, mu_basecore)

    if args.clean:
        shutil.rmtree(repo_root / "Build/pianoPkg", ignore_errors=True)

    pkg_paths = [
        repo_root,
        repo_root / "LocalBinaries",
        repo_root / "Platforms/Xiaomi",
        repo_root / "Common/Mu",
        repo_root / "Common/Mu_OEM_Sample",
        mu_basecore,
        repo_root / "Silicon/Qualcomm",
        repo_root / "Silicon/Silicium",
        repo_root / "Silicium-ACPI",
        repo_root / "Silicium-ACPI/Platforms/Xiaomi",
        repo_root / "Silicium-ACPI/Silicon/Qualcomm",
    ]
    if args.unixnu is not None:
        unixnu = args.unixnu.resolve()
        pkg_paths.extend([unixnu / "package", unixnu / "drivers/DarwinBoot"])

    tools_dir = mu_basecore / "BaseTools"
    source_date_epoch = subprocess.check_output(
        ["git", "-C", str(repo_root), "log", "-1", "--format=%ct"], text=True
    ).strip()
    env = dict(os.environ)
    env.update(
        {
            "WORKSPACE": str(repo_root),
            "EDK_TOOLS_PATH": str(tools_dir),
            "CONF_PATH": str(conf_dir),
            "PACKAGES_PATH": os.pathsep.join(str(p) for p in pkg_paths),
            "PYTHON_COMMAND": sys.executable,
            "CLANG_BIN": f"{clang_bin}/",
            "SOURCE_DATE_EPOCH": source_date_epoch,
            "PATH": os.pathsep.join(
                [
                    str(tools_dir / "BinWrappers/PosixLike"),
                    str(tools_dir / "Source/C/bin"),
                    str(clang_bin),
                    env.get("PATH", ""),
                ]
            ),
        }
    )

    applied: list[Path] = []
    try:
        for name in MU_PATCHES:
            patch_path = repo_root / "Resources/MuPatches" / name
            if not patch_path.is_file():
                continue
            chk = subprocess.run(
                ["git", "-C", str(mu_basecore), "apply", "--check", str(patch_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if chk.returncode == 0:
                subprocess.run(["git", "-C", str(mu_basecore), "apply", str(patch_path)], check=True)
                applied.append(patch_path)
            else:
                rev = subprocess.run(
                    ["git", "-C", str(mu_basecore), "apply", "--reverse", "--check", str(patch_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if rev.returncode != 0:
                    raise RuntimeError(f"Mu_Basecore patch does not apply cleanly: {patch_path}")

        cmd = [
            "build",
            "-p", "Platforms/Xiaomi/pianoPkg/piano.dsc",
            "-a", "AARCH64",
            "-b", args.target,
            "-t", "CLANGPDB",
            "-n", str(args.jobs),
            "-D", f"FD_BASE={hex(fd_base)}",
            "-D", f"FD_SIZE={hex(fd_size)}",
            "-D", f"FD_BLOCKS={fd_blocks}",
            "-D", f"QCOM_DXE={'TRUE' if args.qcom_dxe else 'FALSE'}",
            "-D", "DEVICE_MODEL=piano",
            "-D", "ENABLE_SECUREBOOT=0",
        ]
        if args.unixnu is not None:
            cmd += ["-D", "UNIXNU=1"]
        print("== build-piano-uefi: running EDK2 build:", " ".join(cmd))
        subprocess.run(cmd, cwd=str(repo_root), env=env, check=True)
    finally:
        for patch_path in reversed(applied):
            subprocess.run(
                ["git", "-C", str(mu_basecore), "apply", "--reverse", str(patch_path)],
                check=False,
            )

    fd_built = repo_root / f"Build/pianoPkg/{args.target}_CLANGPDB/FV/SILICIUM_UEFI.fd"
    if not fd_built.is_file() or fd_built.stat().st_size != fd_size:
        print(
            f"build-piano-uefi: ERROR: {fd_built} missing or size != {hex(fd_size)}",
            file=sys.stderr,
        )
        return 1

    out_dir = repo_root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_fd = out_dir / "SILICIUM_UEFI.fd"
    shutil.copy2(fd_built, out_fd)

    bootshim_dir = repo_root / "BootShim"
    subprocess.run(
        [
            "make", "-C", str(bootshim_dir),
            f"CC={clang_bin / 'clang'}",
            f"OBJCOPY={clang_bin / 'llvm-objcopy'}",
            f"REQUIRES_KERNEL_HEADER={requires_hdr}",
            f"FD_BASE={hex(fd_base)}",
            f"FD_SIZE={hex(fd_size)}",
        ],
        check=True,
    )
    shim_bytes = (bootshim_dir / "BootShim.bin").read_bytes()
    out_shimmed = out_dir / "SILICIUM_UEFI.fd-bootshim"
    out_shimmed.write_bytes(shim_bytes + out_fd.read_bytes())

    out_img = out_dir / "Mu-piano-fastboot.img"
    subprocess.run(
        [
            sys.executable,
            str(repo_root / "Resources/Scripts/mkbootimg.py"),
            "--kernel", str(out_shimmed),
            "--ramdisk", str(repo_root / "Resources/ramdisk"),
            "--header_version", str(boot_hdr_ver),
            "-o", str(out_img),
        ],
        check=True,
    )
    for leftover in (bootshim_dir / "BootShim.elf", bootshim_dir / "BootShim.bin"):
        leftover.unlink(missing_ok=True)

    print("\n== build-piano-uefi: PASS")
    for p in (out_fd, out_shimmed, out_img):
        print(f"   {p.relative_to(repo_root)}  {p.stat().st_size} bytes  sha256={sha256_file(p)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
