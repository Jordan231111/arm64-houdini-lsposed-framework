#include "module_features.h"

namespace module_features {
features::Runtime& runtime() {
    static features::Runtime instance({});
    return instance;
}
void start(const std::string&, const std::string&) {
    // Start target library observers here. Notify runtime().refresh() after validated readiness.
    // Retirement callbacks call runtime().retire() before the owning image becomes unavailable.
}
}
