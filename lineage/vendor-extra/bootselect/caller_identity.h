#pragma once

#include <sys/types.h>

#include <string_view>

namespace lindroid::bootselect {

inline constexpr char kSystemUiSidDomain[] = "u:r:platform_app:s0";
inline constexpr char kSystemUiUidName[] = "shared:android.uid.systemui";

// Identity rests on three facts the caller cannot forge: the uid comes from the
// binder driver, the name comes from PackageManager, and the permission is
// signature-level, so only a platform-signed package sharing android.uid.systemui
// can hold it.
//
// The caller's SELinux context is used only to tighten that further, and only
// when the kernel actually supplies one. Kernels without
// BINDER_TRANSACTION_SECCTX deliver no context, and AIBinder_getCallingSid()
// returns null even though AIBinder_setRequestingSid() is set before the
// service is registered. On the 6T's 4.9 kernel, requiring an exact context
// string therefore rejected the real SystemUI on every call. (The sm8150
// phones run 4.14; whether their binder delivers a context is to be measured.) Whether a context is
// delivered is decided by the driver and the target binder, never by the
// caller, so treating "absent" as "not checkable" is not attacker-controllable.
// The comparison is on the domain only: the MLS categories differ per app and
// per user.
inline bool authorizedSystemUiCaller(uid_t uid, std::string_view sid,
                                     std::string_view uidName, bool hasPermission) {
    if (uid == 0 || uid == 2000 || uidName != kSystemUiUidName || !hasPermission) {
        return false;
    }
    return sid.empty() || sid.substr(0, sizeof(kSystemUiSidDomain) - 1) == kSystemUiSidDomain;
}

}  // namespace lindroid::bootselect
