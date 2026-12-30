#include "il2cpp_observer.h"
#include "guest_session.h"
#include "guest_hook.h"
#include <chrono>
#include <condition_variable>
#include <thread>
#include <android/log.h>

namespace il2cpp {
namespace {
thread_local unsigned callback_depth{};
struct CallbackScope { CallbackScope(){++callback_depth;} ~CallbackScope(){--callback_depth;} };
class Observer {
public:
    std::mutex mutex;
    std::mutex retirement_mutex;
    std::condition_variable changed;
    std::thread worker;
    std::unique_ptr<guest::Session> session;
    guest::Hook invocation, shutdown;
    std::atomic<bool> seen{}, ready{}, retired{}, stopping{};
    std::atomic<std::uint64_t> epoch{};
    bool started{};
    Ready on_ready;
    Retired on_retired;
    std::string library, status{"disabled"};
    void describe(std::string value) { std::lock_guard lock(mutex); status = std::move(value); }
    bool retire() {
        std::lock_guard retirement(retirement_mutex);
        const bool first=!retired.exchange(true);
        ready.store(false, std::memory_order_release);
        describe("retiring guest epoch");
        if(first) { try { if (on_retired) { CallbackScope scope; on_retired(); } } catch (...) {} }
        changed.notify_all();
        if(session) {
            auto drained=session->runtime.retire_and_drain();
            if(!drained) {
                session->runtime.invalidate();
                describe("retirement blocked: "+drained.error);
                return false;
            }
        }
        describe("retired; calls drained and owned roots released");
        return true;
    }
    void run();
};
// Process lifetime deliberately outlives in-flight proxies and saved originals.
// Retained-image stop/start epochs reuse stable forwarding trampolines. A
// destructor never races VM shutdown and no cached original is reclaimed here.
Observer& observer() { static auto* instance = new Observer; return *instance; }
std::mutex lifecycle;

void* invocation_proxy(const void* method, void* receiver, void** arguments, void** exception) {
    auto& state = observer();
    const auto epoch=state.epoch.load(std::memory_order_acquire);
    auto original = reinterpret_cast<void*(*)(const void*,void*,void**,void**)>(
        state.invocation.original.load(std::memory_order_acquire));
    void* result = original(method, receiver, arguments, exception);
    if(epoch==state.epoch.load(std::memory_order_acquire)&&!state.stopping.load()&&!state.retired.load())
        if (!state.seen.exchange(true, std::memory_order_acq_rel)) state.changed.notify_all();
    return result;
}
void shutdown_proxy() {
    auto& state = observer();
    auto original = reinterpret_cast<void(*)()>(state.shutdown.original.load(std::memory_order_acquire));
    if(!state.retire()) {
        __android_log_print(ANDROID_LOG_ERROR,"GuestLifecycle","Engine shutdown deferred: retirement did not drain");
        return;
    }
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
        const bool initial=!session;
        if(initial) session = std::make_unique<guest::Session>();
        auto bound = initial?session->bind(library.c_str()):session->rebind_retained();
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
        if(stopping.load()||retired.load()||!session->runtime.ready()) return;
        ready.store(true, std::memory_order_release);
        describe("ready (ARM64 guest; managed invocation observed)");
        if (on_ready) { CallbackScope scope; on_ready(session->runtime); }
    } catch (const std::exception& error) {
        const bool drained=retire();
        if(drained) {
            guest::remove(invocation);
            guest::remove(shutdown);
        }
        describe(std::string("unavailable: ") + error.what() +
                 (drained?"":"; retirement blocked, shutdown guard retained"));
    }
}
}
bool start_observer(const std::string& library, std::string& error, Ready ready, Retired retired) {
    if(callback_depth) { error="Start rejected from observer callback; use a controller thread"; return false; }
    std::lock_guard lock(lifecycle);
    auto& state = observer();
    if (state.started) {
        if (state.library == library && !state.stopping.load() && !state.retired.load()) return true;
        error = "Stop and drain the current guest observer before restarting"; return false;
    }
    if (library.empty()) { error = "Guest library name is empty"; return false; }
    if(state.session&&state.library!=library) {
        error="Retained-image observer cannot switch engine libraries"; return false;
    }
    if(state.invocation.active.load()||state.shutdown.active.load()) {
        error="Previous observer hooks were not restored"; return false;
    }
    state.library = library; state.on_ready = std::move(ready); state.on_retired = std::move(retired);
    state.stopping.store(false); state.retired.store(false); state.seen.store(false); state.ready.store(false);
    state.epoch.fetch_add(1,std::memory_order_acq_rel);
    try { state.worker = std::thread([&state] { state.run(); }); }
    catch (...) { error = "Guest observer thread creation failed"; return false; }
    state.started = true;
    return true;
}
void stop_observer() {
    if(callback_depth) { observer().describe("stop rejected from observer callback; use a controller thread"); return; }
    std::lock_guard lock(lifecycle);
    auto& state = observer();
    if(state.worker.joinable()&&state.worker.get_id()==std::this_thread::get_id()) {
        state.describe("stop rejected from observer callback; use a controller thread"); return;
    }
    state.stopping.store(true);
    state.ready.store(false,std::memory_order_release);
    state.changed.notify_all();
    if (state.worker.joinable()) state.worker.join();
    const bool drained=state.retire();
    // Keep the shutdown guard installed while an admitted caller/root still
    // owns the VM. A later stop retries the drain and then restores the hooks.
    if(!drained) return;
    const auto invocation = guest::remove(state.invocation), shutdown = guest::remove(state.shutdown);
    if(drained&&invocation&&shutdown) {
        state.started=false;
        state.describe("disabled/stopped; retained image can start a fresh epoch");
    } else if(!invocation||!shutdown) state.describe("stopped; hook cleanup failed");
}
std::string observer_status() {
    auto& state = observer();
    std::lock_guard lock(state.mutex);
    return state.status;
}
Runtime* observed_runtime() {
    auto& state = observer();
    return state.ready.load(std::memory_order_acquire) && !state.retired.load() && state.session->runtime.ready()
        ? &state.session->runtime : nullptr;
}
} // namespace il2cpp
