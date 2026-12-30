// Disposable real engine-shutdown acceptance. Activity teardown owns the quit;
// this fixture never directly invokes il2cpp_shutdown or destroys a foreign VM.
#include "module_features.h"
#include "il2cpp_observer.h"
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
std::string prefix;
std::atomic<il2cpp::Runtime*> vm{};
std::atomic<bool> entered{},release{},requested{},late_rejected{};
std::atomic<bool> barrier_waiting{};
std::atomic<unsigned> held_calls{},held_roots{};
std::thread held;
il2cpp::Root retained;
il2cpp::Method method;
void require(bool ok,const char* text) {if(!ok) throw std::runtime_error(text);}
template<class T>T need(il2cpp::Result<T> value) {require(bool(value),value.error.c_str());return std::move(value.value);}
template<class Predicate>void until(Predicate predicate,const char* text) {
    const auto end=std::chrono::steady_clock::now()+std::chrono::seconds(30);
    while(std::chrono::steady_clock::now()<end) {if(predicate())return;usleep(10000);}
    throw std::runtime_error(text);
}
void save(const std::string& value) {
    {std::ofstream out(prefix+".tmp");out<<value<<'\n';}
    std::rename((prefix+".tmp").c_str(),(prefix+".result.json").c_str());
    __android_log_print(ANDROID_LOG_INFO,"GuestLifecycle","%s",value.c_str());
}
void failed(const char* message) {
    std::string escaped;
    for(unsigned char c:std::string(message)) {if(c=='"'||c=='\\')escaped+='\\';if(c>=32)escaped+=char(c);}
    save("{\"passed\":false,\"pid\":"+std::to_string(getpid())+",\"error\":\""+escaped+"\"}");
}
void retiring() {
    try {
        require(requested.load(),"Engine retired before the Activity quit request");
        auto* runtime=vm.load();require(runtime!=nullptr,"No runtime at shutdown");
        const auto before=runtime->lifetime_status();
        require(before.active_calls>0&&before.owned_roots>=2,"No held managed ownership at real shutdown");
        held_calls.store(before.active_calls);held_roots.store(before.owned_roots);
        release.store(true);
        // Only signal owned work here. The production observer, not the fixture,
        // must close admission and wait before it forwards the original shutdown.
    } catch(const std::exception& error) {release.store(true);failed(error.what());}
}
void run() {
    try {
        std::string error;
        require(il2cpp::start_observer("libil2cpp.so",error,[](auto& value){vm.store(&value);},retiring),error.c_str());
        until([]{return vm.load()!=nullptr;},"Engine readiness was not observed");
        auto* runtime=vm.load();
        std::string corlib;
        {auto scope=runtime->attach();require(bool(scope),"Initial attach failed");corlib=runtime->api().image_get_name(runtime->api().get_corlib());}
        const auto klass=need(runtime->find_class(corlib.c_str(),"System","Math"));
        method=need(runtime->find_method(klass,"Abs","System.Int32",{"System.Int32"},true));
        std::int32_t input=-41;auto result=runtime->invoke(method,nullptr,{&input});
        require(bool(result)&&need(runtime->unbox<std::int32_t>(result.value))==41,"Managed call before shutdown failed");
        result.value={};
        retained=need(runtime->string("shutdown-controller-root"));
        held=std::thread([runtime] {
            auto scope=runtime->attach();auto root=runtime->string("shutdown-held-root");
            entered.store(bool(scope)&&bool(root));
            while(!release.load())usleep(1000);
            usleep(120000);
            late_rejected.store(!runtime->attach());
            const auto state=runtime->lifetime_status();
            barrier_waiting.store(state.draining&&!state.quiesced&&state.active_calls>0&&state.owned_roots>=2);
        });
        until([]{return entered.load();},"Held managed scope did not enter");
        std::this_thread::sleep_for(std::chrono::seconds(5));
        requested.store(true);
        {std::ofstream out(prefix+".request.tmp");out<<"quit:1";}
        require(!std::rename((prefix+".request.tmp").c_str(),(prefix+".command").c_str()),"Could not publish Activity quit request");
        __android_log_print(ANDROID_LOG_INFO,"GuestLifecycle","awaiting real engine shutdown pid=%d",getpid());
        until([]{return release.load();},"No real engine shutdown callback");
        const auto begin=std::chrono::steady_clock::now();
        until([runtime]{return runtime->lifetime_status().quiesced;},"Production shutdown barrier did not drain");
        if(held.joinable())held.join();
        const auto elapsed=std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-begin).count();
        const auto after=runtime->lifetime_status();
        require(!after.active_calls&&!after.owned_roots&&!after.accepting,"Production drain left ownership live");
        require(barrier_waiting.load()&&late_rejected.load(),"Production barrier did not wait or reject late admission");
        std::int32_t value=-41;
        require(!runtime->invoke(method,nullptr,{&value})&&!retained.get(),"Stale managed binding/root survived shutdown");
        std::ostringstream output;
        output<<"{\"passed\":true,\"pid\":"<<getpid()<<",\"realShutdownCallback\":true,\"productionBarrierWaited\":true,\"heldCalls\":"<<held_calls.load()
              <<",\"heldRoots\":"<<held_roots.load()<<",\"observedDrainMicroseconds\":"<<elapsed
              <<",\"lateAdmissionRejected\":true,\"staleMethodRejected\":true,\"rootsDrained\":true}";
        save(output.str());
    } catch(const std::exception& error) {
        release.store(true);if(held.joinable())held.join();failed(error.what());
    }
}
}
features::Runtime& runtime() {static features::Runtime value({});return value;}
void start(const std::string&,const std::string& data) {
    prefix=data+"/files/" GUEST_LIFECYCLE_MARKER;
    {std::ifstream owner(prefix+".owner");int pid{};owner>>pid;if(pid!=getpid())return;}
    std::thread(run).detach();
}
}
