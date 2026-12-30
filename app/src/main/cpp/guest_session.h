#pragma once

#include "il2cpp_runtime.h"
#include "native_utils.h"
#include <algorithm>
#include <cstring>
#include <dlfcn.h>
#include <mutex>

namespace guest {
// An explicit guest-image lifetime, pinned where the loader namespace allows it.
// Cross-namespace exports use checked ELF tables; the owning adapter must then
// keep the engine resident and retire before shutdown. The adapter supplies its own engine
// readiness event; finding an ELF does not prove that managed code is initialized.
// Quiesce users before destruction. Keep this object alive as long as any Runtime,
// Class, Method, Field, Root or function pointer obtained from it is in use.
class Session {
public:
    il2cpp::Runtime runtime;
    Session() = default;
    Session(const Session&) = delete;
    Session& operator=(const Session&) = delete;
    ~Session() {
        runtime.invalidate();
        if (handle_) dlclose(handle_);
    }
    il2cpp::Result<bool> bind(const char* library) {
        if (bound_) return {false, "Guest session already bound; use a new lifetime"};
        image_ = native_utils::find_module_info(library);
        if (!image_.valid) return {false, image_.ambiguous ? "Ambiguous guest image" : "Guest image absent"};
        handle_ = dlopen(image_.path.c_str(), RTLD_NOW | RTLD_NOLOAD);
        bound_ = true;
        ranges_ = native_utils::process_ranges();
        return bind_api(false);
    }
    // A retained engine image can start a new managed epoch after an explicit
    // successful drain. The owning engine lifecycle keeps this image resident.
    il2cpp::Result<bool> rebind_retained() {
        if (!bound_ || runtime.ready()) return {false,"Retire and drain the current guest epoch first"};
        const auto current=native_utils::find_module_info(image_.path.c_str());
        if (!current.valid || current.base!=image_.base || current.path!=image_.path)
            return {false,"Guest engine image changed; a fresh image owner is required"};
        { std::lock_guard lock(mutex_); ranges_=native_utils::process_ranges(); }
        return bind_api(true);
    }
private:
    il2cpp::Result<bool> bind_api(bool retained) {
        il2cpp::Environment environment{this,
            [](void* p, const char* name) { return static_cast<Session*>(p)->symbol(name); },
            [](void* p, std::uintptr_t pc) { return static_cast<Session*>(p)->code(pc); },
            [](void* p, std::uintptr_t ptr, std::uintptr_t* value) {
                return static_cast<Session*>(p)->read_pointer(ptr, value);
            }};
        return retained?runtime.rebind_retained(environment):runtime.bind(environment);
    }
public:
    const native_utils::ModuleInfo& image() const { return image_; }
    bool pinned() const { return handle_ != nullptr; }
    std::uintptr_t symbol(const char* name) const {
        if (!bound_ || !name || !*name) return 0;
        return native_utils::resolve_export(image_.base, name);
    }
    bool code(std::uintptr_t address) {
        if (address & 3) return false;
        // Guest PF_X records ARM execution permission. Host /proc maps may show
        // r-- because the translator executes different x86_64 instructions.
        const bool guest_code = std::any_of(image_.ranges.begin(), image_.ranges.end(), [&](const auto& r) {
            return r.executable && r.contains(address, 4);
        });
        return guest_code && readable(address, 4);
    }
    bool read_pointer(std::uintptr_t address, std::uintptr_t* value) {
        if (!value || address % alignof(std::uintptr_t) || !readable(address, sizeof(*value))) return false;
        std::memcpy(value, reinterpret_cast<const void*>(address), sizeof(*value));
        return true;
    }
private:
    bool readable(std::uintptr_t address, std::size_t size) {
        std::lock_guard lock(mutex_);
        auto found = [&] { return std::any_of(ranges_.begin(), ranges_.end(), [&](const auto& r) {
            return r.readable && r.contains(address, size);
        }); };
        if (found()) return true;
        ranges_ = native_utils::process_ranges();
        return found();
    }
    void* handle_{};
    bool bound_{};
    native_utils::ModuleInfo image_;
    std::vector<native_utils::MemoryRange> ranges_;
    std::mutex mutex_;
};
} // namespace guest
