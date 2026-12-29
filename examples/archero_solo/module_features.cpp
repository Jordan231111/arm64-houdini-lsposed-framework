// Optional scalar adapter, adapted from the user's Archero battle bindings.
// No offsets, instruction signatures, account operations or security suppression.
#include "module_features.h"
#include "il2cpp_observer.h"
#include "guest_hook.h"
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <android/log.h>

namespace module_features {
extern "C" const char* guest_acceptance_metrics();
namespace {
using Obj=void*;
using Meta=const void*;
template<class T> T require(il2cpp::Result<T> result) {
    if (!result) throw std::runtime_error(result.error);
    return std::move(result.value);
}
template<class R,class... A> struct Call {
    il2cpp::Code code;
    R operator()(A... args) const { return reinterpret_cast<R(*)(A...,Meta)>(code.address)(args...,code.method.handle); }
};
struct Bindings {
    il2cpp::Runtime* vm;
    il2cpp::Code hp, tick, scale;
    il2cpp::Field owner, heroData, bodyOwner;
    il2cpp::Class monster;
    il2cpp::Method updateScale;
    Call<Obj> self, hold;
    Call<Obj,Obj> battle;
    Call<bool,Obj> pvp, coop, coopPvp;
    Call<bool,Obj,Obj> sameTeam;
    explicit Bindings(il2cpp::Runtime& runtime):vm(&runtime) {
        auto thread=vm->attach();
        if(!thread) throw std::runtime_error("Cannot attach guest feature worker");
        auto layout=require(vm->calibrate_method_pointer());
        auto type=[&](const char* name) { return require(vm->find_class("Assembly-CSharp","",name)); };
        auto method=[&](il2cpp::Class cls,const char* name,const char* ret,
                        std::initializer_list<const char*> args,bool stat=false) {
            return require(vm->find_method(cls,name,ret,args,stat));
        };
        auto code=[&](il2cpp::Class cls,const char* name,const char* ret,
                      std::initializer_list<const char*> args,bool stat=false) {
            return require(vm->code_pointer(method(cls,name,ret,args,stat),layout));
        };
        auto data=type("EntityData"), entity=type("EntityBase"), hero=type("EntityHero");
        auto logic=type("GameLogic"), mode=type("BattleModuleData"), body=type("BodyMask");
        monster=type("EntityMonsterBase");
        hp=code(data,"ChangeHP","System.Int64",{"EntityBase","System.Int64","HitStruct"});
        tick=code(hero,"UpdateProcess","System.Void",{"System.Single"});
        scale=code(body,"SetBodyScale","System.Void",{"System.Single"});
        owner=require(vm->find_field(data,"m_Entity","EntityBase",false));
        heroData=require(vm->find_field(entity,"m_EntityData","EntityData",false));
        bodyOwner=require(vm->find_field(body,"m_Entity","EntityBase",false));
        updateScale=method(data,"UpdateBodyScale","System.Void",{});
        self.code=code(logic,"get_Self","EntityHero",{},true);
        hold.code=code(logic,"get_Hold","HoldManager",{},true);
        battle.code=code(type("HoldManager"),"get_BattleData","BattleModuleData",{});
        pvp.code=code(mode,"get_IsPvpMode","System.Boolean",{});
        coop.code=code(mode,"get_IsCooperationMode","System.Boolean",{});
        coopPvp.code=code(mode,"get_IsCooperationPVP","System.Boolean",{});
        sameTeam.code=code(logic,"IsSameTeam","System.Boolean",{"EntityBase","EntityBase"},true);
        require(il2cpp::Runtime::unique_hook_targets({hp,tick,scale}));
    }
    Obj read(const il2cpp::Field& field,Obj instance) const {
        Obj value{}; if(instance) vm->api().field_get_value(instance,field.handle,&value); return value;
    }
    bool solo(Obj hero) const {
        Obj manager=hold(); Obj mode=manager?battle(manager):nullptr;
        return hero && mode && self()==hero && !pvp(mode) && !coop(mode) && !coopPvp(mode);
    }
};
std::unique_ptr<Bindings> bindings;
std::atomic<Bindings*> live{};
guest::Hook hp_hook,tick_hook,scale_hook;
features::Gate gate;
std::atomic<bool> god{};
std::atomic<double> damage{1},defense{1},size{1};
std::atomic<std::uint64_t> hp_calls{},changes{},ticks{},scale_calls{},failures{};
std::atomic<std::int64_t> last_in{},last_out{},last_result{};
std::atomic<float> scale_in{1},scale_out{1};
std::atomic<bool> last_hero{};
thread_local Obj last_identity{};
thread_local float applied_size=1;
Bindings* current() {
    auto* b=live.load(std::memory_order_acquire);
    return b && b->vm->ready()?b:nullptr;
}
std::int64_t hp_proxy(Obj stats,Obj source,std::int64_t delta,Obj hit,Meta method) {
    auto original=reinterpret_cast<std::int64_t(*)(Obj,Obj,std::int64_t,Obj,Meta)>(hp_hook.original.load());
    const auto before=delta;
    bool is_hero=false;
    if(auto* b=current(); b && gate.active() && delta<0) {
        Obj hero=b->self(), entity=b->read(b->owner,stats);
        if(b->solo(hero)) {
            is_hero=entity==hero;
            if(is_hero) delta=god.load()?0:static_cast<std::int64_t>(std::ceil(static_cast<double>(delta)/defense.load()));
            else if(entity && source && b->vm->api().class_is_assignable_from(b->monster.handle,b->vm->api().object_get_class(entity)) &&
                    !b->sameTeam(hero,entity) && b->sameTeam(hero,source)) {
                const long double adjusted=static_cast<long double>(delta)*damage.load();
                delta=static_cast<std::int64_t>(std::max(adjusted,static_cast<long double>(INT64_MIN)));
            }
        }
    }
    auto result=original(stats,source,delta,hit,method);
    hp_calls.fetch_add(1); if(before!=delta) changes.fetch_add(1);
    last_in.store(before); last_out.store(delta); last_result.store(result); last_hero.store(is_hero);
    return result;
}
void scale_proxy(Obj body,float value,Meta method) {
    auto original=reinterpret_cast<void(*)(Obj,float,Meta)>(scale_hook.original.load());
    const float before=value;
    if(auto* b=current(); b && gate.active()) {
        Obj hero=b->self();
        if(b->solo(hero) && b->read(b->bodyOwner,body)==hero) value*=static_cast<float>(size.load());
    }
    original(body,value,method);
    scale_calls.fetch_add(1); scale_in.store(before); scale_out.store(value);
}
void tick_proxy(Obj hero,float delta,Meta method) {
    auto original=reinterpret_cast<void(*)(Obj,float,Meta)>(tick_hook.original.load());
    original(hero,delta,method);
    const auto count=ticks.fetch_add(1)+1;
    if(auto* b=current(); b && b->solo(hero)) {
        const float requested=gate.active()?static_cast<float>(size.load()):1;
        if(last_identity!=hero || requested!=applied_size) {
            Obj stats=b->read(b->heroData,hero);
            if(stats) {
                auto result=b->vm->invoke(b->updateScale,stats);
                if(result) { last_identity=hero; applied_size=requested; }
                else failures.fetch_add(1);
            }
        }
    }
#if TEMPLATE_VERBOSE_LOGS
    if(count%120==0) __android_log_print(ANDROID_LOG_INFO,"GuestAcceptance","%s",guest_acceptance_metrics());
#else
    (void)count;
#endif
}
features::Result apply(const features::Settings& settings) {
    auto* vm=il2cpp::observed_runtime();
    if(!vm) return features::Result::wait("Waiting for initialized ARM64 IL2CPP");
    if(!bindings) {
        bindings=std::make_unique<Bindings>(*vm);
        live.store(bindings.get(),std::memory_order_release);
        auto install=[&](guest::Hook& hook, const il2cpp::Code& code,auto proxy) {
            std::uint32_t first; std::memcpy(&first,reinterpret_cast<void*>(code.address),4);
            auto result=guest::install(hook,code.address,reinterpret_cast<std::uintptr_t>(proxy),first);
            if(!result) throw std::runtime_error(result.message);
        };
        try {
            install(hp_hook,bindings->hp,hp_proxy);
            install(scale_hook,bindings->scale,scale_proxy);
            install(tick_hook,bindings->tick,tick_proxy);
        } catch(...) {
            guest::remove(tick_hook); guest::remove(scale_hook); guest::remove(hp_hook); throw;
        }
    }
    if(!hp_hook.active.load()||!tick_hook.active.load()||!scale_hook.active.load())
        return features::Result::fail("Partial installation; restart required");
    god.store(settings.flag("god"));
    damage.store(std::clamp(settings.number("damage",1),1.0,10.0));
    defense.store(std::clamp(settings.number("defense",1),1.0,10.0));
    size.store(std::clamp(settings.number("player_size",1),1.0,3.0));
    return {features::Phase::active,"HP, damage, defense and player scale bound; solo modes only"};
}
features::Result neutral() {
    god.store(false); damage.store(1); defense.store(1); size.store(1);
    // Process-lifetime proxies retain call-original. The gate closes immediately;
    // the next hero update restores visual scale even while the master is off.
    return features::Result::ready();
}
}
features::Runtime& runtime() {
    static features::Runtime instance({{"archero_scalar","",{},true,apply,neutral}});
    return instance;
}
void start(const std::string&,const std::string&) { gate=runtime().gate("archero_scalar"); }
// Optional diagnostic surface of this example only; no Frida dependency in the APK.
extern "C" __attribute__((visibility("default"))) const char* guest_acceptance_metrics() {
    static thread_local std::string text;
    std::ostringstream out;
    out<<"{\"active\":"<<(gate.active()?"true":"false")<<",\"god\":"<<(god.load()?"true":"false")
       <<",\"damage\":"<<damage.load()<<",\"defense\":"<<defense.load()<<",\"size\":"<<size.load()
       <<",\"hpCalls\":"<<hp_calls.load()<<",\"modifiedCalls\":"<<changes.load()<<",\"ticks\":"<<ticks.load()
       <<",\"lastIn\":"<<last_in.load()<<",\"lastOut\":"<<last_out.load()<<",\"lastResult\":"<<last_result.load()
       <<",\"lastHero\":"<<(last_hero.load()?"true":"false")<<",\"scaleCalls\":"<<scale_calls.load()
       <<",\"scaleIn\":"<<scale_in.load()<<",\"scaleOut\":"<<scale_out.load()<<",\"failures\":"<<failures.load()<<"}";
    text=out.str(); return text.c_str();
}
} // namespace module_features
