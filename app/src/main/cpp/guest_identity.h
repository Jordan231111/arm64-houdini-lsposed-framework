#pragma once
#include <link.h>
#include <cstdint>
#include <cstring>
#include <string>

namespace guest {
inline std::string image_build_id(std::uintptr_t base) {
    struct Query { std::uintptr_t base; std::string id; } query{base,{}};
    dl_iterate_phdr([](dl_phdr_info* image,std::size_t,void* context) {
        auto& q=*static_cast<Query*>(context);
        if(image->dlpi_addr!=q.base) return 0;
        for(unsigned i=0;i<image->dlpi_phnum;++i) {
            const auto& segment=image->dlpi_phdr[i];
            if(segment.p_type!=PT_NOTE||segment.p_memsz>1024*1024||segment.p_vaddr>UINTPTR_MAX-q.base) continue;
            const auto start=q.base+segment.p_vaddr;
            bool readable=false;
            for(unsigned j=0;j<image->dlpi_phnum;++j) {
                const auto& load=image->dlpi_phdr[j];
                if(load.p_type!=PT_LOAD||!(load.p_flags&PF_R)||load.p_vaddr>UINTPTR_MAX-q.base) continue;
                const auto lo=q.base+load.p_vaddr;
                if(start>=lo&&start-lo<=load.p_memsz&&segment.p_memsz<=load.p_memsz-(start-lo)) readable=true;
            }
            if(!readable) continue;
            std::size_t cursor=0;
            while(cursor+sizeof(ElfW(Nhdr))<=segment.p_memsz) {
                ElfW(Nhdr) note{}; std::memcpy(&note,reinterpret_cast<void*>(start+cursor),sizeof(note));
                cursor+=sizeof(note);
                const auto name=(std::uint64_t(note.n_namesz)+3)&~std::uint64_t(3);
                const auto desc=(std::uint64_t(note.n_descsz)+3)&~std::uint64_t(3);
                if(name>segment.p_memsz-cursor||desc>segment.p_memsz-cursor-name) break;
                if(note.n_type==NT_GNU_BUILD_ID&&note.n_namesz==4&&note.n_descsz>0&&note.n_descsz<=64&&
                   std::memcmp(reinterpret_cast<void*>(start+cursor),"GNU",4)==0) {
                    const auto* bytes=reinterpret_cast<const unsigned char*>(start+cursor+name);
                    constexpr char digits[]="0123456789abcdef";
                    for(unsigned k=0;k<note.n_descsz;++k) { q.id+=digits[bytes[k]>>4]; q.id+=digits[bytes[k]&15]; }
                    return 1;
                }
                cursor+=name+desc;
            }
        }
        return 1;
    },&query);
    return query.id;
}
}
