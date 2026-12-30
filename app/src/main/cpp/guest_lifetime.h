#pragma once
#include "guest_hook.h"
#include "native_utils.h"
#include <chrono>
#include <algorithm>
#include <cstring>
#include <condition_variable>
#include <dlfcn.h>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <type_traits>
#include <vector>

namespace guest {
enum class LifetimeError { none, unavailable, retired, busy, timeout, loader, symbol, hook, exception };
struct LifetimeResult {
    LifetimeError error{LifetimeError::none};
    std::string detail;
    explicit operator bool() const { return error==LifetimeError::none; }
};
template<class R> struct CallResult : LifetimeResult { std::optional<R> value; };
template<> struct CallResult<void> : LifetimeResult {};

namespace lifetime_detail {
struct State {
    std::mutex mutex;
    std::condition_variable drained;
    bool accepting{true};
    std::size_t calls{};
    std::uint64_t generation{};
    void* handle{};
    native_utils::ModuleInfo image;
    std::vector<std::shared_ptr<Hook>> hooks;
    // A failed/incomplete close intentionally retains the loader reference.
    // Releasing it without draining calls would be less safe than retaining it.
};
struct Lease;
inline thread_local Lease* current_lease{};
struct Lease {
    std::shared_ptr<State> state;
    Lease* previous{};
    bool entered{};
    explicit Lease(std::shared_ptr<State> value):state(std::move(value)) {
        if(!state) return;
        std::lock_guard lock(state->mutex);
        if(!state->accepting) return;
        ++state->calls;
        previous=current_lease; current_lease=this; entered=true;
    }
    ~Lease() {
        if(!entered) return;
        current_lease=previous;
        std::lock_guard lock(state->mutex);
        if(--state->calls==0) state->drained.notify_all();
    }
    Lease(const Lease&)=delete;
    Lease& operator=(const Lease&)=delete;
};
inline bool entered_here(const State* state) {
    for(auto* lease=current_lease;lease;lease=lease->previous) if(lease->state.get()==state) return true;
    return false;
}
}

template<class Signature> class BoundFunction;
template<class R,class... Args> class BoundFunction<R(Args...)> {
public:
    BoundFunction()=default;
    CallResult<R> operator()(Args... args) const {
        lifetime_detail::Lease lease(state_);
        CallResult<R> result;
        if(!lease.entered) {
            result.error=state_?LifetimeError::retired:LifetimeError::unavailable;
            result.detail=state_?"Function belongs to a retired generation":"Function is unbound";
            return result;
        }
        try {
            if constexpr(std::is_void_v<R>) function_(std::forward<Args>(args)...);
            else result.value=function_(std::forward<Args>(args)...);
        } catch(const std::exception& error) {
            result.error=LifetimeError::exception; result.detail=error.what();
        } catch(...) { result.error=LifetimeError::exception; result.detail="Native call threw"; }
        return result;
    }
    std::uint64_t generation() const { return state_?state_->generation:0; }
    explicit operator bool() const { return function_!=nullptr; }
private:
    friend class ReloadableLibrary;
    std::shared_ptr<lifetime_detail::State> state_;
    R(*function_)(Args...){};
};

// For owner-controlled plugin lifetimes. Every external call must use a bound
// function; the owner stops plugin-created background work before close. Raw
// cached pointers, foreign dlclose calls and arbitrary engine unload are outside
// this contract. Pointer-valued results do not acquire object lifetime ownership.
class ReloadableLibrary {
public:
    ReloadableLibrary()=default;
    ReloadableLibrary(const ReloadableLibrary&)=delete;
    ReloadableLibrary& operator=(const ReloadableLibrary&)=delete;
    ~ReloadableLibrary() {
        const auto result=close(std::chrono::milliseconds(0));
        if(!result&&current_) { std::lock_guard lock(current_->mutex); current_->accepting=false; }
    }

    LifetimeResult open_owned(const std::string& path) {
        std::unique_lock operation(control_,std::try_to_lock);
        if(!operation.owns_lock()) return {LifetimeError::busy,"A lifecycle operation is already running"};
        if(current_) return {LifetimeError::busy,"Close the previous generation before opening another"};
        void* handle=dlopen(path.c_str(),RTLD_NOW|RTLD_LOCAL);
        if(!handle) { const char* error=dlerror(); return {LifetimeError::loader,error?error:"Guest load failed"}; }
        try {
            auto image=native_utils::find_module_info(path.c_str());
            if(!image.valid) { dlclose(handle); return {LifetimeError::loader,"Loaded guest image is absent or ambiguous"}; }
            auto next=std::make_shared<lifetime_detail::State>();
            next->generation=++generation_; next->handle=handle; next->image=std::move(image);
            current_=std::move(next);
        } catch(...) { dlclose(handle); throw; }
        return {};
    }

