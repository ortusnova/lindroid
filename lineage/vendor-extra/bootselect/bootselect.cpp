#define LOG_TAG "lindroid-bootselect"

// Persistent OS selection for dual-boot phones: LineageOS on slot a, Linux on
// slot b. Ported from the OnePlus 6T (LineageOS 20, HIDL boot HAL
// android.hardware.boot@1.0) to LineageOS 24, whose sm8150 tree ships the
// AIDL boot HAL (android.hardware.boot-service.qti).

#include <aidl/android/hardware/boot/IBootControl.h>
#include <aidl/org/lindroid/dualboot/BnBootSelection.h>
#include <android/binder_ibinder.h>
#include <android/binder_ibinder_platform.h>
#include <android/binder_manager.h>
#include <android/binder_process.h>
#include <android/content/pm/IPackageManagerNative.h>
#include <android-base/file.h>
#include <android-base/properties.h>
#include <android-base/strings.h>
#include <binder/IServiceManager.h>
#include <binder/PermissionCache.h>
#include <log/log.h>

#include <memory>
#include <string>
#include <vector>

#include "bootselect_logic.h"
#include "caller_identity.h"
#include "mapping.h"
#include "restart_state.h"

namespace {

using aidl::android::hardware::boot::IBootControl;
using aidl::org::lindroid::dualboot::BnBootSelection;
using aidl::org::lindroid::dualboot::ILocalReboot;
using android::PermissionCache;
using android::String16;
using android::content::pm::IPackageManagerNative;
using lindroid::bootselect::authorizedSystemUiCaller;
using lindroid::bootselect::BusyGate;
using lindroid::bootselect::callbackAllowsReboot;
using lindroid::bootselect::kLineageOs;
using lindroid::bootselect::kLinux;
using lindroid::bootselect::PendingDisposition;
using lindroid::bootselect::pendingDisposition;
using lindroid::bootselect::RebootSubmission;
using lindroid::bootselect::Result;
using lindroid::bootselect::selectAndReboot;
using lindroid::bootselect::serializePending;
using lindroid::bootselect::slotForOs;
using lindroid::bootselect::targetIsAvailable;
using lindroid::bootselect::validHalState;

constexpr char kPermission[] = "org.lindroid.permission.SWITCH_OS";
constexpr char kServiceName[] = "org.lindroid.BootSelection";
constexpr char kPendingProperty[] = "persist.sys.lindroid.bootselect.pending";
constexpr char kBootIdPath[] = "/proc/sys/kernel/random/boot_id";

std::string resultName(Result result) {
    switch (result) {
        case Result::Submitted: return "submitted";
        case Result::SelectionFailed: return "selection-failed";
        case Result::RebootFailedCompensated: return "reboot-failed-compensated";
        case Result::RebootFailedCompensationFailed:
            return "reboot-failed-compensation-failed";
        case Result::RebootOutcomeUnknown: return "reboot-outcome-unknown";
    }
    return "reboot-outcome-unknown";
}

// The boot HAL, or null. Looked up only when declared in the VINTF manifest,
// so a device without it fails fast instead of blocking the caller.
std::shared_ptr<IBootControl> bootHal() {
    const std::string instance = std::string(IBootControl::descriptor) + "/default";
    if (!AServiceManager_isDeclared(instance.c_str())) return nullptr;
    return IBootControl::fromBinder(
            ndk::SpAIBinder(AServiceManager_waitForService(instance.c_str())));
}

// Slot count and current slot, valid only for a two-slot device.
bool halState(const std::shared_ptr<IBootControl>& hal, int32_t* count, int32_t* current) {
    if (hal == nullptr) return false;
    const bool countOk = hal->getNumberSlots(count).isOk();
    const bool currentOk = hal->getCurrentSlot(current).isOk();
    return validHalState(countOk, countOk ? static_cast<uint32_t>(*count) : 0,
                         currentOk, currentOk ? static_cast<uint32_t>(*current) : 0);
}

bool slotBootable(const std::shared_ptr<IBootControl>& hal, int32_t slot) {
    bool bootable = false;
    const bool ok = hal != nullptr && hal->isSlotBootable(slot, &bootable).isOk();
    return targetIsAvailable(ok, bootable);
}

class BootSelection final : public BnBootSelection {
  public:
    ndk::ScopedAStatus getStatus(std::string* status) override {
        if (!authorized()) return securityError();
        auto hal = bootHal();
        int32_t count = 0;
        int32_t current = -1;
        const bool valid = halState(hal, &count, &current);
        // Not `linux`: the toolchain predefines it as a macro (= 1).
        const bool lineageAvailable = valid && slotBootable(hal, kLineageOs);
        const bool linuxAvailable = valid && slotBootable(hal, kLinux);
        *status = std::string("{\"running_os\":\"") + runningOs(valid, current) +
                "\",\"lineageos_available\":" + (lineageAvailable ? "true" : "false") +
                ",\"linux_available\":" + (linuxAvailable ? "true" : "false") +
                ",\"busy\":" + (isBusy(valid ? current : -1) ? "true" : "false") + "}";
        return ndk::ScopedAStatus::ok();
    }

