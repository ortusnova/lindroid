# Local additions to the LineageOS product. build.sh copies this directory to
# vendor/extra in the tree; vendor/lineage/config/common.mk inherits
# vendor/extra/product.mk when it exists. That is LineageOS's sanctioned hook,
# so nothing upstream is modified and a re-lock never carries a patch.

# Dual-boot OS selection (vendor/extra/bootselect): a system_ext service that
# sets the active slot through the boot HAL for the SystemUI power menu.
# In every build, stock and developer alike.
PRODUCT_SOONG_NAMESPACES += vendor/extra/bootselect
PRODUCT_PACKAGES += lindroid-bootselect
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += vendor/extra/bootselect/sepolicy
# The Linux OS's name in the power menu ("Restart into postmarketOS"). Both
# phones lindroid builds LineageOS for (guacamole, hotdog) run postmarketOS.
LINDROID_LINUX_NAME ?= postmarketOS
PRODUCT_SYSTEM_EXT_PROPERTIES += ro.lindroid.linux_name=$(LINDROID_LINUX_NAME)

# Developer mode, gated on LINDROID_DEVELOPER_MODE, which build.sh exports
# only for `build DEVICE --developer`. All or nothing: a half-developer image
# is the confusing kind.
#
# build.sh also selects the userdebug variant and defines WITH_ADB_INSECURE,
# LineageOS's own switch (vendor/lineage/config/common.mk). On lineage-24.0
# a userdebug build WITHOUT it sets PRODUCT_NOT_DEBUGGABLE_IN_USERDEBUG, so
# ro.debuggable=0; with it, ro.debuggable=1 and ro.adb.secure=0. Setting
# ro.adb.secure here as well would be a duplicate sysprop assignment, which
# the build rejects.
ifeq ($(LINDROID_DEVELOPER_MODE),true)
PRODUCT_SOONG_NAMESPACES += vendor/extra/developer-mode
PRODUCT_PACKAGES += developer-mode
PRODUCT_SYSTEM_DEFAULT_PROPERTIES += persist.sys.usb.config=adb
endif

# MindTheGapps, baked in rather than flashed afterwards: a flashed package
# lives inside system/product, which every `lindroid flash` rewrites from
# super.img. build.sh unpacks the pinned zip into vendor/gapps and generates
# this file, so the payload is part of the image for both guacamole and
# hotdog. Absent for a tree that has not run the GApps step.
-include vendor/gapps/gapps.mk
