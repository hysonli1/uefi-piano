##
#  Copyright (c) 2011 - 2022, ARM Limited. All rights reserved.
#  Copyright (c) 2014, Linaro Limited. All rights reserved.
#  Copyright (c) 2015 - 2020, Intel Corporation. All rights reserved.
#  Copyright (c) 2018, Bingxing Wang. All rights reserved.
#  Copyright (c) Microsoft Corporation.
#
#  SPDX-License-Identifier: BSD-2-Clause-Patent
##
#  pianoPkg - Xiaomi Pad 8 Pro (piano, SM8750 / Sun v2, 12G+256G) platform package.
#  Board-specific memory/configuration maps come from the piano native xbl_config
#  (MemoryMapLib.c / ConfigurationMapLib.c). The QCOM DXE switch controls whether the
#  device-specific drivers extracted from the stock uefi.elf are linked in.

################################################################################
#
# Defines Section - statements that will be processed to create a Makefile.
#
################################################################################
[Defines]
  PLATFORM_NAME                  = piano
  PLATFORM_GUID                  = 6D3E1C62-5B7F-4E3A-9B0C-2A71F4C8D915
  PLATFORM_VERSION               = 0.1
  DSC_SPECIFICATION              = 0x00010005
  OUTPUT_DIRECTORY               = Build/pianoPkg
  SUPPORTED_ARCHITECTURES        = AARCH64
  BUILD_TARGETS                  = RELEASE|DEBUG
  SKUID_IDENTIFIER               = DEFAULT
  FLASH_DEFINITION               = pianoPkg/piano.fdf
  USE_CUSTOM_DISPLAY_DRIVER      = 0

  #
  # Qualcomm drivers extracted from the stock piano uefi.elf
  #   /Users/lihaisong/Desktop/data/miui/piano_images_OS4.0.5.0.XPYCNXM_17.0/images/uefi.elf
  # into Binaries/piano/ (see README.md "QCOM_DXE extraction"). FALSE builds a generic
  # EDK2 firmware without the proprietary DXE blobs, for bring-up.
  #
!ifndef QCOM_DXE
  DEFINE QCOM_DXE                = FALSE
!endif

  #
  # 0 = SM8750-AB
  # 1 = SM8750-3-AB
  # 2 = SM8750-AC
  #
  SOC_TYPE                       = 0

!include PakalaPkg/PakalaPkg.dsc.inc

[PcdsFixedAtBuild]
  #
  # DDR Memory (low 2 GiB DRAM window; the 12G XNU window is 0x8C0000000..0xB00000000)
  #
  gArmTokenSpaceGuid.PcdSystemMemoryBase|0x80000000

  #
  # UEFI Stack (from MemoryMapLib "UEFI_Stack" @ 0xA760D000 + 0x40000)
  #
  gArmPlatformTokenSpaceGuid.PcdCPUCoresStackBase|0xA760D000
  gArmPlatformTokenSpaceGuid.PcdCPUCorePrimaryStackSize|0x40000

  #
  # SMBIOS
  #
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemManufacturer|"Xiaomi"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemModel|"Pad 8 Pro"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailModel|"piano"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemRetailSku|"25091RP04C"
  gSiliciumPkgTokenSpaceGuid.PcdSmbiosSystemBoardModel|"piano"

  #
  # Simple Frame Buffer (piano: 3200 x 2136, 32 bpp)
  #
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferWidth|3200
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferHeight|2136
  gSiliciumPkgTokenSpaceGuid.PcdFrameBufferColorDepth|32

  #
  # Platform PEI
  #
  gQcomPkgTokenSpaceGuid.PcdPlatformType|"LA"

[LibraryClasses]
  #
  # Memory Libraries (piano native xbl_config memory map)
  #
  MemoryMapLib|pianoPkg/Library/MemoryMapLib/MemoryMapLib.inf

  #
  # QCOM Libraries (piano native UEFI DT configuration map)
  #
  ConfigurationMapLib|pianoPkg/Library/ConfigurationMapLib/ConfigurationMapLib.inf

!ifdef UNIXNU
  HobLib|MdePkg/Library/DxeHobLib/DxeHobLib.inf
  FdtLib|MdePkg/Library/BaseFdtLib/BaseFdtLib.inf
!endif

[Components]
!ifdef UNIXNU
  UniXNUPkg/Application/UniXNU/UniXNU.inf
  UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf
  UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf
  DarwinBootPkg/Driver/DarwinBoot.inf
!endif

  #
  # ACPI Tables (pending)
  #
  #piano/AcpiTables.inf
