# uefi-piano

UEFI firmware repository for the **Xiaomi Pad 8 Pro** (codename `piano`), built on top of the
[Project-Silicium/Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium) baseline.

## Target hardware

| Item | Value |
| --- | --- |
| Device | Xiaomi Pad 8 Pro (`piano`) |
| SoC | Qualcomm SM8750 (Snapdragon 8 Elite), `Silicon/Qualcomm/PakalaPkg` |
| Memory / Storage | 12 GB RAM + 256 GB UFS |

## Upstream baseline

- Remote: `upstream` → `https://github.com/Project-Silicium/Mu-Silicium.git` (no `origin` remote; the local
  `main` branch does not track any remote branch, to avoid accidental pushes upstream).
- Baseline commit: `afbb34fc538b63ded6b767e644f800c55313e854` (upstream `main` at clone time).

## Repository status

- `Silicon/Qualcomm/PakalaPkg` (SM8750 SoC package) is present in the upstream tree.
- `Platforms/Xiaomi/pianoPkg/` is currently a placeholder (`.gitkeep`); the real platform package
  (`piano.dsc` / `piano.fdf` / `piano.dec`, drivers, libraries) is yet to be added.
- Submodules initialized with `--depth 1` at the commits recorded by the baseline:

  | Submodule | URL | Commit |
  | --- | --- | --- |
  | `Common/Mu` | microsoft/mu_plus | `e9bae897ea93e43cec6cc8a98d490b4b48adce48` |
  | `Common/Mu_OEM_Sample` | microsoft/mu_oem_sample | `9b94609629aa407ee35dd94149529e6b75818677` |
  | `Mu_Basecore` | microsoft/mu_basecore | `e6a6ed8c952a8562f220365c5a45259b2b105657` |
  | `Silicium-ACPI` | Project-Silicium/Silicium-ACPI | `5c65aab91a82952b5556adc38733096f120ac35e` |
  | `Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl` | openssl/openssl | `67b5686b4419b4cb8caa502711c41815f5279751` |
  | `Binaries` | Project-Silicium/Device-Binaries | `8a0af9f69b01d126f016753f8909bf2d5b4ed3b0` |

### `Binaries` submodule

`Binaries` was initialized successfully (shallow clone, ~600 MB on disk). However, the pinned
upstream commit does **not** contain a `piano/` device directory. The Qualcomm DXE binaries required
by `piano` (device-specific drivers/firmware blobs) must be prepared separately, either dumped from a
real device or taken from the reference repository `refs/tablets/piano-uefi` (`uefi/Binaries/piano`),
before `Binaries` can be used for an actual build.

## Roadmap

- **`Platforms/Xiaomi/pianoPkg`** — platform package for `piano`: DSC/FDF/DEC, board-specific
  libraries and drivers (display, touch, storage, USB, etc.), ACPI/SMBIOS descriptions.
- **UniXNU integration** — integrate the UniXNU project's `UniXNUPkg` and `DarwinBoot` with `pianoPkg`
  so the firmware can boot Darwin/macOS on this tablet.

## Building

See [Building.md](Building.md) and [Status.md](Status.md) from upstream. The repository was cloned
in full; only the submodules above were fetched shallowly.

## Credits & license

Upstream credits (Microsoft Project Mu, WOA-Project, Project Aloha, etc.) and the original
BSD-2-Clause / GPLv2 licensing terms from Mu-Silicium apply; see [LICENSE](LICENSE).
