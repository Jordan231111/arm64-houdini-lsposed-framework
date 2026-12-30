#pragma once
#include <link.h>
#include <cstdint>
#include <cstring>
#include <limits>

namespace guest {
// Exact-image dynamic export lookup. Runs inside dl_iterate_phdr's callback and
// checks every read against a readable PT_LOAD. No private linker layout, force
// load, guessed symbol offset, dependency search or section headers are used.
inline std::uintptr_t image_export(const dl_phdr_info& image, const char* requested) {
    const auto base = static_cast<std::uintptr_t>(image.dlpi_addr);
    auto bounded = [&](std::uintptr_t address, std::size_t size) {
        for (unsigned i=0;i<image.dlpi_phnum;++i) {
            const auto& p=image.dlpi_phdr[i];
            if(p.p_type!=PT_LOAD || !(p.p_flags&PF_R) || p.p_vaddr>UINTPTR_MAX-base) continue;
            auto lo=base+p.p_vaddr;
            if(p.p_memsz>UINTPTR_MAX-lo) continue;
            auto hi=lo+p.p_memsz;
            if(address>=lo && address<hi && size<=hi-address) return true;
        }
        return false;
    };
    auto pointer = [&](std::uintptr_t value) -> std::uintptr_t {
        if(value<=UINTPTR_MAX-base && bounded(base+value,1)) return base+value;
        return bounded(value,1)?value:0;
    };
    auto read32 = [&](std::uintptr_t address,std::uint32_t& value) {
        if(!bounded(address,4)) return false;
        std::memcpy(&value,reinterpret_cast<const void*>(address),4); return true;
    };
    auto indexed = [&](std::uintptr_t address,std::size_t index,std::size_t stride) -> std::uintptr_t {
        if(!address || index>(UINTPTR_MAX-address)/stride) return 0;
        return address+index*stride;
    };
    std::uintptr_t symbols{},strings{},gnu{},sysv{};
    std::size_t string_size{},symbol_size{};
    for(unsigned i=0;i<image.dlpi_phnum;++i) {
        const auto& ph=image.dlpi_phdr[i];
        if(ph.p_type!=PT_DYNAMIC || ph.p_vaddr>UINTPTR_MAX-base) continue;
        auto start=base+ph.p_vaddr;
        if(!bounded(start,ph.p_memsz)) return 0;
        bool terminated=false;
        for(std::size_t d=0;d<ph.p_memsz/sizeof(ElfW(Dyn));++d) {
            ElfW(Dyn) entry{};
            std::memcpy(&entry,reinterpret_cast<void*>(start+d*sizeof(entry)),sizeof(entry));
            if(entry.d_tag==DT_NULL) { terminated=true; break; }
            switch(entry.d_tag) {
                case DT_SYMTAB: symbols=pointer(entry.d_un.d_ptr); break;
                case DT_STRTAB: strings=pointer(entry.d_un.d_ptr); break;
                case DT_STRSZ: string_size=entry.d_un.d_val; break;
                case DT_SYMENT: symbol_size=entry.d_un.d_val; break;
                case DT_GNU_HASH: gnu=pointer(entry.d_un.d_ptr); break;
                case DT_HASH: sysv=pointer(entry.d_un.d_ptr); break;
            }
        }
        if(!terminated) return 0;
        break;
    }
    if(!symbols || !strings || symbol_size!=sizeof(ElfW(Sym)) || !bounded(strings,string_size)) return 0;
    const auto name_length=std::strlen(requested);
    auto match = [&](std::uint32_t index) -> std::uintptr_t {
        auto location=indexed(symbols,index,sizeof(ElfW(Sym)));
        if(!bounded(location,sizeof(ElfW(Sym)))) return 0;
        ElfW(Sym) symbol{};
        std::memcpy(&symbol,reinterpret_cast<void*>(location),sizeof(symbol));
        const auto type=ELF64_ST_TYPE(symbol.st_info), binding=ELF64_ST_BIND(symbol.st_info);
        if(symbol.st_shndx==SHN_UNDEF || (binding!=STB_GLOBAL && binding!=STB_WEAK) ||
           (type!=STT_FUNC && type!=STT_OBJECT && type!=STT_NOTYPE) ||
           ((symbol.st_other&3)!=STV_DEFAULT && (symbol.st_other&3)!=STV_PROTECTED)) return 0;
        if(symbol.st_name>=string_size || name_length>=string_size-symbol.st_name) return 0;
        const auto* name=reinterpret_cast<const char*>(strings+symbol.st_name);
        if(std::memcmp(name,requested,name_length)!=0 || name[name_length]!='\0') return 0;
        return symbol.st_shndx==SHN_ABS ? (bounded(symbol.st_value,1)?symbol.st_value:0) : pointer(symbol.st_value);
    };
    if(gnu) {
        if(!bounded(gnu,16)) return 0;
        std::uint32_t buckets{},offset{},bloom{};
        if(!read32(gnu,buckets)||!read32(gnu+4,offset)||!read32(gnu+8,bloom)||!buckets||!bloom) return 0;
        const auto table=indexed(gnu+16,bloom,sizeof(ElfW(Addr)));
        const auto chains=indexed(table,buckets,4);
        std::uint32_t hash=5381;
        for(const auto* p=reinterpret_cast<const unsigned char*>(requested);*p;++p) hash=hash*33+*p;
        std::uint32_t index{};
        if(!read32(indexed(table,hash%buckets,4),index)||index<offset) return 0;
        for(std::size_t steps=0;steps<1'000'000;++steps) {
            std::uint32_t chain{};
            if(!read32(indexed(chains,index-offset,4),chain)) return 0;
            if((chain|1)==(hash|1)) if(auto address=match(index)) return address;
            if((chain&1)||index==UINT32_MAX) return 0;
            ++index;
        }
    } else if(sysv) {
        if(!bounded(sysv,8)) return 0;
        std::uint32_t buckets{},count{};
        if(!read32(sysv,buckets)||!read32(sysv+4,count)||!buckets||!count) return 0;
        std::uint32_t hash=0;
        for(const auto* p=reinterpret_cast<const unsigned char*>(requested);*p;++p) {
            hash=(hash<<4)+*p; auto high=hash&0xf0000000U; if(high) hash^=high>>24; hash&=~high;
        }
        const auto table=sysv+8,chains=indexed(table,buckets,4);
        std::uint32_t index{};
        if(!read32(indexed(table,hash%buckets,4),index)) return 0;
        for(std::size_t steps=0;index && index<count && steps<count;++steps) {
            if(auto address=match(index)) return address;
            if(!read32(indexed(chains,index,4),index)) return 0;
        }
    }
    return 0;
}
inline std::uintptr_t resolve_image_export(std::uintptr_t base,const char* name) {
    struct Query { std::uintptr_t base; const char* name; std::uintptr_t result{}; } query{base,name};
    dl_iterate_phdr([](dl_phdr_info* image,std::size_t,void* context) {
        auto& q=*static_cast<Query*>(context);
        if(image->dlpi_addr!=q.base) return 0;
        q.result=image_export(*image,q.name); return 1;
    },&query);
    return query.result;
}
} // namespace guest
