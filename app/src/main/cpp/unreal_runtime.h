#pragma once
#include "native_utils.h"
#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <memory>
#include <span>
#include <stdexcept>
#include <string_view>
#include <unistd.h>

namespace unreal {
// Layouts are supplied by a reviewed, build-identified consumer profile. There
// are deliberately no application offsets or guessed SDK defaults in this file.
struct Layout {
    std::uint32_t object_index{},object_flags{},object_class{},object_name{},object_outer{};
    std::uint32_t array_chunks{},array_count{},item_size{},item_serial{},item_flags{},items_per_chunk{};
    std::uint32_t dead_object_flags{},dead_item_flags{};
    std::uint32_t name_bits{},name_stride{},name_string{},name_length_shift{},name_wide_mask{};
    std::uint32_t super_struct{},child_properties{},field_next{},field_name{},field_class{};
    std::uint32_t property_array_dim{},property_size{},property_offset{},property_flags{},function_size{},function_count{},function_flags{};
    std::uint32_t property_object_class{};
    std::uint32_t process_event_slot{};
};
struct Exports {
    std::uintptr_t objects{},name_blocks_debug{},world{},game_thread_id{},garbage_collecting{};
    std::uintptr_t allocate_serial{},process_event{};
};
struct Object {
    std::uintptr_t address{};
    std::int32_t index{-1},serial{};
    std::uint64_t epoch{};
    std::shared_ptr<const std::byte> owner;
};
struct Parameter {
    std::u16string name,type;
    std::uint32_t offset{},size{};
    bool returned{};
};
struct Contract { std::vector<Parameter> parameters; };
struct Result {
    bool ok{};
    std::string detail;
    explicit operator bool() const { return ok; }
};

class Runtime {
public:
    Runtime(Layout layout,Exports exports,native_utils::ModuleInfo image):layout_(layout),exports_(exports),image_(std::move(image)) {
        if(!image_.valid||layout_.item_size<16||layout_.item_size>128||!layout_.items_per_chunk||
           layout_.name_bits<12||layout_.name_bits>20||layout_.name_stride<1||layout_.name_stride>8||
           layout_.name_length_shift>15||layout_.name_string>32||layout_.name_wide_mask>0x8000||
           layout_.items_per_chunk>1'048'576||layout_.item_serial>layout_.item_size-4||
           layout_.item_flags>layout_.item_size-4||layout_.process_event_slot>512)
            throw std::invalid_argument("Unvalidated Unreal layout");
        for(auto offset:{layout_.object_index,layout_.object_flags,layout_.object_class,layout_.object_name,
            layout_.object_outer,layout_.array_chunks,layout_.array_count,layout_.super_struct,layout_.child_properties,
            layout_.field_next,layout_.field_name,layout_.field_class,layout_.property_array_dim,layout_.property_size,
            layout_.property_offset,layout_.property_flags,layout_.property_object_class,
            layout_.function_size,layout_.function_count,layout_.function_flags})
            if(offset>4096) throw std::invalid_argument("Unreal profile field offset exceeds the supported bound");
        maps_=native_utils::process_ranges();
        if((exports_.game_thread_id&3)||!readable(exports_.game_thread_id,4)||!readable(exports_.garbage_collecting,1))
            throw std::invalid_argument("Unreal owner-thread/GC indicators are unreadable");
        owner_tid_=__atomic_load_n(reinterpret_cast<const std::uint32_t*>(exports_.game_thread_id),__ATOMIC_ACQUIRE);
        if(!owner_tid_) throw std::invalid_argument("Unreal game thread has not been established");
        for(auto fn:{exports_.allocate_serial,exports_.process_event}) if(!code(fn))
            throw std::invalid_argument("Unreal function export is outside guest executable segments");
    }
    // Called by an independently verified engine owner-thread callback. Reflection
    // and dispatch reject all other threads and periods of active garbage collection.
    bool begin_frame() {
        if(!owner()) return false;
        maps_=native_utils::process_ranges();
        if(!owner()) return false;
        auto next=read<std::uintptr_t>(exports_.world);
        if(next!=world_) { world_=next; ++epoch_; }
        return true;
    }
    std::uint64_t epoch() const { return epoch_.load(std::memory_order_acquire); }
    std::uint64_t identity() const { return reinterpret_cast<std::uintptr_t>(owner_.get()); }
    // Invoke before engine teardown on its owner thread, after current dispatch
    // returns. Retirement never dereferences the image, and cannot be reset.
    void retire() noexcept { retired_.store(true,std::memory_order_release); ++epoch_; }
    void reset() { ensure_owner(); ++epoch_; }
    Object world() { ensure_owner(); return reference(world_); }
    Object object(std::uintptr_t address) { ensure_owner(); return reference(address); }
    std::int32_t count() const {
        ensure_owner();
        const auto n=read<std::int32_t>(exports_.objects+layout_.array_count);
        if(n<1||n>4'000'000) throw std::runtime_error("Unreal object count is not plausible");
        return n;
    }
    Object at(std::int32_t index) {
        ensure_owner();
        const auto item=item_at(index);
        return reference(read<std::uintptr_t>(item));
    }
    bool valid(const Object& object) const {
        if(object.owner!=owner_||!owner()||object.epoch!=epoch()||!object.address||object.index<0||object.serial<=0) return false;
        try {
            const auto item=item_at(object.index);
            return read<std::uintptr_t>(item)==object.address &&
                read<std::int32_t>(item+layout_.item_serial)==object.serial &&
                !(read<std::uint32_t>(item+layout_.item_flags)&layout_.dead_item_flags) &&
                !(read<std::uint32_t>(object.address+layout_.object_flags)&layout_.dead_object_flags);
        } catch(...) { return false; }
    }
    std::u16string name(const Object& object) const {
        ensure(object); return name_at(object.address+layout_.object_name);
    }
    Object class_of(const Object& object) { ensure(object); return reference(read<std::uintptr_t>(object.address+layout_.object_class)); }
    Object outer(const Object& object) { ensure(object); return reference(read<std::uintptr_t>(object.address+layout_.object_outer)); }
    bool is_a(const Object& object,const Object& required_class) {
        ensure(object); ensure(required_class);
        auto actual=class_of(object);
        for(unsigned depth=0;actual.address&&depth<64;++depth) {
            if(actual.address==required_class.address) return true;
            actual=reference(read<std::uintptr_t>(actual.address+layout_.super_struct));
        }
        return false;
    }
    Object find(std::u16string_view wanted,std::u16string_view class_name={},std::u16string_view outer_name={}) {
        ensure_owner(); Object found;
        for(std::int32_t i=0,n=count();i<n;++i) {
            const auto item=item_at(i),address=read<std::uintptr_t>(item);
            if(!address || read<std::int32_t>(address+layout_.object_index)!=i) continue;
            if(name_at(address+layout_.object_name)!=wanted) continue;
            auto cls=read<std::uintptr_t>(address+layout_.object_class);
            if(!class_name.empty()&&(!cls||name_at(cls+layout_.object_name)!=class_name)) continue;
            auto parent=read<std::uintptr_t>(address+layout_.object_outer);
            if(!outer_name.empty()&&(!parent||name_at(parent+layout_.object_name)!=outer_name)) continue;
            if(found.address) throw std::runtime_error("Ambiguous Unreal object identity");
            found=reference(address);
        }
        if(!found.address) throw std::runtime_error("Unreal object identity not found");
        return found;
    }
    Result invoke(const Object& receiver,const Object& function,std::span<std::byte> parameters,const Contract& expected) {
        try {
            ensure(receiver); ensure(function);
            if(name(class_of(function))!=u"Function") return {false,"Expected a UFunction"};
            const auto flags=read<std::uint32_t>(function.address+layout_.function_flags);
            if(flags&0x40U) return {false,"Network/RPC dispatch is outside this local invocation interface"};
            const auto size=read<std::uint16_t>(function.address+layout_.function_size);
            const auto number=read<std::uint8_t>(function.address+layout_.function_count);
            if(size>parameters.size()||size>4096||number!=expected.parameters.size())
                return {false,"Unreal parameter frame size/count mismatch"};
            auto owner_class=outer(function);
            auto actual=class_of(receiver);
            bool compatible=false;
            for(unsigned depth=0;actual.address&&depth<64;++depth) {
                if(actual.address==owner_class.address) { compatible=true; break; }
                actual=reference(read<std::uintptr_t>(actual.address+layout_.super_struct));
            }
            if(!compatible) return {false,"Receiver does not inherit the function owner"};
            std::vector<bool> matched(expected.parameters.size());
            auto property=read<std::uintptr_t>(function.address+layout_.child_properties);
            unsigned visited=0;
            for(;property && visited++<256;property=read<std::uintptr_t>(property+layout_.field_next)) {
                const auto property_flags=read<std::uint64_t>(property+layout_.property_flags);
                if(!(property_flags&0x80U)) continue;
                const auto property_name=name_at(property+layout_.field_name);
                const auto field_class=read<std::uintptr_t>(property+layout_.field_class);
                const auto field_type=name_at(field_class);
                auto match=std::find_if(expected.parameters.begin(),expected.parameters.end(),[&](const auto& p){return p.name==property_name;});
                if(match==expected.parameters.end()) return {false,"Unexpected parameter property"};
                const auto index=static_cast<std::size_t>(match-expected.parameters.begin());
                const auto offset=read<std::int32_t>(property+layout_.property_offset);
                const auto width=read<std::int32_t>(property+layout_.property_size);
                if(read<std::int32_t>(property+layout_.property_array_dim)!=1)
                    return {false,"Fixed-array parameter needs a separate ABI adapter"};
                if(matched[index]||field_type!=match->type||offset<0||width<1||
                   static_cast<std::uint32_t>(offset)!=match->offset||static_cast<std::uint32_t>(width)!=match->size||
                   std::uint64_t(offset)+width>size||bool(property_flags&0x400U)!=match->returned)
                    return {false,"Unreal reflected parameter contract mismatch"};
                // Nontrivial strings/arrays/delegates require a separate owning ABI adapter.
                const bool supported=field_type==u"FloatProperty"||field_type==u"DoubleProperty"||
                    field_type==u"IntProperty"||field_type==u"Int64Property"||field_type==u"ObjectProperty";
                if(!supported) return {false,"Nontrivial parameter type is not supported by this frame adapter"};
                const auto natural_size=(field_type==u"FloatProperty"||field_type==u"IntProperty")?4:8;
                if(width!=natural_size) return {false,"Reflected scalar width does not match its ABI"};
                if(field_type==u"ObjectProperty"&&!match->returned) {
                    std::uintptr_t value{}; std::memcpy(&value,parameters.data()+offset,sizeof(value));
                    if(!layout_.property_object_class) return {false,"Object-property class layout is unavailable"};
                    auto required=reference(read<std::uintptr_t>(property+layout_.property_object_class));
                    if(!required.address || (value&&!is_a(reference(value),required)))
                        return {false,"UObject argument does not inherit its reflected property class"};
                }
                matched[index]=true;
            }
            if(property||std::find(matched.begin(),matched.end(),false)!=matched.end()) return {false,"Incomplete parameter metadata"};
            const auto table=read<std::uintptr_t>(receiver.address);
            const auto dispatch=read<std::uintptr_t>(table+layout_.process_event_slot*sizeof(void*));
            if(!code(dispatch)) return {false,"ProcessEvent virtual entry is not guest code"};
            reinterpret_cast<void(*)(void*,void*,void*)>(dispatch)(reinterpret_cast<void*>(receiver.address),
                reinterpret_cast<void*>(function.address),parameters.data());
            return {true,{}};
        } catch(const std::exception& error) { return {false,error.what()}; }
    }
private:
    Layout layout_;
    Exports exports_;
    native_utils::ModuleInfo image_;
    std::vector<native_utils::MemoryRange> maps_;
    std::atomic<std::uint64_t> epoch_{1};
    // Handles retain this identity token, preventing address-reuse collisions
    // even when an old Runtime or a different consumer module is destroyed.
    const std::shared_ptr<const std::byte> owner_{std::make_shared<const std::byte>(std::byte{})};
    std::atomic<bool> retired_{};
    std::uint32_t owner_tid_{};
    std::uintptr_t world_{};
    bool owner() const {
        // Reject foreign threads before touching engine memory. A controlled
        // owner-thread teardown can then retire the old adapter without racing
        // an off-thread validity check against an unmapped engine image.
        if(retired_.load(std::memory_order_acquire)||static_cast<std::uint32_t>(gettid())!=owner_tid_) return false;
        return __atomic_load_n(reinterpret_cast<const std::uint32_t*>(exports_.game_thread_id),__ATOMIC_ACQUIRE)==owner_tid_ &&
               !__atomic_load_n(reinterpret_cast<const std::uint8_t*>(exports_.garbage_collecting),__ATOMIC_ACQUIRE);
    }
    void ensure_owner() const { if(!owner()) throw std::runtime_error("Unreal access requires the live game thread outside GC"); }
    void ensure(const Object& object) const { if(!valid(object)) throw std::runtime_error("Stale or invalid Unreal object handle"); }
    bool code(std::uintptr_t address) const {
        return !(address&3)&&std::any_of(image_.ranges.begin(),image_.ranges.end(),[&](const auto& r){return r.executable&&r.contains(address,4);});
    }
    bool readable(std::uintptr_t address,std::size_t size) const {
        auto it=std::upper_bound(maps_.begin(),maps_.end(),address,[](auto value,const auto& r){return value<r.begin;});
        if(it==maps_.begin()) return false;
        --it; return it->readable&&it->contains(address,size);
    }
    template<class T> T read(std::uintptr_t address) const {
        if(!readable(address,sizeof(T))) throw std::runtime_error("Unreal field is outside readable memory");
        T value{}; std::memcpy(&value,reinterpret_cast<void*>(address),sizeof(value)); return value;
    }
    std::uintptr_t item_at(std::int32_t index) const {
        if(index<0||index>=count()) throw std::runtime_error("Unreal object index out of range");
        auto chunks=read<std::uintptr_t>(exports_.objects+layout_.array_chunks);
        auto chunk=read<std::uintptr_t>(chunks+(index/layout_.items_per_chunk)*sizeof(void*));
        return chunk+(index%layout_.items_per_chunk)*layout_.item_size;
    }
    Object reference(std::uintptr_t address) {
        if(!address) return {};
        const auto index=read<std::int32_t>(address+layout_.object_index);
        const auto item=item_at(index);
        if(read<std::uintptr_t>(item)!=address) throw std::runtime_error("Unreal object slot identity mismatch");
        auto serial=read<std::int32_t>(item+layout_.item_serial);
        if(serial<=0) serial=reinterpret_cast<std::int32_t(*)(void*,std::int32_t)>(exports_.allocate_serial)(reinterpret_cast<void*>(exports_.objects),index);
        Object object{address,index,serial,epoch(),owner_};
        if(!valid(object)) throw std::runtime_error("Unreal weak object identity failed validation");
        return object;
    }
    std::u16string name_at(std::uintptr_t address) const {
        const auto index=read<std::uint32_t>(address),number=read<std::uint32_t>(address+4);
        const auto block_index=index>>layout_.name_bits;
        if(block_index>=8192) throw std::runtime_error("Unreal name block index out of range");
        const auto blocks=read<std::uintptr_t>(exports_.name_blocks_debug);
        const auto block=read<std::uintptr_t>(blocks+block_index*sizeof(void*));
        const auto entry=block+(index&((1U<<layout_.name_bits)-1))*layout_.name_stride;
        const auto header=read<std::uint16_t>(entry);
        const auto length=static_cast<unsigned>(header>>layout_.name_length_shift);
        if(!length||length>1024) throw std::runtime_error("Invalid Unreal name entry length");
        const bool wide=(header&layout_.name_wide_mask)!=0;
        const auto data=entry+layout_.name_string;
        if(!readable(data,length*(wide?2:1))) throw std::runtime_error("Unreadable Unreal name string");
        std::u16string result;
        for(unsigned i=0;i<length;++i) result+=wide?read<char16_t>(data+i*2):read<unsigned char>(data+i);
        if(number) { result+=u'_'; const auto suffix=std::to_string(number-1); for(char c:suffix) result+=c; }
        return result;
    }
};
} // namespace unreal
