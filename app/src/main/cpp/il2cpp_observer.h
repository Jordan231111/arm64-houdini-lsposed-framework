#pragma once
#include "il2cpp_runtime.h"
#include <functional>
#include <string>

namespace il2cpp {
// Optional process-lifetime adapter; no game methods are hooked or invoked.
using Ready = std::function<void(Runtime&)>;
using Retired = std::function<void()>;
// Ready runs on the observer worker. Retired only invalidates/signals and may run under the
// loader lock. Neither callback may call start_observer/stop_observer.
bool start_observer(const std::string& library, std::string& error, Ready ready = {}, Retired retired = {});
void stop_observer();
std::string observer_status();
Runtime* observed_runtime(); // nullptr until initialization and public metadata are verified.
}
