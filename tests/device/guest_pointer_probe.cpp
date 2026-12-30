#include "guest_hook.h"
#include "guest_imports.h"
#include "native_utils.h"
#include <jni.h>
#include <dlfcn.h>
#include <sstream>
#include <time.h>

extern "C" int pointer_original(int value) { return value+1; }
extern "C" int pointer_call(int);
extern "C" std::uintptr_t pointer_slot;
asm(R"(
.pushsection .data.rel.ro,"aw",%progbits
.p2align 3
.hidden pointer_slot
.global pointer_slot
pointer_slot: .xword pointer_original
.popsection
.text
.p2align 2
.hidden pointer_call
.global pointer_call
.type pointer_call,%function
pointer_call:
adrp x9,pointer_slot
ldr x9,[x9,:lo12:pointer_slot]
br x9
.size pointer_call,.-pointer_call
)");
namespace {
guest::PointerHook hook;
int replacement(int value) { return reinterpret_cast<int(*)(int)>(hook.original.load())(value)*3; }
void require(bool value,const char* error) { if(!value) throw std::runtime_error(error); }
}
extern "C" JNIEXPORT jlong guest_probe(JNIEnv*,jclass) {
    static std::string report;
    try {
        Dl_info information{}; dladdr(reinterpret_cast<void*>(pointer_call),&information);
        const auto image=native_utils::find_module_info(information.dli_fname);
        const auto slot=reinterpret_cast<std::uintptr_t>(&pointer_slot);
        const auto original=pointer_slot;
        timespec time{}; require(clock_gettime(CLOCK_MONOTONIC,&time)==0,"Clock import failed");
        const auto imports=guest::import_slots(image.base,"clock_gettime");
        require(!imports.slots.empty(),imports.error.c_str());
        for(int i=0;i<20000;++i) require(pointer_call(7)==8,"Warm baseline failed");
        for(int cycle=0;cycle<50;++cycle) {
            auto installed=guest::install_pointer(hook,image.base,slot,reinterpret_cast<std::uintptr_t>(replacement),original);
            require(bool(installed),installed.message.c_str());
            require(pointer_call(7)==24,"Warmed pointer dispatch ignored the replacement");
            require(reinterpret_cast<int(*)(int)>(hook.original.load())(7)==8,"Pointer call-original failed");
            guest::PointerHook conflict;
            require(!guest::install_pointer(conflict,image.base,slot,reinterpret_cast<std::uintptr_t>(replacement),original),
                    "Duplicate pointer owner accepted");
            require(!guest::release_pointer_quiescent(hook),"Active pointer hook released");
            auto removed=guest::remove_pointer(hook); require(bool(removed),removed.message.c_str());
            require(pointer_call(7)==8&&pointer_slot==original,"Pointer slot did not restore");
        }
        const auto maps=native_utils::process_ranges();
        for(const auto& mapping:maps) if(mapping.contains(slot,8)) require(!mapping.writable,"RELRO permissions changed");
        require(guest::release_pointer_quiescent(hook),"Pointer ownership did not release");
        report="{\"passed\":true,\"warmCalls\":20000,\"restoreCycles\":50,\"importSlotFound\":true,\"callOriginal\":true,\"relroRestored\":true}";
    } catch(const std::exception& error) {
        guest::remove_pointer(hook);
        std::string text;
        for(char c:std::string(error.what())) { if(c=='"'||c=='\\') text+='\\'; if(c>=32) text+=c; }
        report="{\"passed\":false,\"error\":\""+text+"\"}";
    }
    return reinterpret_cast<jlong>(report.c_str());
}
