#include "module_features.h"
#include "guest_hook.h"
#include "guest_imports.h"
#include "guest_identity.h"
#include "guest_library_watch.h"
#include "profile.h"
#include <android/log.h>
#include <atomic>
#include <cmath>
#include <memory>
#include <mutex>
#include <sstream>
#include <thread>
#include <cerrno>
#include <time.h>

namespace module_features {
namespace {
guest::LibraryWatch watch;
guest::PointerHook clock_slot;
std::uintptr_t tick_begin{},tick_end{},owner_tid_address{},gc_flag_address{};
std::atomic<bool> image_ready{},requested{};
std::atomic<std::uint64_t> request_generation{1},completed_generation{};
std::mutex details_mutex;
std::string details;
native_utils::ModuleInfo image;
std::unique_ptr<unreal::Runtime> engine;
unreal::Exports engine_api;
float(*native_get)(const void*){};
void set_detail(std::string text) { std::lock_guard lock(details_mutex); details=std::move(text); }
std::string detail() { std::lock_guard lock(details_mutex); return details; }
std::uintptr_t symbol(const char* name) {
    auto address=native_utils::resolve_export(image.base,name);
    if(!address) throw std::runtime_error(std::string("Missing engine export: ")+name);
    return address;
}
void require(bool value,const std::string& error) { if(!value) throw std::runtime_error(error); }
std::string ascii(const std::u16string& text) {
    std::string out; for(char16_t c:text) out+=c<128?static_cast<char>(c):'?'; return out;
}
std::string proof(unreal::Runtime& vm) {
    auto world=vm.world(); require(world.address!=0,"Waiting for a world");
    auto receiver=vm.find(u"Default__GameplayStatics",u"GameplayStatics");
    auto get=vm.find(u"GetGlobalTimeDilation",u"Function",u"GameplayStatics");
    auto set=vm.find(u"SetGlobalTimeDilation",u"Function",u"GameplayStatics");
    const unreal::Contract getter{{
        {u"WorldContextObject",u"ObjectProperty",0,8,false},{u"ReturnValue",u"FloatProperty",8,4,true}}};
    const unreal::Contract setter{{
        {u"WorldContextObject",u"ObjectProperty",0,8,false},{u"TimeDilation",u"FloatProperty",8,4,false}}};
    auto frame=[&](float value) {
        std::array<std::byte,16> bytes{};
        std::memcpy(bytes.data(),&world.address,8); std::memcpy(bytes.data()+8,&value,4); return bytes;
    };
    auto read=[&] {
        auto bytes=frame(0); auto result=vm.invoke(receiver,get,bytes,getter); require(bool(result),result.detail);
        float value; std::memcpy(&value,bytes.data()+8,4); return value;
    };
    auto write=[&](float value) {
        auto bytes=frame(value); auto result=vm.invoke(receiver,set,bytes,setter); require(bool(result),result.detail);
    };
    const float before=read(); require(std::isfinite(before)&&before>0,"Unexpected initial world time dilation");
    auto bad=getter; bad.parameters[1].offset=12;
    auto invalid_frame=frame(0);
    require(!vm.invoke(receiver,get,invalid_frame,bad),"Incorrect parameter contract was accepted");
    auto actor=vm.find(u"Default__Actor",u"Actor");
    auto distance=vm.find(u"GetDistanceTo",u"Function",u"Actor");
    const unreal::Contract actor_argument{{
        {u"OtherActor",u"ObjectProperty",0,8,false},{u"ReturnValue",u"FloatProperty",8,4,true}}};
    const auto wrong_object=vm.invoke(actor,distance,invalid_frame,actor_argument);
    require(!wrong_object&&wrong_object.detail=="UObject argument does not inherit its reflected property class",
            "Wrong UObject parameter class was not rejected before dispatch");
    std::atomic<bool> wrong_thread{};
    std::thread other([&] { try { vm.count(); } catch(...) { wrong_thread.store(true); } }); other.join();
    require(wrong_thread.load(),"Non-game-thread reflection was accepted");
    float half{},twice{},direct_half{},direct_twice{},restored{};
    try {
        write(0.5f); half=read(); direct_half=native_get(reinterpret_cast<void*>(world.address));
        write(2.0f); twice=read(); direct_twice=native_get(reinterpret_cast<void*>(world.address));
        write(before); restored=read();
    } catch(...) { write(before); throw; }
    require(half==0.5f&&twice==2.0f&&direct_half==half&&direct_twice==twice&&restored==before,
            "Real engine time-dilation roundtrip failed");
    auto wrong_serial=world; ++wrong_serial.serial;
    require(!vm.valid(wrong_serial),"Invalid weak-object serial was accepted");
    const auto old_epoch=vm.epoch();
    vm.reset();
    require(!vm.valid(world)&&!vm.invoke(receiver,get,invalid_frame,getter),"Stale epoch was accepted");
    auto current=vm.world(); require(vm.valid(current),"Fresh world handle unavailable after rebind");
    std::ostringstream report;
    report<<"{\"passed\":true,\"ownerTid\":"<<gettid()<<",\"objects\":"<<vm.count()
          <<",\"world\":\""<<ascii(vm.name(current))<<"\",\"processEventSlot\":69"
          <<",\"before\":"<<before<<",\"half\":"<<half<<",\"double\":"<<twice
          <<",\"directHalf\":"<<direct_half<<",\"directDouble\":"<<direct_twice<<",\"restored\":"<<restored
          <<",\"wrongThreadRejected\":true,\"wrongContractRejected\":true,\"wrongSerialRejected\":true"
          <<",\"wrongObjectClassRejected\":true"
          <<",\"oldEpoch\":"<<old_epoch<<",\"newEpoch\":"<<vm.epoch()<<",\"staleHandleRejected\":true}";
    return report.str();
}
void run_pending() {
    const auto generation=request_generation.load();
    if(!requested.load()||completed_generation.load()==generation) return;
    try {
        static bool observed=false;
        if(!observed) {
            observed=true;
            __android_log_print(ANDROID_LOG_INFO,"GuestUnreal","tick tid=%d owner=%u gc=%u",gettid(),
                *reinterpret_cast<const std::uint32_t*>(symbol("GGameThreadId")),
                *reinterpret_cast<const std::uint8_t*>(symbol("GIsGarbageCollecting")));
        }
        if(!engine) {
            auto& api=engine_api;
            api.objects=symbol("GUObjectArray"); api.name_blocks_debug=symbol("GNameBlocksDebug"); api.world=symbol("GWorld");
            api.game_thread_id=symbol("GGameThreadId"); api.garbage_collecting=symbol("GIsGarbageCollecting");
            api.allocate_serial=symbol("_ZN13FUObjectArray20AllocateSerialNumberEi");
            api.process_event=symbol("_ZN7UObject12ProcessEventEP9UFunctionPv");
            native_get=reinterpret_cast<float(*)(const void*)>(symbol("_ZN16UGameplayStatics21GetGlobalTimeDilationEPK7UObject"));
            engine=std::make_unique<unreal::Runtime>(hello_neighbor::layout(),api,image);
        }
        if(!engine->begin_frame()) return;
        const auto earlier_world=engine->world();
        if(!earlier_world.address) return;
        const auto earlier_owner=engine->identity();
        auto result=proof(*engine);
        engine->retire();
        require(!engine->begin_frame()&&!engine->valid(earlier_world),"Retired Unreal adapter still accesses its image");
        auto replacement=std::make_unique<unreal::Runtime>(hello_neighbor::layout(),engine_api,image);
        require(replacement->begin_frame(),"Fresh Unreal adapter failed owner-thread binding");
        require(!replacement->valid(earlier_world),"Object handle crossed Unreal adapter identities");
        const bool collision=earlier_world.epoch==replacement->epoch();
        const auto newer_owner=replacement->identity();
        require(replacement->valid(replacement->world()),"Fresh Unreal world binding failed");
        engine=std::move(replacement);
        result.pop_back();
        result+=",\"retiredAdapterRejected\":true,\"crossAdapterHandleRejected\":true,\"epochCollisionTested\":";
        result+=collision?"true":"false";
        result+=",\"oldOwner\":"+std::to_string(earlier_owner)+",\"newOwner\":"+std::to_string(newer_owner)+"}";
        set_detail(result); __android_log_print(ANDROID_LOG_INFO,"GuestUnreal","%s",result.c_str());
    } catch(const std::exception& error) {
        set_detail(std::string("Unreal validation failed: ")+error.what());
        __android_log_print(ANDROID_LOG_ERROR,"GuestUnreal","%s",error.what());
    }
    completed_generation.store(generation); runtime().refresh();
}
int clock_proxy(clockid_t which,timespec* output) {
    const auto caller=reinterpret_cast<std::uintptr_t>(__builtin_return_address(0));
    const auto original=reinterpret_cast<int(*)(clockid_t,timespec*)>(clock_slot.original.load(std::memory_order_acquire));
    const int result=original(which,output);
    const int saved_errno=errno;
    static thread_local bool dispatching{};
    if(!dispatching&&result==0&&caller>=tick_begin&&caller<tick_end&&requested.load()&&
       __atomic_load_n(reinterpret_cast<const std::uint32_t*>(owner_tid_address),__ATOMIC_ACQUIRE)==static_cast<std::uint32_t>(gettid())&&
       !__atomic_load_n(reinterpret_cast<const std::uint8_t*>(gc_flag_address),__ATOMIC_ACQUIRE)) {
        dispatching=true;
        try { run_pending(); } catch(...) {}
        dispatching=false;
    }
    errno=saved_errno;
    return result;
}
features::Result apply(const features::Settings&) {
    if(!image_ready.load(std::memory_order_acquire)) return features::Result::wait("Waiting for the reviewed Unreal image");
    if(!clock_slot.active.load()) {
        tick_begin=symbol("_ZN11FEngineLoop4TickEv"); tick_end=tick_begin+hello_neighbor::tick_extent;
        owner_tid_address=symbol("GGameThreadId"); gc_flag_address=symbol("GIsGarbageCollecting");
        const auto slots=guest::import_slots(image.base,"clock_gettime");
        if(!slots.error.empty()) return features::Result::fail(slots.error);
        if(slots.slots.size()!=1) return features::Result::fail("Clock import identity is ambiguous");
        const auto slot=slots.slots.front();
        std::uintptr_t original{}; std::memcpy(&original,reinterpret_cast<void*>(slot),sizeof(original));
        const auto result=guest::install_pointer(clock_slot,image.base,slot,reinterpret_cast<std::uintptr_t>(clock_proxy),original);
        if(!result) return features::Result::fail(result.message);
    }
    if(!requested.exchange(true)) request_generation.fetch_add(1);
    // A waiting result rolls back an engaged feature in the shared runtime.
    // The queued owner-thread job is an active resource until completed/cancelled.
    if(completed_generation.load()!=request_generation.load()) return {features::Phase::active,"Queued for game-thread validation"};
    const auto text=detail();
    return text.starts_with("{")?features::Result{features::Phase::active,text}:features::Result::fail(text);
}
features::Result remove() {
    requested.store(false); request_generation.fetch_add(1);
    const auto removed=guest::remove_pointer(clock_slot);
    return removed?features::Result::ready():features::Result::fail(removed.message);
}
}
features::Runtime& runtime() {
    static features::Runtime instance({{"unreal_validation","unreal_validate",{},true,apply,remove}}); return instance;
}
void start(const std::string&,const std::string&) {
    std::string error;
    if(!watch.start("libUE4.so",[](const auto& found) {
        if(!found.valid||guest::image_build_id(found.base)!=hello_neighbor::build_id) {
            set_detail("Unvalidated Unreal build identity"); return;
        }
        image=found; image_ready.store(true,std::memory_order_release); runtime().refresh();
    },error)) throw std::runtime_error(error);
}
}
