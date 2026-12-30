#include <unistd.h>
namespace { int epoch{}; }
#define EXPORT extern "C" __attribute__((visibility("default"),noinline))
EXPORT void plugin_set_epoch(int value) { epoch=value; }
EXPORT int plugin_compute(int value) { return epoch+value; }
EXPORT int plugin_wait(int value,int* entered,int* release) {
    __atomic_store_n(entered,1,__ATOMIC_RELEASE);
    while(!__atomic_load_n(release,__ATOMIC_ACQUIRE)) usleep(1000);
    return epoch+value;
}
EXPORT int plugin_callback(int(*callback)()) { return callback(); }
