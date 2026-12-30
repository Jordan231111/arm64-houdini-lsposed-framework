// Compiled only into the generated, owned QA module.
#include "module_features.h"
#include "library_observer.h"
#include <shadowhook.h>
#include <atomic>
#include <cmath>

namespace module_features {
namespace {
native_runtime::LibraryObserver library;
std::atomic<std::uintptr_t> address{0};
std::atomic<float> multiplier{1};
void* stub{};

int compute_proxy(int value) {
    SHADOWHOOK_STACK_SCOPE();
    const int original = SHADOWHOOK_CALL_PREV(compute_proxy, value);
    static const auto gate = runtime().gate("fixture_effect");
    return gate.active() ? static_cast<int>(std::lround(original * multiplier.load())) : original;
}
features::Result apply(const features::Settings& settings) {
    const auto target = address.load(std::memory_order_acquire);
    if (!target) return features::Result::wait("Awaiting owned host library");
    multiplier.store(static_cast<float>(settings.number("multiplier", 1)));
    if (!stub) {
        void* original{};
        stub = shadowhook_hook_sym_addr_2(reinterpret_cast<void*>(target),
                reinterpret_cast<void*>(compute_proxy), &original, SHADOWHOOK_HOOK_WITH_SHARED_MODE);
    }
    return stub ? features::Result::ready() : features::Result::fail("Fixture hook installation failed");
}
features::Result remove() {
    if (stub && shadowhook_unhook(stub)) return features::Result::fail("Fixture unhook failed");
    stub = nullptr;
    return features::Result::ready();
}
}
features::Runtime& runtime() {
    static features::Runtime instance({
        {"fixture_prerequisite", "qa_prerequisite", {}, false,
            [](const auto&) { return features::Result::ready(); }, [] { return features::Result::ready(); }},
        {"fixture_effect", "", {"fixture_prerequisite"}, true, apply, remove}
    });
    return instance;
}
void start(const std::string&, const std::string&) {
    std::string error;
    if (!library.start("libfixture_host.so", [](const auto& image) {
            address.store(image.valid ? native_utils::resolve_export(image.base, "fixture_compute") : 0,
                    std::memory_order_release);
            runtime().refresh();
        }, [] { runtime().retire(); }, error)) throw std::runtime_error(error);
}
}
