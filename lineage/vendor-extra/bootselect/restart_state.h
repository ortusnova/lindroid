#pragma once

#include <charconv>
#include <string>
#include <string_view>

namespace lindroid::bootselect {

enum class PendingDisposition { None, Block, Clear };

inline std::string serializePending(std::string_view bootId, int running, int target) {
    return "v1," + std::string(bootId) + "," + std::to_string(running) + "," +
            std::to_string(target);
}

inline bool parseSlot(std::string_view value, int* slot) {
    const auto result = std::from_chars(value.data(), value.data() + value.size(), *slot);
    return result.ec == std::errc() && result.ptr == value.data() + value.size() &&
            (*slot == 0 || *slot == 1);
}

inline PendingDisposition pendingDisposition(std::string_view encoded,
                                             std::string_view currentBootId,
                                             int currentSlot) {
    if (encoded.empty()) return PendingDisposition::None;
    const size_t first = encoded.find(',');
    const size_t second = encoded.find(',', first == std::string_view::npos ? first : first + 1);
    const size_t third = encoded.find(',', second == std::string_view::npos ? second : second + 1);
    if (first == std::string_view::npos || second == std::string_view::npos ||
            third == std::string_view::npos || encoded.find(',', third + 1) != std::string_view::npos ||
            encoded.substr(0, first) != "v1") {
        return PendingDisposition::Block;
    }
    const std::string_view recordedBootId = encoded.substr(first + 1, second - first - 1);
    int running = -1;
    int target = -1;
    if (recordedBootId.empty() || currentBootId.empty() ||
            !parseSlot(encoded.substr(second + 1, third - second - 1), &running) ||
            !parseSlot(encoded.substr(third + 1), &target)) {
        return PendingDisposition::Block;
    }
    if (recordedBootId == currentBootId) return PendingDisposition::Block;
    return currentSlot == 0 || currentSlot == 1 ? PendingDisposition::Clear
                                                : PendingDisposition::Block;
}

}  // namespace lindroid::bootselect
