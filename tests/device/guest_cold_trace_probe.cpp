// Owned, gated cold instructions. The collector attaches before the first call.
#include "native_utils.h"
#include <jni.h>
#include <dlfcn.h>
#include <atomic>
#include <chrono>
#include <fstream>
#include <sstream>
#include <thread>
#include <unistd.h>
extern "C" void cold_step(std::uint64_t*);
extern "C" char cold_load[],cold_store[];
asm(R"(
.text
.p2align 4
.hidden cold_step,cold_load,cold_store
.global cold_step,cold_load,cold_store
.type cold_step,%function
cold_step:
cold_load: ldr x9,[x0]
add x9,x9,#1
cold_store: str x9,[x0]
ret
.size cold_step,.-cold_step
)");
alignas(8) static std::uint64_t value=7;
static std::atomic<int> worker_tid;
extern "C" JNIEXPORT jlong guest_probe(JNIEnv* env,jclass cls) {
    static std::string report;
    auto field=env->GetStaticFieldID(cls,"filesDir","Ljava/lang/String;");
    auto text=static_cast<jstring>(env->GetStaticObjectField(cls,field));
    const auto folder=native_utils::copy_utf_chars(env,text);
    env->DeleteLocalRef(text);
    std::thread([folder] {
        worker_tid.store(gettid(),std::memory_order_release);
        const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(90);
        while(std::chrono::steady_clock::now()<deadline&&!std::ifstream(folder+"/jit-cold.go").good()) usleep(20000);
        if(!std::ifstream(folder+"/jit-cold.go").good()) return;
        for(unsigned i=0;i<2;++i) cold_step(&value);
        std::ofstream(folder+"/jit-cold.done")<<value;
        // Keep the scoped thread identity alive for post-capture verification.
        std::this_thread::sleep_for(std::chrono::seconds(30));
    }).detach();
    while(!worker_tid.load(std::memory_order_acquire)) std::this_thread::yield();
    Dl_info image{}; dladdr(reinterpret_cast<void*>(cold_step),&image);
    std::ostringstream out;
    out<<"{\"prepared\":true,\"pid\":"<<getpid()<<",\"tid\":"<<worker_tid.load()<<",\"counter\":\"0x"<<std::hex
       <<reinterpret_cast<std::uintptr_t>(&value)<<"\",\"guestBase\":\"0x"<<reinterpret_cast<std::uintptr_t>(image.dli_fbase)
       <<"\",\"guestLoad\":\"0x"<<reinterpret_cast<std::uintptr_t>(cold_load)<<"\",\"guestStore\":\"0x"
       <<reinterpret_cast<std::uintptr_t>(cold_store)<<"\",\"warmupCalls\":0}";
    report=out.str(); return reinterpret_cast<jlong>(report.c_str());
}
