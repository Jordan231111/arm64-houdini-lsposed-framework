// Optional owner-controlled plugin starter. Build this into the owner's module,
// configure its exact int(int) ABI/export, and handle every returned error.
#include "guest_lifetime.h"

namespace plugin_example {
// The owner serializes start/stop and only starts external callers after start.
// BoundFunction copies may then be called concurrently; do not race assignment
// of this convenience variable against those callers.
guest::ReloadableLibrary plugin;
guest::BoundFunction<int(int)> compute;

guest::LifetimeResult start(const std::string& path,const char* export_name) {
    auto opened=plugin.open_owned(path);
    if(!opened) return opened;
    guest::LifetimeResult result;
    compute=plugin.bind<int(int)>(export_name,result);
    if(!result) plugin.close();
    return result;
}
guest::CallResult<int> run(int value) { return compute(value); }
guest::LifetimeResult stop() {
    // First stop any plugin-owned background work using its documented API.
    // This closes admission, drains guarded calls, restores owned hooks, and
    // releases the loader reference. Timeout keeps it pinned and retired.
    return plugin.close();
}
}
