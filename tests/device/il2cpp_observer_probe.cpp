// Owned synthetic runtime: verifies the real observer's readiness/shutdown protocol on Android.
#include "il2cpp_observer.h"
#include <shadowhook.h>
#include <atomic>
#include <chrono>
#include <dlfcn.h>
#include <iostream>
#include <thread>

static std::atomic<int> removals{};
extern "C" int __real_shadowhook_unhook(void*);
extern "C" int __wrap_shadowhook_unhook(void* stub) {
    const int result = __real_shadowhook_unhook(stub);
    if (result == 0) ++removals;
    return result;
}

template<class Predicate> bool until(Predicate predicate) {
    for (int i = 0; i < 500; ++i) {
        if (predicate()) return true;
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    return false;
}
int main(int argc, char** argv) {
    if (argc != 3) return 2;
    if (int error = shadowhook_init(SHADOWHOOK_MODE_SHARED, false)) {
        std::cerr << shadowhook_to_errmsg(error) << '\n'; return 3;
    }
    std::string error;
    std::atomic<int> ready_events{}, retired_events{};
    auto start = [&] {
        return il2cpp::start_observer(argv[1], error,
                [&](il2cpp::Runtime& runtime) { if (runtime.ready()) ++ready_events; },
                [&] { ++retired_events; });
    };
    if (!start()) { std::cerr << error; return 4; }
    bool passed = il2cpp::observed_runtime() == nullptr;
    std::this_thread::sleep_for(std::chrono::seconds(std::stoi(argv[2])));
    void* library = dlopen(argv[1], RTLD_NOW);
    if (!library) { std::cerr << dlerror(); il2cpp::stop_observer(); return 5; }
    auto invoke = reinterpret_cast<void*(*)(const void*, void*, void**, void**)>(dlsym(library, "il2cpp_runtime_invoke"));
    auto shutdown = reinterpret_cast<void(*)()>(dlsym(library, "il2cpp_shutdown"));
    for (int lifetime = 0; lifetime < 2 && passed; ++lifetime) {
        passed &= until([] { return il2cpp::observer_status() == "waiting for a managed invocation"; });
        // Let hook installation finish without making metadata calls from an unready runtime.
        passed &= il2cpp::observed_runtime() == nullptr;
        passed &= until([&] { invoke(nullptr, nullptr, nullptr, nullptr); return il2cpp::observed_runtime() != nullptr; });
        if (auto* runtime = il2cpp::observed_runtime()) {
            auto object = runtime->find_class("mscorlib.dll", "System", "Object");
            passed &= bool(object);
            shutdown();
            passed &= il2cpp::observed_runtime() == nullptr && !runtime->ready();
            passed &= !runtime->find_method(object.value, "ToString", "System.String", {}, false);
            passed &= !start();
        } else passed = false;
        il2cpp::stop_observer();
        if (lifetime == 0) passed &= start();
    }
    il2cpp::stop_observer();
    // Cancellation must also join a worker that has seen the library but no invocation.
    for (int i = 0; i < 4 && passed; ++i) {
        passed &= start();
        passed &= until([] { return il2cpp::observer_status() == "waiting for a managed invocation"; });
        il2cpp::stop_observer();
        passed &= il2cpp::observed_runtime() == nullptr && il2cpp::observer_status() == "disabled/stopped";
    }
    auto disable_attachment = reinterpret_cast<void(*)()>(dlsym(library, "fixture_disable_attachment"));
    bool detached_after_failure = false;
    if (passed && disable_attachment) {
        disable_attachment();
        const int before = removals.load();
        passed &= start();
        passed &= until([&] {
            invoke(nullptr, nullptr, nullptr, nullptr);
            return il2cpp::observer_status().find("could not be validated") != std::string::npos;
        });
        detached_after_failure = removals.load() == before + 1 && !il2cpp::observed_runtime();
        il2cpp::stop_observer();
    }
    passed &= detached_after_failure;
    passed &= ready_events == 2 && retired_events == 7;
    dlclose(library);
    std::cout << "{\"passed\":" << (passed ? "true" : "false")
              << ",\"readiness_required\":true,\"shutdown_and_restart_lifetimes\":2,\"cancelled_waits\":4"
              << ",\"detached_after_metadata_failure\":" << (detached_after_failure ? "true" : "false") << "}\n";
    return passed ? 0 : 6;
}
