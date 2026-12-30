#pragma once
#include "feature_runtime.h"

namespace module_features {
// Add engine adapters to the definition in module_features.cpp. Resolve gates once during setup.
features::Runtime& runtime();
void start(const std::string& package, const std::string& data_dir);
}
