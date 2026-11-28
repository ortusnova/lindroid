#include "bootselect_logic.h"
#include "caller_identity.h"
#include "mapping.h"
#include "restart_state.h"

#include <gtest/gtest.h>

#include <vector>

namespace lindroid::bootselect {

TEST(BootSelection, AuthorizesOnlyExactSystemUiIdentity) {
    constexpr char kSid[] = "u:r:platform_app:s0:c512,c768";
    EXPECT_TRUE(authorizedSystemUiCaller(10002, kSid, "shared:android.uid.systemui", true));
    EXPECT_FALSE(authorizedSystemUiCaller(0, kSid, "shared:android.uid.systemui", true));
    EXPECT_FALSE(authorizedSystemUiCaller(2000, kSid, "shared:android.uid.systemui", true));
    EXPECT_FALSE(authorizedSystemUiCaller(10002, "u:r:system_app:s0",
                                         "shared:android.uid.systemui", true));
    EXPECT_FALSE(authorizedSystemUiCaller(10002, kSid, "com.android.settings", true));
    EXPECT_FALSE(authorizedSystemUiCaller(10002, kSid, "shared:android.uid.systemui", false));

    // Kernels without BINDER_TRANSACTION_SECCTX deliver no caller context, so
    // AIBinder_getCallingSid() returns null even after
    // AIBinder_setRequestingSid(true). Measured on the 6T's 4.9 kernel:
    // uid=10170 name=shared:android.uid.systemui perm=1 sid=[].
    // An absent context cannot be forged by the caller -- the driver decides --
    // so identity still rests on the binder-supplied uid, the PackageManager
    // shared-user name, and a signature-level permission.
    EXPECT_TRUE(authorizedSystemUiCaller(10002, "", "shared:android.uid.systemui", true));
    EXPECT_FALSE(authorizedSystemUiCaller(10002, "", "com.android.settings", true));
    EXPECT_FALSE(authorizedSystemUiCaller(10002, "", "shared:android.uid.systemui", false));
    // Categories vary per app/user, so only the domain is compared.
    EXPECT_TRUE(authorizedSystemUiCaller(10002, "u:r:platform_app:s0:c9,c260",
                                         "shared:android.uid.systemui", true));
}

TEST(BootSelection, RejectsInvalidNamedTarget) {
    EXPECT_EQ(slotForOs("lineageos"), 0);
    EXPECT_EQ(slotForOs("linux"), 1);
    EXPECT_EQ(slotForOs("recovery"), -1);
}

TEST(BootSelection, PendingUnknownSurvivesDaemonRestartUntilDifferentBoot) {
    const std::string pending = serializePending("boot-a", 0, 1);
    EXPECT_EQ(pendingDisposition(pending, "boot-a", 0), PendingDisposition::Block);
    EXPECT_EQ(pendingDisposition(pending, "boot-b", 1), PendingDisposition::Clear);
}

TEST(BootSelection, InvalidAuthoritativeBootStateFailsClosed) {
    EXPECT_EQ(pendingDisposition("v1,boot-a,0,1", "boot-b", 2),
              PendingDisposition::Block);
    EXPECT_EQ(pendingDisposition("corrupt", "boot-b", 1), PendingDisposition::Block);
}

TEST(BootSelection, RejectsConcurrentRequestUntilKnownCompletion) {
    BusyGate gate;
    EXPECT_TRUE(gate.tryStart());
    EXPECT_FALSE(gate.tryStart());
    EXPECT_TRUE(gate.busy());
    gate.finish();
    EXPECT_FALSE(gate.busy());
}

TEST(BootSelection, RejectsLockedOrFailedCallback) {
    EXPECT_FALSE(callbackAllowsReboot(false, true));
    EXPECT_FALSE(callbackAllowsReboot(true, false));
    EXPECT_TRUE(callbackAllowsReboot(true, true));
}

TEST(BootSelection, RejectsInvalidHalAndUnavailableTarget) {
    EXPECT_TRUE(validHalState(true, 2, true, 0));
    EXPECT_FALSE(validHalState(false, 2, true, 0));
    EXPECT_FALSE(validHalState(true, 1, true, 0));
    EXPECT_FALSE(validHalState(true, 2, false, 0));
    EXPECT_FALSE(validHalState(true, 2, true, 2));
    EXPECT_TRUE(targetIsAvailable(true, true));
    EXPECT_FALSE(targetIsAvailable(false, true));
    EXPECT_FALSE(targetIsAvailable(true, false));
}

TEST(BootSelection, SelectionFailureDoesNotCallReboot) {
    int rebootCalls = 0;
    EXPECT_EQ(selectAndReboot(1, 0, [](int) { return false; }, [&] {
                  ++rebootCalls;
                  return RebootSubmission::Submitted;
              }), Result::SelectionFailed);
    EXPECT_EQ(rebootCalls, 0);
}

TEST(BootSelection, FailedCompensationIsReported) {
    int calls = 0;
    EXPECT_EQ(selectAndReboot(1, 0, [&](int) { return calls++ == 0; },
              [] { return RebootSubmission::Failed; }),
              Result::RebootFailedCompensationFailed);
}

TEST(BootSelection, SameOsStillSelects) {
    std::vector<int> selected;
    auto select = [&](int slot) {
        selected.push_back(slot);
        return true;
    };
    EXPECT_EQ(selectAndReboot(1, 1, select, [] { return RebootSubmission::Submitted; }),
              Result::Submitted);
    EXPECT_EQ(selected, std::vector<int>({1}));
}

TEST(BootSelection, FailedRebootCompensatesToRunningSlot) {
    std::vector<int> selected;
    EXPECT_EQ(selectAndReboot(1, 0, [&](int slot) {
                  selected.push_back(slot);
                  return true;
              }, [] { return RebootSubmission::Failed; }), Result::RebootFailedCompensated);
    EXPECT_EQ(selected, std::vector<int>({1, 0}));
}

TEST(BootSelection, UnknownRebootOutcomeDoesNotRaceCompensation) {
    std::vector<int> selected;
    EXPECT_EQ(selectAndReboot(1, 0, [&](int slot) {
                  selected.push_back(slot);
                  return true;
              }, [] { return RebootSubmission::Unknown; }), Result::RebootOutcomeUnknown);
    EXPECT_EQ(selected, std::vector<int>({1}));
}

}  // namespace lindroid::bootselect
