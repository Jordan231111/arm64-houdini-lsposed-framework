// Generic read-only Unreal reflection starter. The owning application adapter
// constructs Runtime from a reviewed build identity, Layout and engine exports,
// then calls this at a verified game-thread frame boundary.
#include "unreal_runtime.h"

unreal::Result read_world_time(unreal::Runtime& engine,float& output) {
    try {
        if(!engine.begin_frame()) return {false,"Waiting for the engine's game thread outside GC"};
        auto world=engine.world();
        if(!world.address) return {false,"Waiting for a live world"};
        auto receiver=engine.find(u"Default__GameplayStatics",u"GameplayStatics");
        auto method=engine.find(u"GetGlobalTimeDilation",u"Function",u"GameplayStatics");
        // Public Unreal function schema, validated against live FProperty metadata.
        const unreal::Contract contract{{
            {u"WorldContextObject",u"ObjectProperty",0,8,false},
            {u"ReturnValue",u"FloatProperty",8,4,true}}};
        std::array<std::byte,16> frame{};
        std::memcpy(frame.data(),&world.address,sizeof(world.address));
        auto result=engine.invoke(receiver,method,frame,contract);
        if(result) std::memcpy(&output,frame.data()+8,sizeof(output));
        return result;
    } catch(const std::exception& error) { return {false,error.what()}; }
}
