#pragma once
#include "unreal_runtime.h"
namespace hello_neighbor {
// Optional acceptance profile from the installed ARM64 2.3.55 build. Layout was
// checked by a live SDK dump, exported code and independent reflected contracts.
inline constexpr const char* build_id="4a3d1c9a84471ffb50feb809391e753ebba03019";
inline constexpr std::uintptr_t tick_extent=0x245c; // exact ELF symbol extent in this build
inline unreal::Layout layout() {
    unreal::Layout p;
    p.object_index=0xc; p.object_flags=8; p.object_class=0x10; p.object_name=0x18; p.object_outer=0x20;
    p.array_chunks=0x10; p.array_count=0x24; p.item_size=0x18; p.item_serial=0x10; p.item_flags=8; p.items_per_chunk=65536;
    p.dead_object_flags=0x18000; p.dead_item_flags=0x30000000;
    p.name_bits=16; p.name_stride=2; p.name_string=2; p.name_length_shift=6; p.name_wide_mask=1;
    p.super_struct=0x40; p.child_properties=0x50; p.field_next=0x20; p.field_name=0x28; p.field_class=8;
    p.property_array_dim=0x34; p.property_size=0x38; p.property_offset=0x4c; p.property_flags=0x40;
    p.property_object_class=0x78;
    p.function_size=0xb6; p.function_count=0xb4; p.function_flags=0xb0; p.process_event_slot=69;
    return p;
}
}
