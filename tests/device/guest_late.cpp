// A library under the fixture's control is explicitly loaded after the first settings batch.
#include "arm64_guest.h"
#include "module_features.h"

namespace module_features {
features::Runtime& runtime() {
    static features::Runtime instance({
        {"late_image", "", {}, false,
         [](const features::Settings&) {
             if (guest::library_presence("libguest_qa.so") != guest::Presence::present ||
                 guest::library_presence("guest_qa.so") != guest::Presence::absent)
                 return features::Result::fail("Guest name comparison failed");
             const auto state = guest::library_presence("libguest_late.so");
             if (state == guest::Presence::absent) return features::Result::wait("Awaiting owned library");
             if (state == guest::Presence::ambiguous) return features::Result::fail("Ambiguous image");
             return features::Result::ready();
         },
         [] { return features::Result::ready(); }}
    });
    return instance;
}
void start(const std::string&, const std::string&) {}
} // namespace module_features
