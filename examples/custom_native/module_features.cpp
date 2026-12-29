// Starter for a native app whose owner guarantees the library's process lifetime.
// Replace the two identities below with verified exports from that app's ABI.
#include "module_features.h"
#include "guest_library_watch.h"
#include "guest_hook.h"
#include <atomic>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace module_features {
namespace {
constexpr const char* library_name="libexample.so";
constexpr const char* function_name="example_compute"; // int(int), verified by the app owner
guest::LibraryWatch library;
guest::Hook hook;
std::atomic<std::uintptr_t> address{};
std::atomic<bool> ambiguous{};
std::atomic<bool> image_seen{};
std::atomic<float> multiplier{1};
int proxy(int input) {
    auto original=reinterpret_cast<int(*)(int)>(hook.original.load(std::memory_order_acquire));
    const int value=original(input);
    static const auto gate=runtime().gate("native_effect");
    return gate.active()?static_cast<int>(std::lround(value*multiplier.load())):value;
}
features::Result apply(const features::Settings& settings) {
    if(ambiguous.load()) return features::Result::fail("Ambiguous guest library; provide an exact path");
    if(auto error=library.failure();!error.empty()) return features::Result::fail(error);
    const bool seen=image_seen.load(std::memory_order_acquire);
    auto target=address.load(std::memory_order_acquire);
    if(!target) return seen?features::Result::fail("Verified library lacks the requested export"):
        features::Result::wait("Awaiting verified native export");
    multiplier.store(static_cast<float>(settings.number("multiplier",1)));
    if(!hook.active.load()) {
        std::uint32_t first; std::memcpy(&first,reinterpret_cast<void*>(target),4);
        auto result=guest::install(hook,target,reinterpret_cast<std::uintptr_t>(proxy),first);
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
    static features::Runtime instance({{"native_effect","",{},true,apply,remove}});
    return instance;
}
void start(const std::string&,const std::string&) {
    std::string error;
    if(!library.start(library_name,[](const auto& image) {
        ambiguous.store(image.ambiguous);
        address.store(image.valid?native_utils::resolve_export(image.base,function_name):0,std::memory_order_release);
        image_seen.store(true,std::memory_order_release);
        runtime().refresh();
    },error)) throw std::runtime_error(error);
}
} // namespace module_features
