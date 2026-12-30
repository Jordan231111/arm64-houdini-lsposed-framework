// Owned counter with independently named load/store instructions for live attribution.
#include <jni.h>
#include <dlfcn.h>
#include <chrono>
#include <cstdint>
#include <sstream>
#include <thread>
#include <atomic>
#include <unistd.h>
extern "C" void trace_step(std::uint64_t*);
extern "C" char trace_load[],trace_store[];
extern "C" void trace_adjacent(std::uint64_t*);
extern "C" char adjacent_load[],adjacent_store[];
asm(R"(
.text
.p2align 4
.hidden trace_step,trace_load,trace_store
.global trace_step,trace_load,trace_store
.type trace_step,%function
trace_step:
trace_load: ldr x9,[x0]
add x9,x9,#1
trace_store: str x9,[x0]
ret
.size trace_step,.-trace_step
.p2align 4
.hidden trace_adjacent,adjacent_load,adjacent_store
.global trace_adjacent,adjacent_load,adjacent_store
.type trace_adjacent,%function
trace_adjacent:
adjacent_load: ldr x9,[x0]
adjacent_store: str x9,[x0]
ret
.size trace_adjacent,.-trace_adjacent
)");
alignas(8) static std::uint64_t counter;
static std::atomic<int> trace_tid{};
extern "C" JNIEXPORT jlong guest_probe(JNIEnv*,jclass) {
    static std::string report;
    Dl_info image{};
    dladdr(reinterpret_cast<void*>(trace_step),&image);
    for(int i=0;i<1000000;++i) { trace_step(&counter); trace_adjacent(&counter); }
    std::ostringstream text;
    text<<"{\"passed\":true,\"pid\":"<<getpid()<<",\"counter\":\"0x"<<std::hex<<reinterpret_cast<std::uintptr_t>(&counter)
        <<"\",\"guestLoad\":\"0x"<<reinterpret_cast<std::uintptr_t>(trace_load)
        <<"\",\"guestStore\":\"0x"<<reinterpret_cast<std::uintptr_t>(trace_store)
        <<"\",\"adjacentLoad\":\"0x"<<reinterpret_cast<std::uintptr_t>(adjacent_load)
        <<"\",\"adjacentStore\":\"0x"<<reinterpret_cast<std::uintptr_t>(adjacent_store)
        <<"\",\"guestBase\":\"0x"<<reinterpret_cast<std::uintptr_t>(image.dli_fbase)
        <<"\",\"warmupCalls\":1000000,\"durationSeconds\":180}";
    report=text.str();
    std::thread([] {
        trace_tid.store(gettid(),std::memory_order_release);
        const auto end=std::chrono::steady_clock::now()+std::chrono::seconds(180);
        while(std::chrono::steady_clock::now()<end) {
            for(int i=0;i<1000;++i) { trace_step(&counter); trace_adjacent(&counter); }
            usleep(1000);
        }
    }).detach();
    while(!trace_tid.load(std::memory_order_acquire)) std::this_thread::yield();
    report.pop_back(); report+=",\"tid\":"+std::to_string(trace_tid.load())+"}";
    return reinterpret_cast<jlong>(report.c_str());
}
