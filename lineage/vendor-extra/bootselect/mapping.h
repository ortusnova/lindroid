#pragma once

#include <string_view>

namespace lindroid::bootselect {

inline constexpr int kLineageOs = 0;
inline constexpr int kLinux = 1;

inline int slotForOs(std::string_view osId) {
    if (osId == "lineageos") return kLineageOs;
    if (osId == "linux") return kLinux;
    return -1;
}

}  // namespace lindroid::bootselect
