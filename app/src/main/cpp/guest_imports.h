#pragma once
#include <link.h>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace guest {
struct ImportSlots { std::vector<std::uintptr_t> slots; std::string error; };
// Ordinary AArch64 ELF64 PLT RELA imports only. No packed relocations,
// authenticated pointers, symbol-version guessing or linker-private structures.
inline ImportSlots import_slots(std::uintptr_t image_base,const char* requested) {
    struct Query { std::uintptr_t base; const char* name; ImportSlots result; } query{image_base,requested,{}};
    if(!requested||!*requested||std::strlen(requested)>256) return {{},"Invalid import name"};
    dl_iterate_phdr([](dl_phdr_info* image,std::size_t,void* context) {
        auto& query=*static_cast<Query*>(context);
        if(image->dlpi_addr!=query.base) return 0;
        auto bounded=[&](std::uintptr_t address,std::size_t size,bool data=false) {
            for(unsigned i=0;i<image->dlpi_phnum;++i) {
                const auto& p=image->dlpi_phdr[i];
                if(p.p_type!=PT_LOAD||!(p.p_flags&PF_R)||(data&&(p.p_flags&PF_X))||p.p_vaddr>UINTPTR_MAX-query.base) continue;
                const auto low=query.base+p.p_vaddr;
                if(p.p_memsz>UINTPTR_MAX-low) continue;
                if(address>=low&&address-low<=p.p_memsz&&size<=p.p_memsz-(address-low)) return true;
            }
            return false;
        };
        auto pointer=[&](std::uintptr_t value) {
            if(value<=UINTPTR_MAX-query.base&&bounded(query.base+value,1)) return query.base+value;
            return bounded(value,1)?value:std::uintptr_t{};
        };
        Elf64_Ehdr header{};
        if(!bounded(query.base,sizeof(header))) { query.result.error="Unreadable ELF header"; return 1; }
        std::memcpy(&header,reinterpret_cast<void*>(query.base),sizeof(header));
        if(std::memcmp(header.e_ident,ELFMAG,SELFMAG)||header.e_ident[EI_CLASS]!=ELFCLASS64||header.e_machine!=EM_AARCH64) {
            query.result.error="Expected an AArch64 ELF64 image"; return 1;
        }
        std::uintptr_t symbols{},strings{},relocations{};
        std::size_t string_size{},symbol_size{},relocation_size{};
        std::uint64_t relocation_type{};
        bool terminated=false;
        for(unsigned i=0;i<image->dlpi_phnum;++i) {
            const auto& p=image->dlpi_phdr[i];
            if(p.p_type!=PT_DYNAMIC||p.p_vaddr>UINTPTR_MAX-query.base) continue;
            const auto start=query.base+p.p_vaddr;
            if(!bounded(start,p.p_memsz)) break;
            for(std::size_t offset=0;offset+sizeof(Elf64_Dyn)<=p.p_memsz;offset+=sizeof(Elf64_Dyn)) {
                Elf64_Dyn value{}; std::memcpy(&value,reinterpret_cast<void*>(start+offset),sizeof(value));
                if(value.d_tag==DT_NULL) { terminated=true; break; }
                switch(value.d_tag) {
                    case DT_SYMTAB:symbols=pointer(value.d_un.d_ptr);break;
                    case DT_STRTAB:strings=pointer(value.d_un.d_ptr);break;
                    case DT_STRSZ:string_size=value.d_un.d_val;break;
                    case DT_SYMENT:symbol_size=value.d_un.d_val;break;
                    case DT_JMPREL:relocations=pointer(value.d_un.d_ptr);break;
                    case DT_PLTRELSZ:relocation_size=value.d_un.d_val;break;
                    case DT_PLTREL:relocation_type=value.d_un.d_val;break;
                }
            }
            break;
        }
        if(!terminated||!symbols||!strings||!relocations||symbol_size!=sizeof(Elf64_Sym)||
           relocation_type!=DT_RELA||relocation_size%sizeof(Elf64_Rela)||relocation_size>16*1024*1024||
           !bounded(strings,string_size)||!bounded(relocations,relocation_size)) {
            query.result.error="Ordinary bounded PLT RELA metadata is unavailable"; return 1;
        }
        const auto length=std::strlen(query.name);
        for(std::size_t offset=0;offset<relocation_size;offset+=sizeof(Elf64_Rela)) {
            Elf64_Rela relocation{}; std::memcpy(&relocation,reinterpret_cast<void*>(relocations+offset),sizeof(relocation));
            if(ELF64_R_TYPE(relocation.r_info)!=R_AARCH64_JUMP_SLOT) continue;
            const auto index=ELF64_R_SYM(relocation.r_info);
            if(index>(UINTPTR_MAX-symbols)/sizeof(Elf64_Sym)) continue;
            const auto location=symbols+index*sizeof(Elf64_Sym);
            if(!bounded(location,sizeof(Elf64_Sym))) continue;
            Elf64_Sym symbol{}; std::memcpy(&symbol,reinterpret_cast<void*>(location),sizeof(symbol));
            if(ELF64_ST_TYPE(symbol.st_info)!=STT_FUNC&&ELF64_ST_TYPE(symbol.st_info)!=STT_NOTYPE) continue;
            if(symbol.st_name>=string_size||length>=string_size-symbol.st_name) continue;
            const auto* name=reinterpret_cast<const char*>(strings+symbol.st_name);
            if(std::memcmp(name,query.name,length)||name[length]) continue;
            if(relocation.r_offset>UINTPTR_MAX-query.base) continue;
            const auto slot=query.base+relocation.r_offset;
            if(slot%alignof(void*)||!bounded(slot,sizeof(void*),true)) continue;
            query.result.slots.push_back(slot);
        }
        if(query.result.slots.empty()) query.result.error="No ordinary import slot matches this symbol";
        return 1;
    },&query);
    if(query.result.slots.empty()&&query.result.error.empty()) query.result.error="Guest image is absent";
    return query.result;
}
}
