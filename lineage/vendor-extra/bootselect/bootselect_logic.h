#pragma once

#include <atomic>
#include <cstdint>

namespace lindroid::bootselect {

enum class RebootSubmission { Submitted, Failed, Unknown };
enum class Result {
    Submitted,
    SelectionFailed,
    RebootFailedCompensated,
    RebootFailedCompensationFailed,
    RebootOutcomeUnknown,
};

class BusyGate {
  public:
    bool tryStart() {
        bool expected = false;
        return busy_.compare_exchange_strong(expected, true);
    }

    void finish() { busy_.store(false); }
    bool busy() const { return busy_.load(); }

  private:
    std::atomic<bool> busy_{false};
};

inline bool callbackAllowsReboot(bool callbackOk, bool unlocked) {
    return callbackOk && unlocked;
}

inline bool validHalState(bool countOk, uint32_t count, bool currentOk, uint32_t current) {
    return countOk && count == 2 && currentOk && current < 2;
}

inline bool targetIsAvailable(bool callOk, bool bootable) {
    return callOk && bootable;
}

template <typename Select, typename Reboot>
Result selectAndReboot(int target, int running, Select select, Reboot reboot) {
    if (!select(target)) return Result::SelectionFailed;
    switch (reboot()) {
        case RebootSubmission::Submitted:
            return Result::Submitted;
        case RebootSubmission::Unknown:
            return Result::RebootOutcomeUnknown;
        case RebootSubmission::Failed:
            return select(running) ? Result::RebootFailedCompensated
                                   : Result::RebootFailedCompensationFailed;
    }
    return Result::RebootOutcomeUnknown;
}

}  // namespace lindroid::bootselect
