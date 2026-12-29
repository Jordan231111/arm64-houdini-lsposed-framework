// Engine-container acceptance: inspect a real guest image and exercise only our
// own native functions. This does not validate Unreal reflection or gameplay.
#define guest_probe guest_hook_selftest
#include "guest_hook_probe.cpp"
#undef guest_probe
#include "native_utils.h"
#include <elf.h>
#ifndef GUEST_ENGINE_LIBRARY
#define GUEST_ENGINE_LIBRARY "libUE4.so"
#endif
extern "C" JNIEXPORT jlong guest_probe(JNIEnv*,jclass) {
    static std::string output;
    std::thread worker([&] {
        auto image=native_utils::find_module_info(GUEST_ENGINE_LIBRARY);
        if(!image.valid) { output="{\"engineFound\":false}"; return; }
        auto maps=native_utils::process_ranges();
        bool header_readable=false;
        for(const auto& map:maps) if(map.readable && map.contains(image.base,sizeof(Elf64_Ehdr))) header_readable=true;
        if(!header_readable) { output="{\"error\":\"Guest ELF header unreadable\"}"; return; }
        Elf64_Ehdr header{};
        std::memcpy(&header,reinterpret_cast<void*>(image.base),sizeof(header));
        if(std::memcmp(header.e_ident,ELFMAG,SELFMAG)!=0||header.e_machine!=EM_AARCH64) {
            output="{\"error\":\"Unexpected guest ELF identity\"}"; return;
        }
        auto selftest=reinterpret_cast<const char*>(guest_hook_selftest(nullptr,nullptr));
        unsigned executable=0;
        for(const auto& range:image.ranges) if(range.executable) ++executable;
        std::ostringstream report;
        report<<"{\"engineFound\":true,\"engineLibrary\":\""<<GUEST_ENGINE_LIBRARY
              <<"\",\"elfMachine\":"<<header.e_machine<<",\"guestExecutableSegments\":"<<executable
              <<",\"jniExportFound\":"<<(native_utils::resolve_export(image.base,"JNI_OnLoad")?"true":"false")
              <<",\"ownedHookChecks\":"<<selftest<<",\"engineObjectAccessTested\":false}";
        output=report.str();
    });
    worker.join(); return reinterpret_cast<jlong>(output.c_str());
}