    template<class Signature> BoundFunction<Signature> bind(const char* name,LifetimeResult& result) {
        std::unique_lock operation(control_,std::try_to_lock);
        BoundFunction<Signature> function;
        if(!operation.owns_lock()) { result={LifetimeError::busy,"Lifecycle operation in progress"}; return function; }
        if(!current_) { result={LifetimeError::unavailable,"No loaded generation"}; return function; }
        std::lock_guard lock(current_->mutex);
        if(!current_->accepting) { result={LifetimeError::retired,"Generation is closing"}; return function; }
        const auto address=native_utils::resolve_export(current_->image.base,name);
        bool executable=false;
        for(const auto& range:current_->image.ranges) if(range.executable&&range.contains(address,4)) executable=true;
        if(!address||!executable) { result={LifetimeError::symbol,"Expected a defined guest function export"}; return function; }
        function.state_=current_;
        function.function_=reinterpret_cast<Signature*>(address);
        result={}; return function;
    }

    LifetimeResult install_owned_hook(const std::shared_ptr<Hook>& hook,const char* name,std::uintptr_t replacement) {
        std::unique_lock operation(control_,std::try_to_lock);
        if(!operation.owns_lock()) return {LifetimeError::busy,"Lifecycle operation in progress"};
        if(!current_||!hook) return {LifetimeError::unavailable,"A loaded generation and hook are required"};
        if(hook->allocation||hook->active.load()) return {LifetimeError::hook,"An unowned, fresh hook is required"};
        std::lock_guard lock(current_->mutex);
        if(!current_->accepting||current_->calls) return {LifetimeError::busy,"Install before admitting callers"};
        const auto address=native_utils::resolve_export(current_->image.base,name);
        bool executable=false;
        for(const auto& range:current_->image.ranges) if(range.executable&&range.contains(address,4)) executable=true;
        if(!address||!executable) return {LifetimeError::symbol,"Owned hook export is unavailable"};
        if(std::find(current_->hooks.begin(),current_->hooks.end(),hook)!=current_->hooks.end())
            return {LifetimeError::hook,"Hook already belongs to this generation"};
        // Reserve bookkeeping before exposing the redirect.
        current_->hooks.push_back(hook);
        std::uint32_t first{}; std::memcpy(&first,reinterpret_cast<void*>(address),4);
        const auto installed=guest::install(*hook,address,replacement,first);
        if(!installed) return {LifetimeError::hook,installed.message};
        return {};
    }

    LifetimeResult close(std::chrono::milliseconds timeout=std::chrono::seconds(5)) {
        std::unique_lock operation(control_,std::try_to_lock);
        if(!operation.owns_lock()) return {LifetimeError::busy,"Lifecycle operation in progress"};
        if(!current_) return {};
        auto state=current_;
        if(lifetime_detail::entered_here(state.get())) return {LifetimeError::busy,"Cannot close from an admitted call"};
        {
            std::unique_lock lock(state->mutex);
            state->accepting=false;
            if(!state->drained.wait_for(lock,timeout,[&] {return state->calls==0;}))
                return {LifetimeError::timeout,"Calls still active; image remains pinned and new calls are rejected"};
        }
        for(auto it=state->hooks.rbegin();it!=state->hooks.rend();++it) {
            auto removed=guest::remove(**it);
            if(!removed) return {LifetimeError::hook,"Could not restore owned hook: "+removed.message};
        }
        for(const auto& hook:state->hooks) if(!guest::release_quiescent(*hook))
            return {LifetimeError::hook,"Could not release a drained trampoline"};
        state->hooks.clear();
        if(dlclose(state->handle)!=0) return {LifetimeError::loader,"Guest loader refused close; generation stays retired"};
        state->handle=nullptr; current_.reset();
        return {};
    }
    std::uint64_t generation() const {
        std::unique_lock lock(control_,std::try_to_lock);
        return lock.owns_lock()&&current_?current_->generation:0;
    }
private:
    mutable std::mutex control_;
    std::shared_ptr<lifetime_detail::State> current_;
    std::uint64_t generation_{};
};
} // namespace guest
