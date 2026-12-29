// Owned host acceptance adapter: same function and settings as direct ARM.
#include "module_features.h"
#include "guest_library_watch.h"
#include "guest_hook.h"
#include <atomic>
#include <cmath>
#include <cstring>
namespace module_features {
namespace {
guest::LibraryWatch library;
guest::Hook hook;
std::atomic<std::uintptr_t> target{};
std::atomic<float> multiplier{1};
int proxy(int input) {
    auto original=reinterpret_cast<int(*)(int)>(hook.original.load());
    int value=original(input);
    static const auto gate=runtime().gate("fixture_effect");
    return gate.active()?static_cast<int>(std::lround(value*multiplier.load())):value;
}
features::Result apply(const features::Settings& settings) {
    auto address=target.load();
    if(!address) return features::Result::wait("Awaiting owned host library");
    multiplier.store(static_cast<float>(settings.number("multiplier",1)));
    if(!hook.active.load()) {
        std::uint32_t first; std::memcpy(&first,reinterpret_cast<void*>(address),4);
        auto result=guest::install(hook,address,reinterpret_cast<std::uintptr_t>(proxy),first);
        if(!result) return features::Result::fail(result.message);
    }
    return features::Result::ready();
}
features::Result remove() {
    auto result=guest::remove(hook);
    return result?features::Result::ready():features::Result::fail(result.message);
}
}
features::Runtime& runtime() {
    static features::Runtime instance({
        {"fixture_prerequisite","qa_prerequisite",{},false,
         [](const auto&) { return features::Result::ready(); },[] { return features::Result::ready(); }},
        {"fixture_effect","",{"fixture_prerequisite"},true,apply,remove}
    });
    return instance;
}
void start(const std::string&, const std::string&) {
    std::string error;
    if(!library.start("libfixture_host.so",[](const auto& image) {
        target.store(image.valid?native_utils::resolve_export(image.base,"fixture_compute"):0);
        runtime().refresh();
    },error)) throw std::runtime_error(error);
}
} // namespace module_features
