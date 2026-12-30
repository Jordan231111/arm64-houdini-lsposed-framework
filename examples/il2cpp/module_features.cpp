// Optional scalar IL2CPP starter. Fill in verified managed identities/signatures.
// Enable TemplateConfig.ENABLE_IL2CPP_RUNTIME in the configured consuming module.
#include "module_features.h"
#include "il2cpp_observer.h"
#include "guest_hook.h"
#include <atomic>
#include <cstring>
#include <stdexcept>
namespace module_features {
namespace {
guest::Hook hook;
std::atomic<float> multiplier{1};
template<class T> T require(il2cpp::Result<T> value) {
    if(!value) throw std::runtime_error(value.error); return std::move(value.value);
}
float proxy(const void* method) {
    auto original=reinterpret_cast<float(*)(const void*)>(hook.original.load());
    const float value=original(method);
    static const auto gate=runtime().gate("il2cpp_value");
    return gate.active()?value*multiplier.load():value;
}
features::Result apply(const features::Settings& settings) {
    auto* vm=il2cpp::observed_runtime();
    if(!vm) return features::Result::wait("Waiting for managed invocation readiness");
    auto thread=vm->attach();
    if(!thread) return features::Result::fail("Cannot attach feature worker");
    multiplier.store(static_cast<float>(settings.number("multiplier",1)));
    if(!hook.active.load()) {
        auto owner=require(vm->find_class("YourAssembly","YourNamespace","YourClass"));
        auto method=require(vm->find_method(owner,"GetValue","System.Single",{},true));
        auto layout=require(vm->calibrate_method_pointer());
        auto code=require(vm->code_pointer(method,layout));
        std::uint32_t first; std::memcpy(&first,reinterpret_cast<void*>(code.address),4);
        auto result=guest::install(hook,code.address,reinterpret_cast<std::uintptr_t>(proxy),first);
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
    static features::Runtime instance({{"il2cpp_value","",{},true,apply,remove}}); return instance;
}
void start(const std::string&,const std::string&) {}
}
