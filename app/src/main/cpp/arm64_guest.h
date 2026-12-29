#pragma once

#include <link.h>
#include <cstdint>
#include <string>
#include <string_view>

#if TEMPLATE_VERBOSE_LOGS
#include <android/trace.h>
#include <atomic>
#include <cstdio>
#include <dlfcn.h>
#endif

#if !defined(__aarch64__)
#error "ARM64 guest support requires an AArch64 target"
#endif

namespace guest {
static_assert(sizeof(void*) == 8);

enum class Presence : std::uint8_t { absent, present, ambiguous };

// Read-only snapshot of the guest linker's loaded images. No handles or borrowed names
// escape the callback. Presence alone never establishes engine or object lifetime.
inline Presence library_presence(std::string_view name) noexcept {
    if (name.empty()) return Presence::absent;
    struct Query {
        std::string_view name;
        bool basename;
        unsigned matches{};
    } query{name, name.find('/') == std::string_view::npos};
    dl_iterate_phdr([](dl_phdr_info* image, std::size_t, void* data) {
        auto& q = *static_cast<Query*>(data);
        if (!image->dlpi_name) return 0;
        std::string_view path(image->dlpi_name);
        if (q.basename) {
            const auto slash = path.rfind('/');
            if (slash != std::string_view::npos) path.remove_prefix(slash + 1);
        }
        if (path != q.name) return 0;
        if (++q.matches == 2) return 1;
        return 0;
    }, &query);
    if (query.matches == 0) return Presence::absent;
    return query.matches == 1 ? Presence::present : Presence::ambiguous;
}

// The address belongs to this ELF, even if the VM reports a translated architecture.
// Keep the release path free of address collection, tracing and linker queries.
#if TEMPLATE_VERBOSE_LOGS
inline std::atomic<std::uintptr_t> startup_pc{};

class StartupTrace {
public:
    StartupTrace() {
        const void* marker;
        asm volatile("adr %0, ." : "=r"(marker));
        Dl_info image{};
        if (dladdr(marker, &image) && image.dli_fbase) {
            const auto pc = reinterpret_cast<std::uintptr_t>(marker);
            const auto base = reinterpret_cast<std::uintptr_t>(image.dli_fbase);
            if (pc > base) startup_pc.store(pc - base, std::memory_order_relaxed);
        }
        ATrace_beginSection("ARM64 module startup");
    }
    ~StartupTrace() { ATrace_endSection(); }
    StartupTrace(const StartupTrace&) = delete;
    StartupTrace& operator=(const StartupTrace&) = delete;
};
#endif

inline std::string status() {
    std::string result = "Native helpers: available\nABI: arm64-v8a (64-bit JNI)";
#if TEMPLATE_VERBOSE_LOGS
    if (auto offset = startup_pc.load(std::memory_order_relaxed)) {
        char text[48];
        std::snprintf(text, sizeof(text), "\nStartup guest PC: 0x%lx", static_cast<unsigned long>(offset));
        result += text;
    }
#endif
    return result;
}
} // namespace guest
