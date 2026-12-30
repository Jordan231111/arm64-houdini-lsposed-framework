// Owned gated accesses at each ordinary integer width; no engine or app binding.
#include "native_utils.h"
#include <jni.h>
#include <dlfcn.h>
#include <atomic>
#include <chrono>
#include <fstream>
#include <sstream>
#include <thread>
#include <unistd.h>
extern "C" void integer_step(void*);
extern "C" char integer_load8[],integer_store8[],integer_load16[],integer_store16[];
extern "C" char integer_load32[],integer_store32[],integer_load64[],integer_store64[];
asm(R"(
.text
.p2align 4
.hidden integer_step,integer_load8,integer_store8,integer_load16,integer_store16
.hidden integer_load32,integer_store32,integer_load64,integer_store64
.global integer_step,integer_load8,integer_store8,integer_load16,integer_store16
.global integer_load32,integer_store32,integer_load64,integer_store64
.type integer_step,%function
integer_step:
integer_load8: ldrb w9,[x0]
add w9,w9,#1
integer_store8: strb w9,[x0]
integer_load16: ldrh w9,[x0]
add w9,w9,#1
integer_store16: strh w9,[x0]
integer_load32: ldr w9,[x0]
add w9,w9,#1
integer_store32: str w9,[x0]
integer_load64: ldr x9,[x0]
add x9,x9,#1
integer_store64: str x9,[x0]
ret
.size integer_step,.-integer_step
)");
#ifndef GUEST_INTEGER_OFFSET
#define GUEST_INTEGER_OFFSET 0
#endif
static_assert(GUEST_INTEGER_OFFSET==0||GUEST_INTEGER_OFFSET==4);
alignas(8) static unsigned char storage[16]{};
static auto* const counter=storage+GUEST_INTEGER_OFFSET;
static std::atomic<int> worker_tid;
extern "C" JNIEXPORT jlong guest_probe(JNIEnv* env,jclass cls) {
    static std::string report;
    const std::uint64_t initial=7; std::memcpy(counter,&initial,sizeof(initial));
    auto field=env->GetStaticFieldID(cls,"filesDir","Ljava/lang/String;");
    auto text=static_cast<jstring>(env->GetStaticObjectField(cls,field));
    const auto folder=native_utils::copy_utf_chars(env,text);
    env->DeleteLocalRef(text);
    std::thread([folder] {
        worker_tid.store(gettid(),std::memory_order_release);
        const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(90);
        while(std::chrono::steady_clock::now()<deadline&&!std::ifstream(folder+"/jit-cold.go").good()) usleep(20000);
        if(!std::ifstream(folder+"/jit-cold.go").good()) return;
        for(unsigned i=0;i<2;++i) integer_step(counter);
        std::uint64_t value{}; std::memcpy(&value,counter,sizeof(value));
        std::ofstream(folder+"/jit-cold.done")<<value;
        std::this_thread::sleep_for(std::chrono::seconds(30));
    }).detach();
    while(!worker_tid.load(std::memory_order_acquire)) std::this_thread::yield();
    Dl_info image{}; dladdr(reinterpret_cast<void*>(integer_step),&image);
    std::ostringstream out;
    out<<"{\"prepared\":true,\"pid\":"<<getpid()<<",\"tid\":"<<worker_tid.load()<<",\"counter\":\"0x"<<std::hex
       <<reinterpret_cast<std::uintptr_t>(counter)<<"\",\"guestBase\":\"0x"<<reinterpret_cast<std::uintptr_t>(image.dli_fbase)<<'"';
    const char* locations[]{integer_load8,integer_store8,integer_load16,integer_store16,
                            integer_load32,integer_store32,integer_load64,integer_store64};
    const char* names[]{"guestLoad8","guestStore8","guestLoad16","guestStore16",
                        "guestLoad32","guestStore32","guestLoad64","guestStore64"};
    for(unsigned i=0;i<8;++i) out<<",\""<<names[i]<<"\":\"0x"<<reinterpret_cast<std::uintptr_t>(locations[i])<<'"';
    out<<",\"counterOffset\":"<<GUEST_INTEGER_OFFSET<<",\"warmupCalls\":0}";
    report=out.str(); return reinterpret_cast<jlong>(report.c_str());
}
