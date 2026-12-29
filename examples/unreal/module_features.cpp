// Optional Unreal integration boundary. Requires an app-specific SDK adapter.
#include "bindings.h"
#include "module_features.h"
#include "guest_hook.h"
#include <atomic>
#include <cstring>
namespace module_features {
namespace {
guest::Hook hook;
std::atomic<float> multiplier{1};
float proxy(void* object) {
    auto original=reinterpret_cast<float(*)(void*)>(hook.original.load());
    const float value=original(object);
    static const auto gate=runtime().gate("unreal_value");
    return gate.active()&&unreal_bindings::local_live_object(object)?value*multiplier.load():value;
}
features::Result apply(const features::Settings& settings) {
    if(!unreal_bindings::ready()) return features::Result::wait("Supply verified Unreal bindings and owner readiness");
    auto address=unreal_bindings::scalar_getter();
    if(!address) return features::Result::fail("Unreal adapter did not provide a verified native entry");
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
    static features::Runtime instance({{"unreal_value","",{},true,apply,remove}}); return instance;
}
void start(const std::string&,const std::string&) {}
}
