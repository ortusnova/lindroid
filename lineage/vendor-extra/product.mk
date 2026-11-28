# Local additions to the LineageOS product. build.sh copies this directory to
# vendor/extra in the tree; vendor/lineage/config/common.mk inherits
# vendor/extra/product.mk when it exists. That is LineageOS's sanctioned hook,
# so nothing upstream is modified and a re-lock never carries a patch.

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
