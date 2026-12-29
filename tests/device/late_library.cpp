// Owned test fixture; no target application code.
#include <cstdint>
namespace { const char text[] = "owned-guest-string-reference"; }
extern "C" {
__attribute__((visibility("default"))) int template_fixture_value = 7;
__attribute__((visibility("default"))) const char* template_fixture_text_pointer = text;
}
extern "C" __attribute__((visibility("default"), noinline))
const char* template_fixture_text() { return text; }
extern "C" __attribute__((visibility("default"), noinline))
int template_fixture_add(int left, int right) {
    volatile int value = left + right;
    return value;
}
