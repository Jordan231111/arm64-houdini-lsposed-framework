#include "guest_hook.h"
#include <jni.h>
#include <atomic>
#include <cstring>
#include <sstream>
#include <stdexcept>
#include <thread>
#include <vector>
#include <chrono>

extern "C" int qa_add(int,int), qa_adjacent(), qa_x16(int,int), qa_x17(int,int), qa_return(int,int), qa_branch(int,int), qa_cbz(int,int), qa_tbz(int,int);
extern "C" std::uintptr_t qa_adr(), qa_adrp(), qa_literal(), qa_literal_w(), qa_literal_signed();
extern "C" int qa_call(int,int), qa_bti(int,int), qa_pac(int,int), qa_blr(int,int), qa_simd_literal(int,int), qa_prefetch(int,int);
asm(R"(
.text
.hidden qa_add,qa_adjacent,qa_x16,qa_branch,qa_cbz,qa_tbz,qa_adr,qa_adrp,qa_literal,qa_call,qa_bti,qa_pac
.hidden qa_x17,qa_return,qa_literal_w,qa_literal_signed,qa_blr,qa_simd_literal,qa_prefetch
.p2align 4
.global qa_add
.type qa_add,%function
qa_add: add w0,w0,w1
ret
.size qa_add,.-qa_add
.global qa_adjacent
.type qa_adjacent,%function
qa_adjacent: mov w0,#29
ret
.size qa_adjacent,.-qa_adjacent
.global qa_x16
.type qa_x16,%function
qa_x16: mov x16,#9
add w0,w0,w16
ret
.global qa_x17
.type qa_x17,%function
qa_x17: mov x17,#11
add w0,w0,w17
ret
.global qa_return
.type qa_return,%function
qa_return: ret
.global qa_branch
.type qa_branch,%function
qa_branch: b qa_add
.global qa_cbz
.type qa_cbz,%function
qa_cbz: cbz w0,1f
add w0,w0,w1
ret
1: mov w0,#41
ret
.global qa_tbz
.type qa_tbz,%function
qa_tbz: tbz w0,#0,1f
add w0,w0,w1
ret
1: mov w0,#43
ret
.global qa_adr
.type qa_adr,%function
qa_adr: adr x0,qa_add
ret
.global qa_adrp
.type qa_adrp,%function
qa_adrp: adrp x0,qa_add
ret
.global qa_literal
.type qa_literal,%function
qa_literal: ldr x0,1f
ret
.p2align 3
1: .quad 1234567
.global qa_literal_w
.type qa_literal_w,%function
qa_literal_w: ldr w0,1f
ret
1: .word 0x89abcdef
.global qa_literal_signed
.type qa_literal_signed,%function
qa_literal_signed: ldrsw x0,1f
ret
1: .word -123
.global qa_call
.type qa_call,%function
qa_call: bl qa_add
ret
.global qa_bti
.type qa_bti,%function
qa_bti: .inst 0xd503245f
ret
.global qa_pac
.type qa_pac,%function
qa_pac: .inst 0xd503233f
ret
.global qa_blr
.type qa_blr,%function
qa_blr: blr x0
ret
.global qa_simd_literal
.type qa_simd_literal,%function
qa_simd_literal: .inst 0x5c000040
ret
.global qa_prefetch
.type qa_prefetch,%function
qa_prefetch: .inst 0xd8000040
ret
)");
namespace {
using Binary = int(*)(int,int);
using Pointer = std::uintptr_t(*)();
guest::Hook binary_hook, pointer_hook;
std::atomic<int> factor{3};
std::atomic<unsigned> calls{};
int proxy(int a,int b) {
    calls.fetch_add(1, std::memory_order_relaxed);
    return reinterpret_cast<Binary>(binary_hook.original.load(std::memory_order_acquire))(a,b) * factor.load();
}
std::uintptr_t pointer_proxy() {
    return reinterpret_cast<Pointer>(pointer_hook.original.load(std::memory_order_acquire))() + 1;
}
std::uint32_t instruction(std::uintptr_t address) {
    std::uint32_t word; std::memcpy(&word,reinterpret_cast<void*>(address),4); return word;
}
void require(bool ok,const std::string& what) { if (!ok) throw std::runtime_error(what); }
double measure(Binary fn) {
    std::int64_t total=0;
    const auto start=std::chrono::steady_clock::now();
    for(int i=0;i<100000;++i) total+=fn(i&15,3);
    const auto end=std::chrono::steady_clock::now();
    static std::atomic<std::int64_t> sink;
    sink.store(total);
    return std::chrono::duration<double,std::nano>(end-start).count()/100000;
}
}
extern "C" JNIEXPORT jlong guest_probe(JNIEnv*,jclass) {
    static std::string report;
    try {
        unsigned checks=0;
        for (auto fn : {qa_add,qa_x16,qa_x17,qa_return,qa_branch,qa_cbz,qa_tbz}) {
            const auto address=reinterpret_cast<std::uintptr_t>(fn);
            auto before=instruction(address);
            int a{},b{};
            for(int n=0;n<10000;++n) { a=fn(0,3); b=fn(1,3); }
            auto installed=guest::install(binary_hook,address,reinterpret_cast<std::uintptr_t>(proxy),before);
            require(installed.ok,installed.message);
            require(fn(0,3)==a*3 && fn(1,3)==b*3,"Redirect/relocation mismatch");
            require(reinterpret_cast<Binary>(binary_hook.original.load())(1,3)==b,"Call-original mismatch");
            require(qa_adjacent()==29,"Adjacent short function changed");
            auto removed=guest::remove(binary_hook);
            require(removed.ok,removed.message);
            require(fn(0,3)==a && fn(1,3)==b && instruction(address)==before,"Restoration mismatch");
            require(guest::release_quiescent(binary_hook),"Release failed"); ++checks;
        }
        for (auto fn : {qa_adr,qa_adrp,qa_literal,qa_literal_w,qa_literal_signed}) {
            auto address=reinterpret_cast<std::uintptr_t>(fn), value=fn();
            auto installed=guest::install(pointer_hook,address,reinterpret_cast<std::uintptr_t>(pointer_proxy),instruction(address));
            require(installed.ok,installed.message);
            require(fn()==value+1,"PC-relative relocation mismatch");
            require(guest::remove(pointer_hook).ok && fn()==value,"PC-relative restoration mismatch");
            require(guest::release_quiescent(pointer_hook),"Release failed"); ++checks;
        }
        for (auto fn : {qa_call,qa_bti,qa_pac,qa_blr,qa_simd_literal,qa_prefetch}) {
            auto address=reinterpret_cast<std::uintptr_t>(fn); auto before=instruction(address);
            auto installed=guest::install(binary_hook,address,reinterpret_cast<std::uintptr_t>(proxy),before);
            require(!installed.ok && !installed.active && instruction(address)==before,"Unsupported entry was modified");
            require(guest::release_quiescent(binary_hook),"Rejected entry cleanup failed"); ++checks;
        }
        auto address=reinterpret_cast<std::uintptr_t>(qa_add), replacement=reinterpret_cast<std::uintptr_t>(proxy);
        auto before=instruction(address);
        const double baseline_ns=measure(qa_add);
        require(!guest::install(binary_hook,address,replacement,before^1).ok,"Mismatch was accepted"); ++checks;
        require(guest::install(binary_hook,address,replacement,before).ok,"Concurrent fixture install failed");
        const double hooked_ns=measure(qa_add);
        const double original_ns=measure(reinterpret_cast<Binary>(binary_hook.original.load()));
        guest::Hook second;
        require(!guest::install(second,address,replacement,instruction(address)).ok,"Duplicate owner accepted"); ++checks;
        std::atomic<bool> failed{};
        std::vector<std::thread> threads;
        calls.store(0);
        for(int t=0;t<4;++t) threads.emplace_back([&] {
            for(int n=0;n<10000;++n) { int value=qa_add(2,3); if(value!=5&&value!=15) failed.store(true); }
        });
        for(int n=0;n<10000;++n) factor.store(n%2?1:3);
        for(auto& thread:threads) thread.join();
        require(!failed.load() && calls.load()==40000,"Concurrent call-original or gate failure"); ++checks;
        factor.store(3);
        for(int n=0;n<100;++n) {
            require(guest::remove(binary_hook).ok && qa_add(2,3)==5,"Repeated restore failed");
            require(guest::install(binary_hook,address,replacement,before).ok && qa_add(2,3)==15,"Repeated install failed");
        }
        require(guest::remove(binary_hook).ok && guest::release_quiescent(binary_hook),"Final cleanup failed"); ++checks;
        std::ostringstream out;
        out<<"{\"passed\":true,\"checks\":"<<checks<<",\"warmupCallsPerFunction\":20000,\"concurrentProxyCalls\":40000,\"restoreCycles\":100"
           <<",\"timingIterations\":100000,\"baselineNsPerCall\":"<<baseline_ns
           <<",\"hookedNsPerCall\":"<<hooked_ns<<",\"originalNsPerCall\":"<<original_ns<<"}";
        report=out.str();
    } catch(const std::exception& error) {
        report="{\"passed\":false,\"error\":\""+std::string(error.what())+"\"}";
    }
    return reinterpret_cast<jlong>(report.c_str());
}
