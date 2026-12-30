// Generic retained-engine lifecycle acceptance. Real Unity unload/resume is
// requested through the companion Java fixture, after native retirement drains.
#include "module_features.h"
#include "il2cpp_observer.h"
#include "native_utils.h"
#include <android/log.h>
#include <chrono>
#include <fstream>
#include <sstream>
#include <thread>
#include <unistd.h>
#ifndef GUEST_LIFECYCLE_MARKER
#error Configure a unique fixture marker
#endif
namespace module_features {
namespace {
std::atomic<unsigned> ready_count{},retired_count{};
std::string prefix;
template<class Predicate> void until(Predicate predicate,const char* error,unsigned seconds=30) {
    const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(seconds);
    while(std::chrono::steady_clock::now()<deadline) {
        if(predicate()) return;
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    throw std::runtime_error(std::string(error)+": "+il2cpp::observer_status());
}
template<class T> T need(il2cpp::Result<T> result) {
    if(!result) throw std::runtime_error(result.error);
    return std::move(result.value);
}
void require(bool ok,const char* text) { if(!ok) throw std::runtime_error(text); }
std::string read_events() { std::ifstream stream(prefix+".events"); return {std::istreambuf_iterator<char>(stream),{}}; }
unsigned event_count(const std::string& wanted) {
    std::istringstream stream(read_events()); std::string line; unsigned count{};
    while(std::getline(stream,line)) if(line==wanted) ++count;
    return count;
}
void request(const std::string& command) {
    { std::ofstream stream(prefix+".tmp"); stream<<command; }
    if(std::rename((prefix+".tmp").c_str(),(prefix+".command").c_str())) throw std::runtime_error("Command publication failed");
}
void start_epoch() {
    std::string error;
    require(il2cpp::start_observer("libil2cpp.so",error,[](auto&){++ready_count;},[]{++retired_count;}),error.c_str());
}
struct Check {
    il2cpp::Class klass;
    il2cpp::Method method;
    il2cpp::Root root;
    std::uint64_t generation{};
};
Check inspect(il2cpp::Runtime& vm) {
    std::string name;
    { auto scope=vm.attach(); require(bool(scope),"Attach failed"); name=vm.api().image_get_name(vm.api().get_corlib()); }
    auto klass=need(vm.find_class(name.c_str(),"System","Math"));
    auto method=need(vm.find_method(klass,"Abs","System.Int32",{"System.Int32"},true));
    std::int32_t input=-37;
    auto result=vm.invoke(method,nullptr,{&input});
    require(bool(result)&&need(vm.unbox<std::int32_t>(result.value))==37,"Real managed invocation failed");
    auto root=need(vm.string("retained-engine-epoch"));
    return {klass,method,std::move(root),klass.generation};
}
void run() {
    std::ostringstream output;
    try {
        start_epoch();
        unsigned epochs{},unloads{};
        bool active_scope_blocked=false,owned_roots_drained=false,shutdown_guard_retained=false;
        std::vector<std::uint64_t> generations;
        std::vector<Check> old;
        std::uintptr_t initial_base{};
        for(unsigned cycle=0;cycle<5;++cycle) {
            until([&]{return ready_count.load()>cycle&&il2cpp::observed_runtime();},"No new readiness event");
            auto* vm=il2cpp::observed_runtime(); require(vm!=nullptr,"Runtime lost readiness");
            auto image=native_utils::find_module_info("libil2cpp.so"); require(image.valid,"Engine image absent");
            if(!initial_base) initial_base=image.base;
            require(image.base==initial_base,"Engine binary unexpectedly changed during retained-image lifecycle");
            auto check=inspect(*vm); generations.push_back(check.generation); ++epochs;
            __android_log_print(ANDROID_LOG_INFO,"GuestLifecycle","epoch=%u generation=%llu ready",cycle,
                static_cast<unsigned long long>(check.generation));
            for(auto& stale:old) {
                std::int32_t value=-1;
                require(!vm->invoke(stale.method,nullptr,{&value})&&!stale.root.get(),"Stale binding/root survived rebind");
            }
            // Managed readiness can precede the player's asynchronous scene load.
            // This fixture allows it to settle; subsequent unload callbacks, not
            // elapsed time alone, establish completion of the repeated lifecycle.
            if(cycle>=3) std::this_thread::sleep_for(std::chrono::seconds(5));
            if(cycle==1) {
                const auto shutdown=native_utils::resolve_export(image.base,"il2cpp_shutdown");
                require(shutdown!=0,"Shutdown entry unavailable");
                std::uint32_t guarded{}; std::memcpy(&guarded,reinterpret_cast<void*>(shutdown),4);
                std::atomic<bool> entered{},release{};
                std::thread active([&] {
                    auto scope=vm->attach();
                    auto root=vm->string("held-during-retirement");
                    entered.store(bool(scope)&&bool(root));
                    while(!release.load()) std::this_thread::sleep_for(std::chrono::milliseconds(1));
                });
                try {
                    until([&]{return entered.load();},"Active managed scope did not enter");
                    auto blocked=vm->retire_and_drain(std::chrono::milliseconds(1));
                    auto state=vm->lifetime_status();
                    require(!blocked&&state.draining&&state.active_calls>0&&state.owned_roots>=2&&!state.accepting,
                            "Retirement did not retain the active scope and its roots");
                    active_scope_blocked=true;
                    il2cpp::stop_observer(); // Must time out while this scope owns the live VM.
                    std::uint32_t retained{}; std::memcpy(&retained,reinterpret_cast<void*>(shutdown),4);
                    require(retained==guarded&&il2cpp::observer_status().find("retirement blocked:")==0,
                            "Blocked stop removed the engine shutdown guard");
                    std::string error;
                    require(!il2cpp::start_observer("libil2cpp.so",error),"Blocked stop admitted a new observer epoch");
                    shutdown_guard_retained=true;
                    release.store(true); active.join();
                } catch(...) { release.store(true); active.join(); throw; }
            }
            il2cpp::stop_observer();
            require(!il2cpp::observed_runtime()&&!vm->ready(),"Stop left a published runtime");
            require(!check.root.get(),"Retired root remained callable");
            const auto drained=vm->lifetime_status();
            require(!drained.active_calls&&!drained.owned_roots&&!drained.draining&&drained.quiesced,
                    "Retired lifetime lacks completed quiescence");
            owned_roots_drained=true;
            old.push_back(std::move(check));
            if(cycle==4) break;
            if(cycle>=2) {
                const auto count=event_count("unloaded");
                const auto pauses=event_count("activity-paused");
                request("unload:"+std::to_string(cycle));
                until([&]{
                    const auto events=read_events();
                    if(events.find("java-error:")!=std::string::npos) throw std::runtime_error(events);
                    return event_count("unloaded")>count&&event_count("activity-paused")>pauses;
                },"Unity did not report unload");
                ++unloads;
                require(native_utils::find_module_info("libil2cpp.so").base==initial_base,"Unload did not retain the engine image");
            }
            start_epoch();
            until([]{return il2cpp::observed_runtime()!=nullptr||
                il2cpp::observer_status().find("waiting for completed")!=std::string::npos;},"Readiness hook did not arm");
            if(cycle>=2) request("resume:"+std::to_string(cycle));
        }
        output<<"{\"passed\":true,\"pid\":"<<getpid()<<",\"epochs\":"<<epochs
              <<",\"unityUnloadCallbacks\":"<<unloads<<",\"retiredCallbacks\":"<<retired_count.load()
              <<",\"sameEngineImage\":true,\"staleMethodsRejected\":true,\"staleRootsRejected\":true,\"generations\":[";
        for(unsigned i=0;i<generations.size();++i) { if(i) output<<','; output<<generations[i]; }
        output<<"],\"activeScopeBlockedRetirement\":"<<(active_scope_blocked?"true":"false")
              <<",\"ownedRootsDrained\":"<<(owned_roots_drained?"true":"false")
              <<",\"shutdownGuardRetainedOnTimeout\":"<<(shutdown_guard_retained?"true":"false")<<"}";
    } catch(const std::exception& error) {
        il2cpp::stop_observer();
        std::string escaped;
        for(unsigned char c:std::string(error.what())) { if(c=='"'||c=='\\') escaped+='\\'; if(c>=32) escaped+=char(c); }
        output<<"{\"passed\":false,\"pid\":"<<getpid()<<",\"error\":\""<<escaped<<"\"}";
    }
    std::ofstream(prefix+".result.json")<<output.str()<<'\n';
    __android_log_print(ANDROID_LOG_INFO,"GuestLifecycle","%s",output.str().c_str());
}
}
features::Runtime& runtime() { static features::Runtime value({}); return value; }
void start(const std::string&,const std::string& data) {
    prefix=data+"/files/" GUEST_LIFECYCLE_MARKER;
    { std::ifstream owner(prefix+".owner"); int pid{}; owner>>pid;
      if(pid!=getpid()) return; } // A restarted app must not rerun an old test command.
    std::thread(run).detach();
}
}
