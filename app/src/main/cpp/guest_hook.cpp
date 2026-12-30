#include "guest_hook.h"
#include "arm64_relocator.h"
#include "native_utils.h"
#include <algorithm>
#include <cstring>
#include <cerrno>
#include <sstream>
#include <dlfcn.h>
#include <mutex>
#include <unordered_map>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

#ifndef MAP_FIXED_NOREPLACE
#define MAP_FIXED_NOREPLACE 0x100000
#endif
// Owned file-backed islands survive environments whose guest address space is
// fully reserved in host maps. Nothing outside this module's ELF is repurposed.
extern "C" unsigned char guest_hook_islands[];
asm(".pushsection .text.guest_hook_islands,\"ax\",%progbits\n"
    ".p2align 12\n.hidden guest_hook_islands\n.global guest_hook_islands\n"
    ".type guest_hook_islands,%object\nguest_hook_islands:\n"
    ".rept 16384\n.inst 0xd4200000\n.endr\n.size guest_hook_islands,.-guest_hook_islands\n.popsection\n");
namespace guest {
namespace {
std::mutex control;
std::unordered_map<std::uintptr_t, Hook*> owners;
std::unordered_map<std::uintptr_t, PointerHook*> pointer_owners;
constexpr std::size_t island_size=128,island_count=512;
bool island_used[island_count]{};
bool is_island(void* address) {
    auto p=reinterpret_cast<std::uintptr_t>(address), base=reinterpret_cast<std::uintptr_t>(guest_hook_islands);
    return p>=base && p<base+island_size*island_count && (p-base)%island_size==0;
}
bool free_allocation(void* address,std::size_t size) {
    if(is_island(address)) {
        island_used[(static_cast<unsigned char*>(address)-guest_hook_islands)/island_size]=false;
        return true;
    }
    return munmap(address,size)==0;
}
bool code_address(std::uintptr_t address) {
    if (!address || (address & 3)) return false;
    Dl_info identity{};
    if (!dladdr(reinterpret_cast<void*>(address), &identity) || !identity.dli_fname) return false;
    auto image = native_utils::find_module_info(identity.dli_fname);
    return image.valid && std::any_of(image.ranges.begin(), image.ranges.end(), [&](const auto& r) {
        return r.executable && r.contains(address, 4);
    });
}
int protection(const native_utils::MemoryRange& r) {
    return (r.readable ? PROT_READ : 0) | (r.writable ? PROT_WRITE : 0) | (r.executable ? PROT_EXEC : 0);
}
void* near_page(std::uintptr_t target, std::size_t page, std::string& error) {
    for(std::size_t i=0;i<island_count;++i) {
        auto* slot=guest_hook_islands+i*island_size;
        std::uint32_t branch;
        if(!island_used[i] && arm64::branch(target,reinterpret_cast<std::uintptr_t>(slot),branch)) {
            island_used[i]=true; return slot;
        }
    }
    const int fd = static_cast<int>(syscall(__NR_memfd_create, "guest_hook", 1U));
    if (fd < 0) { error="memfd_create errno="+std::to_string(errno); return nullptr; }
    if (ftruncate(fd, page) != 0) { error="ftruncate errno="+std::to_string(errno); close(fd); return nullptr; }
    auto maps = native_utils::process_ranges();
    const auto low = target > 0x07f00000 ? target - 0x07f00000 : page;
    const auto high = target + 0x07f00000;
    auto cursor = (low + page - 1) & ~(page - 1);
    void* result = nullptr;
    std::vector<std::uintptr_t> candidates;
    auto gap = [&](std::uintptr_t end) {
        if (cursor > end || page > end - cursor) return false;
        // Prefer the closest edge of each free gap. The lowest address in the
        // whole window can put a relocated forward branch outside its own range.
        auto candidate = end <= target ? ((end - page) & ~(page - 1)) : cursor;
        if(candidate >= cursor) candidates.push_back(candidate);
        return false;
    };
    for (const auto& map : maps) {
        if (map.end <= cursor) continue;
        if (map.begin >= high) break;
        gap(std::min(map.begin, high));
        // A translator can reserve the entire guest arena as host PROT_NONE.
        // Such a range is NOT ours to replace. Offer it only as an ordinary
        // non-fixed hint below, letting the guest mmap allocator choose safely.
        if (!map.readable && !map.writable && !map.executable) {
            auto hint = (std::max(low,map.begin) + page - 1) & ~(page - 1);
            if (hint < high && page <= map.end-hint) candidates.push_back(hint);
        }
        cursor = (map.end + page - 1) & ~(page - 1);
    }
    if (cursor < high) gap(high);
    auto distance=[&](std::uintptr_t p) { return p>target?p-target:target-p; };
    std::sort(candidates.begin(),candidates.end(),[&](auto a,auto b) { return distance(a)<distance(b); });
    for(auto candidate:candidates) {
        void* found=mmap(reinterpret_cast<void*>(candidate),page,PROT_READ|PROT_WRITE,
                         MAP_PRIVATE|MAP_FIXED_NOREPLACE,fd,0);
        if(found==MAP_FAILED) found=mmap(reinterpret_cast<void*>(candidate),page,PROT_READ|PROT_WRITE,MAP_PRIVATE,fd,0);
        if(found==MAP_FAILED) continue;
        std::uint32_t test;
        if(!arm64::branch(target,reinterpret_cast<std::uintptr_t>(found),test)) { munmap(found,page); continue; }
        result=found; break;
    }
    close(fd);
    if(!result) {
        std::ostringstream detail;
        detail<<"No nearby trampoline: gaps="<<candidates.size()<<" errno="<<errno<<" target=0x"<<std::hex<<target;
        error=detail.str();
    }
    return result;
}
HookResult replace(Hook& hook, std::uint32_t expected, std::uint32_t word, bool active) {
    auto maps = native_utils::process_ranges();
    auto found = std::find_if(maps.begin(), maps.end(), [&](const auto& r) {
        return r.readable && r.contains(hook.target, 4);
    });
    if (found == maps.end()) return {false, hook.active.load(), "Target is not a readable live mapping"};
    const auto size = static_cast<std::size_t>(sysconf(_SC_PAGESIZE));
    const auto page = hook.target & ~(size - 1);
    const int old = protection(*found);
    if (mprotect(reinterpret_cast<void*>(page), size, old | PROT_READ | PROT_WRITE) != 0)
        return {false, hook.active.load(), "Could not make target writable"};
    bool changed = __atomic_compare_exchange_n(reinterpret_cast<std::uint32_t*>(hook.target),
                      &expected, word, false, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    if (changed) {
        __builtin___clear_cache(reinterpret_cast<char*>(hook.target), reinterpret_cast<char*>(hook.target + 4));
        hook.active.store(active, std::memory_order_release);
    }
    const bool restored = mprotect(reinterpret_cast<void*>(page), size, old) == 0;
    if (!restored) return {false, hook.active.load(), "Target permissions were not restored"};
    return {changed, hook.active.load(), changed ? "" : "Live instruction changed; refused to overwrite it"};
}
HookResult replace_pointer(PointerHook& hook,std::uintptr_t expected,std::uintptr_t value,bool active) {
    const auto maps=native_utils::process_ranges();
    const auto mapping=std::find_if(maps.begin(),maps.end(),[&](const auto& r){return r.readable&&!r.executable&&r.contains(hook.slot,sizeof(void*));});
    if(mapping==maps.end()) return {false,hook.active.load(),"Pointer slot is not readable non-executable data"};
    const long size=sysconf(_SC_PAGESIZE);
    if(size<=0||(size&(size-1))) return {false,hook.active.load(),"Invalid page size"};
    const auto page=hook.slot&~std::uintptr_t(size-1);
    const auto old=protection(*mapping);
    if(mprotect(reinterpret_cast<void*>(page),size,old|PROT_READ|PROT_WRITE))
        return {false,hook.active.load(),"Could not make pointer slot writable"};
    const bool changed=__atomic_compare_exchange_n(reinterpret_cast<std::uintptr_t*>(hook.slot),&expected,value,
        false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST);
    if(changed) {
        __builtin___clear_cache(reinterpret_cast<char*>(hook.slot),reinterpret_cast<char*>(hook.slot+sizeof(void*)));
        hook.active.store(active,std::memory_order_release);
    }
    if(mprotect(reinterpret_cast<void*>(page),size,old)) return {false,hook.active.load(),"Pointer-slot permissions were not restored"};
    return {changed,hook.active.load(),changed?"":"Pointer slot changed; refused to overwrite it"};
}
}
HookResult install_pointer(PointerHook& hook,std::uintptr_t image_base,std::uintptr_t slot,
                           std::uintptr_t replacement,std::uintptr_t expected) {
    std::lock_guard lock(control);
    if(hook.active.load()) return {false,true,"Pointer hook is already active"};
    if(slot%alignof(void*)||!expected||!code_address(replacement)||replacement==expected)
        return {false,false,"Expected an aligned data slot and a distinct guest replacement"};
    Dl_info information{};
    if(!dladdr(reinterpret_cast<void*>(slot),&information)||!information.dli_fname)
        return {false,false,"Pointer slot has no live image owner"};
    const auto image=native_utils::find_module_info(information.dli_fname);
    if(!image.valid||image.base!=image_base||std::none_of(image.ranges.begin(),image.ranges.end(),[&](const auto& r){
        return r.readable&&!r.executable&&r.contains(slot,sizeof(void*));}))
        return {false,false,"Pointer slot is outside its reviewed image's data segments"};
    const auto maps=native_utils::process_ranges();
    if(std::none_of(maps.begin(),maps.end(),[&](const auto& r){return r.readable&&r.contains(expected,4);}))
        return {false,false,"Original pointer is unreadable or uses an unsupported representation"};
    if(auto owner=pointer_owners.find(slot);owner!=pointer_owners.end()&&owner->second!=&hook)
        return {false,false,"Pointer slot already has an owner"};
    if(hook.slot&&(hook.slot!=slot||hook.before!=expected||hook.replacement!=replacement))
        return {false,false,"Retained pointer hook belongs to another binding"};
    pointer_owners.emplace(slot,&hook);
    hook.slot=slot; hook.before=expected; hook.replacement=replacement;
    hook.original.store(reinterpret_cast<void*>(expected),std::memory_order_release);
    return replace_pointer(hook,expected,replacement,true);
}
HookResult remove_pointer(PointerHook& hook) {
    std::lock_guard lock(control);
    return hook.active.load()?replace_pointer(hook,hook.replacement,hook.before,false):HookResult{true,false,{}};
}
bool release_pointer_quiescent(PointerHook& hook) {
    std::lock_guard lock(control);
    if(hook.active.load()) return false;
    pointer_owners.erase(hook.slot);
    hook.original.store(nullptr,std::memory_order_release);
    hook.slot=hook.before=hook.replacement=0;
    return true;
}
HookResult install(Hook& hook, std::uintptr_t target, std::uintptr_t replacement, std::uint32_t expected) {
    std::lock_guard lock(control);
    if (hook.active.load()) return {false, true, "Hook is already active"};
    if (auto owner = owners.find(target); owner != owners.end() && owner->second != &hook)
        return {false, false, "Target already belongs to another guest hook"};
    if (!code_address(target) || !code_address(replacement) || target == replacement)
        return {false, false, "Expected aligned guest ELF code addresses"};
    const auto maps = native_utils::process_ranges();
    if (std::none_of(maps.begin(), maps.end(), [&](const auto& r) { return r.readable && r.contains(target, 4); }))
        return {false, false, "Target is unreadable"};
    std::uint32_t actual;
    std::memcpy(&actual, reinterpret_cast<const void*>(target), 4);
    if (actual != expected) return {false, false, "Expected instruction does not match live code"};
    if (hook.allocation) {
        if (hook.target != target || hook.replacement != replacement || hook.before != expected)
            return {false, false, "Retained hook belongs to a different target or replacement"};
        return replace(hook, expected, hook.redirect, true);
    }
    const long raw_page = sysconf(_SC_PAGESIZE);
    if (raw_page <= 0 || (raw_page & (raw_page - 1))) return {false, false, "Invalid page size"};
    auto page = static_cast<std::size_t>(raw_page);
    std::string allocation_error;
    void* allocation = near_page(target, page, allocation_error);
    if (!allocation) return {false, false, allocation_error};
    const auto veneer = reinterpret_cast<std::uintptr_t>(allocation);
    const auto original = veneer + 64;
    auto relocated = arm64::relocate(expected, target, original);
    std::uint32_t redirect{};
    if (!relocated || !arm64::branch(target, veneer, redirect)) {
        free_allocation(allocation, page);
        return {false, false, relocated.error ? relocated.error : "Veneer out of branch range"};
    }
    int original_protection=PROT_READ|PROT_EXEC;
    auto writable_page=veneer&~(page-1);
    if(is_island(allocation)) {
        auto containing=std::find_if(maps.begin(),maps.end(),[&](const auto& r) { return r.contains(veneer,island_size); });
        if(containing==maps.end()) { free_allocation(allocation,page); return {false,false,"Owned island mapping unavailable"}; }
        original_protection=protection(*containing);
        if(mprotect(reinterpret_cast<void*>(writable_page),page,original_protection|PROT_READ|PROT_WRITE)!=0) {
            free_allocation(allocation,page); return {false,false,"Owned island is not writable"};
        }
    }
    const std::uint32_t jump[] = {0x58000051U, 0xd61f0220U}; // ldr x17,#8; br x17
    std::memcpy(allocation, jump, sizeof(jump));
    std::memcpy(reinterpret_cast<void*>(veneer + 8), &replacement, 8);
    std::memcpy(reinterpret_cast<void*>(original), relocated.words.data(), relocated.count * 4);
    __builtin___clear_cache(static_cast<char*>(allocation), static_cast<char*>(allocation) + island_size);
    if (mprotect(reinterpret_cast<void*>(writable_page), page, original_protection) != 0) {
        free_allocation(allocation, page); return {false, false, "Could not restore trampoline permissions"};
    }
    try { owners.emplace(target,&hook); }
    catch(...) { free_allocation(allocation,page); return {false,false,"Could not allocate hook ownership record"}; }
    hook.target = target; hook.replacement = replacement; hook.before = expected; hook.redirect = redirect;
    hook.allocation = allocation; hook.allocation_size = is_island(allocation)?island_size:page;
    hook.original.store(reinterpret_cast<void*>(original), std::memory_order_release);
    return replace(hook, expected, redirect, true);
}
HookResult remove(Hook& hook) {
    std::lock_guard lock(control);
    if (!hook.active.load()) return {true, false, ""};
    return replace(hook, hook.redirect, hook.before, false);
}
bool release_quiescent(Hook& hook) {
    std::lock_guard lock(control);
    if (hook.active.load()) return false;
    if (hook.allocation && !free_allocation(hook.allocation, hook.allocation_size)) return false;
    hook.original.store(nullptr, std::memory_order_release);
    owners.erase(hook.target);
    hook.allocation = nullptr; hook.allocation_size = 0;
    hook.target = hook.replacement = 0;
    hook.before = hook.redirect = 0;
    return true;
}
} // namespace guest
