#include "guest_lifetime.h"
#include <jni.h>
#include <atomic>
#include <chrono>
#include <sstream>
#include <thread>

namespace {
guest::ReloadableLibrary library;
std::shared_ptr<guest::Hook> hook;
std::atomic<unsigned> proxy_calls{};
int proxy(int value) {
    proxy_calls.fetch_add(1);
    return reinterpret_cast<int(*)(int)>(hook->original.load())(value)*3;
}
void require(bool ok,const char* detail) { if(!ok) throw std::runtime_error(detail); }
int reentrant_close() { return static_cast<int>(library.close().error); }
struct WaitingCall {
    int entered{},release{};
    std::thread thread;
    ~WaitingCall() { __atomic_store_n(&release,1,__ATOMIC_RELEASE); if(thread.joinable()) thread.join(); }
};
std::string quoted(std::string_view value) {
    std::string out="\"";
    for(char c:value) { if(c=='"'||c=='\\') out+='\\'; if(c>=32) out+=c; }
    return out+'"';
}
}
extern "C" JNIEXPORT jlong guest_probe(JNIEnv* env,jclass cls) {
    static std::string output;
    try {
        auto field=env->GetStaticFieldID(cls,"sourceApk","Ljava/lang/String;");
        auto text=static_cast<jstring>(env->GetStaticObjectField(cls,field));
        const auto path=native_utils::copy_utf_chars(env,text)+"!/lib/arm64-v8a/libreload_target.so";
        env->DeleteLocalRef(text);
        unsigned unloaded=0,stale=0;
        std::vector<guest::BoundFunction<int(int)>> old;
        for(unsigned cycle=1;cycle<=50;++cycle) {
            auto opened=library.open_owned(path); require(bool(opened),opened.detail.c_str());
            require(library.generation()==cycle,"Generation identity did not advance");
            guest::LifetimeResult binding;
            auto missing=library.bind<int(int)>("absent_export",binding);
            require(!binding&&missing(1).error==guest::LifetimeError::unavailable,"Missing export was callable");
            auto set=library.bind<void(int)>("plugin_set_epoch",binding); require(bool(binding),"Setter binding failed");
            auto compute=library.bind<int(int)>("plugin_compute",binding); require(bool(binding),"Compute binding failed");
            auto wait=library.bind<int(int,int*,int*)>("plugin_wait",binding); require(bool(binding),"Wait binding failed");
            auto callback=library.bind<int(int(*)())>("plugin_callback",binding); require(bool(binding),"Callback binding failed");
            require(bool(set(static_cast<int>(cycle))),"Epoch initialization failed");
            require(compute(5).value==static_cast<int>(cycle)+5,"Fresh generation calculation failed");
            auto nested=callback(reentrant_close);
            require(nested.value==static_cast<int>(guest::LifetimeError::busy),"Reentrant close was not rejected");
            hook=std::make_shared<guest::Hook>();
            auto installed=library.install_owned_hook(hook,"plugin_compute",reinterpret_cast<std::uintptr_t>(proxy));
            require(bool(installed),installed.detail.c_str());
            require(!library.install_owned_hook(hook,"plugin_compute",reinterpret_cast<std::uintptr_t>(proxy)),
                    "Already-owned hook was accepted twice");
            require(compute(5).value==(static_cast<int>(cycle)+5)*3,"Owned hook not applied");
            WaitingCall caller;
            std::optional<int> slow_result;
            caller.thread=std::thread([&] { auto result=wait(9,&caller.entered,&caller.release); if(result) slow_result=result.value; });
            while(!__atomic_load_n(&caller.entered,__ATOMIC_ACQUIRE)) std::this_thread::yield();
            auto timed=library.close(std::chrono::milliseconds(1));
            require(timed.error==guest::LifetimeError::timeout,"Active call did not retain its image");
            require(compute(5).error==guest::LifetimeError::retired,"Closing generation admitted a new call");
            __atomic_store_n(&caller.release,1,__ATOMIC_RELEASE);
            caller.thread.join();
            require(slow_result==static_cast<int>(cycle)+9,"Admitted call failed during close");
            auto closed=library.close(); require(bool(closed),closed.detail.c_str());
            require(!hook->active.load()&&hook->original.load()==nullptr,"Hook resources survived drained close");
            require(!native_utils::find_module_info(path.c_str()).valid,"Owned image did not unload"); ++unloaded;
            old.push_back(compute);
            for(const auto& prior:old) { require(prior(5).error==guest::LifetimeError::retired,"Stale generation executed"); ++stale; }
        }
        std::ostringstream result;
        result<<"{\"passed\":true,\"reloadCycles\":50,\"observedUnloads\":"<<unloaded
              <<",\"staleCallsRejected\":"<<stale<<",\"proxyCalls\":"<<proxy_calls.load()
              <<",\"timeoutRetainsImage\":true,\"reentrantCloseRejected\":true}";
        output=result.str();
    } catch(const std::exception& error) {
        library.close(); output="{\"passed\":false,\"error\":"+quoted(error.what())+"}";
    }
    return reinterpret_cast<jlong>(output.c_str());
}
