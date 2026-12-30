#pragma once
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <string>

namespace guest {
struct HookResult;
struct PointerHook {
    std::atomic<void*> original{};
    std::atomic<bool> active{};
    std::uintptr_t slot{},before{},replacement{};
};
// For a reviewed pointer-sized DATA slot and exact function ABI. The owner
// retains the slot image, original target and replacement for every live call.
// Restoring the slot does not reclaim saved pointers or establish quiescence.
HookResult install_pointer(PointerHook&,std::uintptr_t image_base,std::uintptr_t slot,
                           std::uintptr_t replacement,std::uintptr_t expected);
HookResult remove_pointer(PointerHook&);
bool release_pointer_quiescent(PointerHook&);
// One owner per address in this backend instance; no shared proxy chain. Keep both images resident and
// serialize their lifetime against install/remove. Call-original storage survives
// removal and must not be freed while a proxy or cached original can still run.
struct Hook {
    Hook() = default;
    Hook(const Hook&) = delete;
    Hook& operator=(const Hook&) = delete;
    std::atomic<void*> original{nullptr};
    std::atomic<bool> active{false};
    std::uintptr_t target{}, replacement{};
    std::uint32_t before{}, redirect{};
    void* allocation{};
    std::size_t allocation_size{};
};
struct HookResult {
    bool ok{};
    bool active{}; // Inspect even on failure: protection restoration can fail after a write.
    std::string message;
    explicit operator bool() const { return ok; }
};
HookResult install(Hook& hook, std::uintptr_t target, std::uintptr_t replacement,
                   std::uint32_t expected_instruction);
HookResult remove(Hook& hook);
// Explicit final cleanup after remove AND external proof no proxy/original is in flight.
// Ordinary feature toggles should retain the allocation and use an atomic setting gate.
bool release_quiescent(Hook& hook);
} // namespace guest
