##
# Raw files (panel XML, configs, logo, ...) extracted from the device firmware
#   /Users/lihaisong/Desktop/data/miui/piano_images_OS4.0.5.0.XPYCNXM_17.0/images/uefi.elf
# by tools/extract-qcom-dxe.py into Binaries/piano/RawFiles/.
# The generated manifest is Binaries/piano/RAW.inc (not committed). This wrapper is
# included from piano.fdf only when QCOM_DXE == TRUE.
##
!if $(QCOM_DXE) == TRUE
  !include Binaries/piano/RAW.inc
!endif
