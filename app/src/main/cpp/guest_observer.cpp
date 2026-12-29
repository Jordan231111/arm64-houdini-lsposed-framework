#include "il2cpp_observer.h"
#include "guest_session.h"
#include "guest_hook.h"
#include <chrono>
#include <condition_variable>
#include <thread>

namespace il2cpp {
namespace {
class Observer {
public:
    std::mutex mutex;
    std::condition_variable changed;
    std::thread worker;
    std::unique_ptr<guest::Session> session;
    guest::Hook invocation, shutdown;
    std::atomic<bool> seen{}, ready{}, retired{}, stopping{};
    bool started{};
    Ready on_ready;
    Retired on_retired;
    std::string library, status{"disabled"};
    void describe(std::string value) { std::lock_guard lock(mutex); status = std::move(value); }
    void retire() {
        if (retired.exchange(true)) return;
        ready.store(false, std::memory_order_release);
        describe("retired; restart required");
        if (session) session->runtime.invalidate();
        try { if (on_retired) on_retired(); } catch (...) {}
        changed.notify_all();
    }
    void run();
};
// Process lifetime deliberately outlives in-flight proxies and saved originals.
// The guest observer is not hot-reloadable. No destructor races VM shutdown.
Observer& observer() { static auto* instance = new Observer; return *instance; }
std::mutex lifecycle;

void* invocation_proxy(const void* method, void* receiver, void** arguments, void** exception) {
    auto& state = observer();
    auto original = reinterpret_cast<void*(*)(const void*,void*,void**,void**)>(
        state.invocation.original.load(std::memory_order_acquire));
    void* result = original(method, receiver, arguments, exception);
    if (!state.seen.exchange(true, std::memory_order_acq_rel)) state.changed.notify_all();
    return result;
}
void shutdown_proxy() {
    auto& state = observer();
    state.retire();
    auto original = reinterpret_cast<void(*)()>(state.shutdown.original.load(std::memory_order_acquire));
    original();
}
void Observer::run() {
    try {
        describe("waiting for guest library");
        while (!stopping.load()) {
            auto image = native_utils::find_module_info(library.c_str());
            if (image.ambiguous) throw std::runtime_error("Ambiguous guest library identity");
            if (image.valid) break;
            std::unique_lock lock(mutex);
            changed.wait_for(lock, std::chrono::milliseconds(200), [&] { return stopping.load(); });
        }
        if (stopping.load()) return;
        session = std::make_unique<guest::Session>();
        auto bound = session->bind(library.c_str());
        if (!bound) throw std::runtime_error(bound.error);
        auto install = [&](guest::Hook& hook, const char* symbol, auto proxy) {
            auto address = session->symbol(symbol);
            if (!session->code(address)) throw std::runtime_error(std::string("Missing guest API: ") + symbol);
            std::uint32_t first;
            std::memcpy(&first, reinterpret_cast<void*>(address), sizeof(first));
            auto result = guest::install(hook, address, reinterpret_cast<std::uintptr_t>(proxy), first);
            if (!result) throw std::runtime_error(std::string(symbol) + ": " + result.message);
        };
        install(shutdown, "il2cpp_shutdown", shutdown_proxy);
        install(invocation, "il2cpp_runtime_invoke", invocation_proxy);
        describe("waiting for completed managed invocation");
        {
            std::unique_lock lock(mutex);
            // Timed wait also handles a witness arriving between predicate and wait.
            while (!seen.load() && !stopping.load() && !retired.load())
                changed.wait_for(lock, std::chrono::milliseconds(200));
        }
        if (stopping.load() || retired.load()) return;
        session->runtime.confirm_initialized();
        {
            auto attached = session->runtime.attach();
            if (!attached) throw std::runtime_error("Guest IL2CPP thread attachment failed");
            if (!session->runtime.api().get_corlib()) throw std::runtime_error("Core metadata unavailable");
        }
        auto removed = guest::remove(invocation);
        if (!removed) throw std::runtime_error("Readiness hook cleanup: " + removed.message);
        ready.store(true, std::memory_order_release);
        describe("ready (ARM64 guest; managed invocation observed)");
        if (on_ready) on_ready(session->runtime);
    } catch (const std::exception& error) {
        retire();
        guest::remove(invocation);
        guest::remove(shutdown);
        describe(std::string("unavailable: ") + error.what());
    }
}
}
bool start_observer(const std::string& library, std::string& error, Ready ready, Retired retired) {
    std::lock_guard lock(lifecycle);
    auto& state = observer();
    if (state.started) {
        if (state.library == library && !state.stopping.load() && !state.retired.load()) return true;
        error = "Guest observer is process-scoped; restart the app for another lifetime"; return false;
    }
    if (library.empty()) { error = "Guest library name is empty"; return false; }
    state.library = library; state.on_ready = std::move(ready); state.on_retired = std::move(retired);
    try { state.worker = std::thread([&state] { state.run(); }); }
    catch (...) { error = "Guest observer thread creation failed"; return false; }
    state.started = true;
    return true;
}
void stop_observer() {
    std::lock_guard lock(lifecycle);
    auto& state = observer();
    state.stopping.store(true);
    state.changed.notify_all();
    if (state.worker.joinable()) state.worker.join();
    state.retire();
    const auto invocation = guest::remove(state.invocation), shutdown = guest::remove(state.shutdown);
    state.describe(invocation && shutdown ? "stopped; restart required" : "stopped; hook cleanup failed");
}
std::string observer_status() {
    auto& state = observer();
    std::lock_guard lock(state.mutex);
    return state.status;
}
Runtime* observed_runtime() {
    auto& state = observer();
    return state.ready.load(std::memory_order_acquire) && !state.retired.load() ? &state.session->runtime : nullptr;
}
} // namespace il2cpp