    ndk::ScopedAStatus requestReboot(
            const std::string& osId, const std::shared_ptr<ILocalReboot>& localReboot,
            std::string* result) override {
        if (!authorized()) return securityError();
        const int target = slotForOs(osId);
        if (target < 0 || localReboot == nullptr) {
            *result = "invalid-target";
            return ndk::ScopedAStatus::ok();
        }

        auto hal = bootHal();
        int32_t count = 0;
        int32_t current = -1;
        const bool valid = halState(hal, &count, &current);
        if (hasPendingReboot(valid ? current : -1)) {
            *result = "busy";
            return ndk::ScopedAStatus::ok();
        }
        if (!busy_.tryStart()) {
            *result = "busy";
            return ndk::ScopedAStatus::ok();
        }

        bool unlocked = false;
        ndk::ScopedAStatus callback = localReboot->isUnlockedAndRebootAllowed(&unlocked);
        if (!callbackAllowsReboot(callback.isOk(), unlocked)) return finish("locked");
        if (!valid) return finish("hal-unavailable");
        if (!slotBootable(hal, target)) return finish("target-unavailable");

        const std::string id = bootId();
        if (id.empty() || !android::base::SetProperty(kPendingProperty,
                serializePending(id, current, target))) {
            return finish("state-unavailable");
        }

        auto select = [&](int slot) { return hal->setActiveBootSlot(slot).isOk(); };
        auto reboot = [&]() {
            ndk::ScopedAStatus submission = localReboot->rebootNormally();
            if (submission.isOk()) return RebootSubmission::Submitted;
            if (submission.getExceptionCode() == EX_SERVICE_SPECIFIC ||
                    submission.getExceptionCode() == EX_SECURITY ||
                    submission.getExceptionCode() == EX_ILLEGAL_STATE) {
                return RebootSubmission::Failed;
            }
            return RebootSubmission::Unknown;
        };

        Result sequence = selectAndReboot(target, current, select, reboot);
        *result = resultName(sequence);
        if (sequence == Result::SelectionFailed || sequence == Result::RebootFailedCompensated) {
            if (!android::base::SetProperty(kPendingProperty, "")) {
                *result = "reboot-state-unknown";
                return ndk::ScopedAStatus::ok();
            }
            busy_.finish();
        }
        return ndk::ScopedAStatus::ok();
    }

  private:
    static bool authorized() {
        const uid_t uid = AIBinder_getCallingUid();
        const char* sid = AIBinder_getCallingSid();
        return authorizedSystemUiCaller(uid, sid == nullptr ? "" : sid, uidName(uid),
                PermissionCache::checkCallingPermission(String16(kPermission)));
    }

    static std::string uidName(uid_t uid) {
        auto manager = android::defaultServiceManager();
        if (manager == nullptr) return {};
        auto binder = manager->checkService(String16("package_native"));
        if (binder == nullptr) return {};
        auto packages = android::interface_cast<IPackageManagerNative>(binder);
        if (packages == nullptr) return {};
        std::vector<std::string> names;
        if (!packages->getNamesForUids({static_cast<int>(uid)}, &names).isOk() ||
                names.size() != 1) {
            return {};
        }
        return names[0];
    }

    static ndk::ScopedAStatus securityError() {
        return ndk::ScopedAStatus::fromExceptionCodeWithMessage(
                EX_SECURITY, "Only platform SystemUI may select an OS");
    }

    static std::string bootId() {
        std::string id;
        if (!android::base::ReadFileToString(kBootIdPath, &id)) return {};
        return android::base::Trim(id);
    }

    // currentSlot is -1 when the HAL state is not valid.
    static bool hasPendingReboot(int currentSlot) {
        const std::string pending = android::base::GetProperty(kPendingProperty, "");
        const PendingDisposition disposition = pendingDisposition(pending, bootId(), currentSlot);
        if (disposition == PendingDisposition::Clear) {
            return !android::base::SetProperty(kPendingProperty, "");
        }
        return disposition == PendingDisposition::Block;
    }

    bool isBusy(int currentSlot) const { return busy_.busy() || hasPendingReboot(currentSlot); }

    ndk::ScopedAStatus finish(const char* value) {
        busy_.finish();
        return ndk::ScopedAStatus::fromServiceSpecificErrorWithMessage(1, value);
    }

    static std::string runningOs(bool valid, int32_t current) {
        if (!valid) return "unknown";
        if (current == kLineageOs) return "lineageos";
        if (current == kLinux) return "linux";
        return "unknown";
    }

    BusyGate busy_;
};

}  // namespace

int main() {
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    ABinderProcess_startThreadPool();
    auto service = ndk::SharedRefBase::make<BootSelection>();
    AIBinder_setRequestingSid(service->asBinder().get(), true);
    binder_status_t status = AServiceManager_addService(service->asBinder().get(), kServiceName);
    if (status != STATUS_OK) {
        ALOGE("failed to register service: %d", status);
        return 1;
    }
    ABinderProcess_joinThreadPool();
    return 1;
}
