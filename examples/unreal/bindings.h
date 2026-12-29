#pragma once
#include <cstdint>
// Implement these against the exact app's reviewed SDK/build. Deliberate empty
// defaults prevent a library match from being mistaken for UObject readiness.
namespace unreal_bindings {
inline bool ready() noexcept { return false; }
inline std::uintptr_t scalar_getter() noexcept { return 0; } // float(UObject*), exact native ABI
inline bool local_live_object(void*) noexcept { return false; }
}
