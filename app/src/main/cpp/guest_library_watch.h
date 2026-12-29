#pragma once
#include "native_utils.h"
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>

namespace guest {
// One-shot discovery through the guest linker. This is not an unload observer or
// an engine-readiness detector. The owner keeps the image resident and retires
// feature gates before teardown. No private translator callbacks are assumed.
class LibraryWatch {
public:
    using Loaded=std::function<void(const native_utils::ModuleInfo&)>;
    ~LibraryWatch() { stop(); }
    LibraryWatch()=default;
    LibraryWatch(const LibraryWatch&)=delete;
    LibraryWatch& operator=(const LibraryWatch&)=delete;
    bool start(std::string name,Loaded loaded,std::string& error) {
        if(worker_.joinable() || name.empty() || !loaded) {
            error="A fresh watch, exact library name and callback are required"; return false;
        }
        stopping_.store(false);
        { std::lock_guard lock(mutex_); failure_.clear(); }
        try {
            worker_=std::thread([this,name=std::move(name),loaded=std::move(loaded)] {
                try {
                    while(!stopping_.load()) {
                        auto image=native_utils::find_module_info(name.c_str());
                        if(image.valid||image.ambiguous) { loaded(image); return; }
                        std::unique_lock lock(mutex_);
                        changed_.wait_for(lock,std::chrono::milliseconds(200),[&] { return stopping_.load(); });
                    }
                } catch(const std::exception& e) {
                    std::lock_guard lock(mutex_); failure_=e.what();
                } catch(...) {
                    std::lock_guard lock(mutex_); failure_="Guest library callback failed";
                }
            });
        } catch(...) { error="Guest library watch thread creation failed"; return false; }
        return true;
    }
    void stop() { // Owner thread only; never call from Loaded.
        stopping_.store(true); changed_.notify_all();
        if(worker_.joinable()) worker_.join();
    }
    std::string failure() const { std::lock_guard lock(mutex_); return failure_; }
private:
    mutable std::mutex mutex_;
    std::condition_variable changed_;
    std::thread worker_;
    std::atomic<bool> stopping_{};
    std::string failure_;
};
} // namespace guest
