// Controller-thread starter for an engine that retains its image/VM during unload.
#include "il2cpp_observer.h"
#include <string>
namespace retained_lifecycle_example {
bool resume(std::string& error,il2cpp::Ready rebuild,il2cpp::Retired close_gates) {
    // Rebuild metadata/calibrated pointers each epoch. Retired feature graphs
    // need a fresh owner; never reopen old gates or reuse expired bindings.
    return il2cpp::start_observer("libil2cpp.so",error,std::move(rebuild),std::move(close_gates));
}
bool suspend(std::string& error) {
    // Stop feature work/hooks first, while the engine is still alive. A timeout
    // keeps the shutdown guard installed: retain the VM and retry this operation.
    il2cpp::stop_observer();
    const auto status=il2cpp::observer_status();
    if(status.find("disabled/stopped")!=0) { error=status; return false; }
    return true;
}
}
