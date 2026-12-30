// Exercise observer exception cleanup against a real retained engine, without gameplay changes.
#include "module_features.h"
#include "il2cpp_observer.h"
#include "native_utils.h"
#include <android/log.h>
#include <chrono>
#include <cstring>
#include <fstream>
#include <thread>
#include <unistd.h>
#ifndef GUEST_LIFECYCLE_MARKER
#error Configure a unique fixture marker
#endif
namespace module_features {
namespace {
std::string prefix;
void require(bool condition,const char* message) { if(!condition) throw std::runtime_error(message); }
template<class Predicate> void until(Predicate check,const char* message) {
    const auto limit=std::chrono::steady_clock::now()+std::chrono::seconds(25);
    while(std::chrono::steady_clock::now()<limit) { if(check()) return;usleep(10000); }
    throw std::runtime_error(message);
}
void run() {
    std::atomic<bool> entered{},release{};
    std::thread held;
    il2cpp::Runtime* vm{};
    std::uintptr_t shutdown{};
    std::uint32_t guarded{};
    std::string error,result;
    auto release_work=[&] {
        release.store(true);
        il2cpp::stop_observer();
        if(held.joinable()) held.join();
    };
    try {
        const bool started=il2cpp::start_observer("libil2cpp.so",error,[&](il2cpp::Runtime& runtime) {
            vm=&runtime;
            const auto image=native_utils::find_module_info("libil2cpp.so");
            shutdown=native_utils::resolve_export(image.base,"il2cpp_shutdown");
            require(shutdown!=0,"Missing shutdown entry");
            std::memcpy(&guarded,reinterpret_cast<void*>(shutdown),4);
            held=std::thread([&] {
                auto scope=vm->attach(); auto root=vm->string("observer-failure-held-root");
                entered.store(bool(scope)&&bool(root),std::memory_order_release);
                while(!release.load()) usleep(1000);
            });
            until([&]{return entered.load(std::memory_order_acquire)||release.load();},"Managed lease did not enter");
            require(entered.load(std::memory_order_acquire),"Managed lease did not enter");
            throw std::runtime_error("fixture readiness failure");
        });
        require(started,error.c_str());
        until([]{return il2cpp::observer_status().find("unavailable: fixture readiness failure")==0;},"Observer did not report callback failure");
        require(entered.load(std::memory_order_acquire)&&vm,"Fault callback never acquired its lease");
        const auto blocked=vm->lifetime_status();
        std::uint32_t retained{};std::memcpy(&retained,reinterpret_cast<void*>(shutdown),4);
        require(blocked.draining&&blocked.active_calls>0&&blocked.owned_roots>0&&retained==guarded,
                "Callback failure discarded the shutdown guard or active ownership");
        require(!il2cpp::start_observer("libil2cpp.so",error),"Failed epoch admitted premature restart");
        release_work();
        const auto drained=vm->lifetime_status();
        require(drained.quiesced&&!drained.active_calls&&!drained.owned_roots,"Retry did not drain the failed epoch");
        std::uint32_t restored{};std::memcpy(&restored,reinterpret_cast<void*>(shutdown),4);
        require(restored!=guarded,"Retry did not restore the shutdown entry");
        require(il2cpp::start_observer("libil2cpp.so",error),error.c_str());
        until([]{return il2cpp::observed_runtime()!=nullptr||il2cpp::observer_status().find("waiting for completed")==0;},
              "Failed epoch could not arm a new binding");
        il2cpp::stop_observer();
        require(vm->lifetime_status().quiesced,"Final epoch did not drain");
        result="{\"passed\":true,\"readyFailureGuardRetained\":true,\"prematureRestartRejected\":true,"
               "\"rootsDrained\":true,\"shutdownEntryRestored\":true,\"rebindArmed\":true}";
    } catch(const std::exception& failure) {
        release_work();
        std::string escaped;
        for(unsigned char c:std::string(failure.what())) {if(c=='"'||c=='\\') escaped+='\\';if(c>=32) escaped+=char(c);}
        result="{\"passed\":false,\"error\":\""+escaped+"\"}";
    }
    std::ofstream(prefix+".result.json")<<result<<'\n';
    __android_log_print(ANDROID_LOG_INFO,"GuestLifecycle","%s",result.c_str());
}
}
features::Runtime& runtime() { static features::Runtime value({});return value; }
void start(const std::string&,const std::string& data) {
    prefix=data+"/files/" GUEST_LIFECYCLE_MARKER;
    {std::ifstream owner(prefix+".owner");int pid{};owner>>pid;if(pid!=getpid()) return;}
    std::thread(run).detach();
}
}
