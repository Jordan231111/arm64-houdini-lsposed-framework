// Disposable fixture only. Observe the state received by the real native worker.
#include "module_features.h"

#include <cmath>

namespace module_features {
features::Runtime& runtime() {
    static features::Runtime instance({
        {"guest_check", "qa_prerequisite", {}, true,
         [](const features::Settings& settings) {
             const auto scaled = std::lround(20 * settings.number("multiplier"));
             return features::Result{features::Phase::active, "scaled=" + std::to_string(scaled)};
         },
         [] { return features::Result::ready(); }}
    });
    return instance;
}
void start(const std::string&, const std::string&) {}
} // namespace module_features
