// Owned guest code and explicit quiescence for observing translation retirement.
#include "guest_hook.h"
#include "native_utils.h"
#include <atomic>
#include <chrono>
#include <cstring>
#include <dlfcn.h>
#include <fstream>
#include <jni.h>
#include <sstream>
#include <thread>
#include <unistd.h>
extern "C" void mapping_step(std::uint64_t*);
extern "C" char mapping_load[],mapping_store[];
asm(R"(
.text
.p2align 4
.hidden mapping_step,mapping_load,mapping_store
.global mapping_step,mapping_load,mapping_store
.type mapping_step,%function
mapping_step:
mapping_load: ldr x9,[x0]
add x9,x9,#1
mapping_store: str x9,[x0]
ret
.size mapping_step,.-mapping_step
)");
namespace {
alignas(8) std::uint64_t counter;
std::atomic<int> worker_tid{};
guest::Hook hook;
void proxy(std::uint64_t* value) {
    reinterpret_cast<void(*)(std::uint64_t*)>(hook.original.load())(value);
    *value+=100;
}
void publish(const std::string& folder,const std::string& command,const char* phase,const std::string& error={}) {
    std::uint32_t word{};std::memcpy(&word,mapping_load,4);
    std::ostringstream out;
    out<<"{\"command\":\""<<command<<"\",\"phase\":\""<<phase<<"\",\"counter\":"<<counter
       <<",\"word\":"<<word<<",\"hookActive\":"<<(hook.active.load()?"true":"false")
       <<",\"error\":\""<<error<<"\"}";
    {std::ofstream stream(folder+"/mapping.tmp");stream<<out.str();}
    std::rename((folder+"/mapping.tmp").c_str(),(folder+"/mapping.state").c_str());
}
}
extern "C" JNIEXPORT jlong guest_probe(JNIEnv* env,jclass cls) {
    static std::string report;
    auto field=env->GetStaticFieldID(cls,"filesDir","Ljava/lang/String;");
    auto text=static_cast<jstring>(env->GetStaticObjectField(cls,field));
    auto folder=native_utils::copy_utf_chars(env,text);env->DeleteLocalRef(text);
    for(unsigned i=0;i<1000000;++i) mapping_step(&counter);
    std::thread([folder] {
        worker_tid.store(gettid(),std::memory_order_release);
        bool running=true;std::string previous;
        const auto end=std::chrono::steady_clock::now()+std::chrono::minutes(10);
        while(std::chrono::steady_clock::now()<end) {
            std::ifstream input(folder+"/mapping.command");std::string command;std::getline(input,command);
            if(!command.empty()&&command!=previous) {
                previous=command;
                if(command.starts_with("pause:")) {running=false;publish(folder,command,"paused");}
                else if(command.starts_with("patch:")&&!running) {
                    auto result=guest::install(hook,reinterpret_cast<std::uintptr_t>(mapping_step),
                        reinterpret_cast<std::uintptr_t>(proxy),0xf9400009U);
                    publish(folder,command,"patched",result?"":result.message);
                } else if(command.starts_with("restore:")&&!running) {
                    auto result=guest::remove(hook);publish(folder,command,"restored",result?"":result.message);
                } else if(command.starts_with("run:")) {
                    const auto before=counter;mapping_step(&counter);
                    const auto expected=hook.active.load()?101:1;
                    if(counter-before!=static_cast<unsigned>(expected)) {publish(folder,command,"failed","Unexpected computation");break;}
                    running=true;publish(folder,command,"running");
                } else if(command.starts_with("finish:")) {running=false;publish(folder,command,"finished");break;}
                else publish(folder,command,"rejected","Pause before modifying owned code");
            }
            if(running) for(unsigned i=0;i<1000;++i) mapping_step(&counter);
            usleep(1000);
        }
        guest::remove(hook);guest::release_quiescent(hook);
    }).detach();
    while(!worker_tid.load(std::memory_order_acquire)) std::this_thread::yield();
    Dl_info image{};dladdr(reinterpret_cast<void*>(mapping_step),&image);
    std::ostringstream out;
    out<<"{\"passed\":true,\"pid\":"<<getpid()<<",\"tid\":"<<worker_tid.load()<<",\"counter\":\"0x"<<std::hex
       <<reinterpret_cast<std::uintptr_t>(&counter)<<"\",\"guestBase\":\"0x"<<reinterpret_cast<std::uintptr_t>(image.dli_fbase)
       <<"\",\"guestLoad\":\"0x"<<reinterpret_cast<std::uintptr_t>(mapping_load)<<"\",\"guestStore\":\"0x"
       <<reinterpret_cast<std::uintptr_t>(mapping_store)<<"\",\"warmupCalls\":1000000,\"durationSeconds\":600}";
    report=out.str();return reinterpret_cast<jlong>(report.c_str());
}
