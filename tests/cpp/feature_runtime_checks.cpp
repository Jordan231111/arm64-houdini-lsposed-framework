#include "feature_runtime.h"
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <stdexcept>

using namespace features;
using namespace std::chrono_literals;
void check(bool value, const char* message) {
    if (!value) { std::cerr << message << '\n'; std::exit(1); }
}
template<class Predicate> void wait(Predicate predicate) {
    const auto end = std::chrono::steady_clock::now() + 3s;
    while (!predicate()) {
        check(std::chrono::steady_clock::now() < end, "Timed out waiting for the fixture worker");
        std::this_thread::sleep_for(1ms);
    }
}
Feature feature(std::string id, std::vector<std::string> dependencies = {}) {
    return {std::move(id), "", std::move(dependencies), true,
            [](const Settings&) { return Result::ready(); }, [] { return Result::ready(); }};
}
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const std::string name = argv[1];
    if (name == "graph") {
        auto must_reject = [](std::vector<Feature> items) {
            try { Plan invalid(std::move(items)); } catch (const std::invalid_argument&) { return; }
            check(false, "Invalid feature graph accepted");
        };
        must_reject({feature("a", {"missing"})});
        must_reject({feature("a", {"b"}), feature("b", {"a"})});
        must_reject({feature("a"), feature("a")});
        auto a = feature("a"); a.apply = {}; must_reject({a});
    } else if (name == "many_groups") {
        std::vector<Feature> definitions;
        for (int i = 0; i < 130; ++i) {
            auto item = feature("group" + std::to_string(i), i ? std::vector<std::string>{"group" + std::to_string(i - 1)} :
                    std::vector<std::string>{});
            if (i == 64) item.toggle = "allow64";
            definitions.push_back(std::move(item));
        }
        Plan plan(std::move(definitions));
        plan.reconcile({true, {{"allow64", 1}}});
        check(plan.gate("group129").active(), "A group spanning several gate words was lost");
        plan.reconcile({true, {{"allow64", 0}}});
        check(plan.gate("group63").active() && !plan.gate("group64").active() &&
                !plan.gate("group129").active(), "Cross-word dependency gating failed");
    } else if (name == "dependencies") {
        bool ready = false;
        int applies = 0;
        std::vector<std::string> removed;
        auto guard = feature("guard");
        guard.follows_master = false;
        guard.apply = [&](const Settings&) { return ready ? Result::ready() : Result::wait("Awaiting coverage"); };
        guard.remove = [&] { removed.push_back("guard"); return Result::ready(); };
        auto effect = feature("effect", {"guard"});
        effect.apply = [&](const Settings&) { ++applies; return Result::ready(); };
        effect.remove = [&] { removed.push_back("effect"); return Result::ready(); };
        Plan plan({effect, guard}); // Deliberately declared in reverse dependency order.
        auto gate = plan.gate("effect");
        plan.reconcile({true, {}});
        check(!gate.active() && applies == 0, "An unmet prerequisite allowed an effect");
        ready = true; plan.reconcile({true, {}});
        check(gate.active() && applies == 1, "Ready dependencies did not enable the effect");
        plan.reconcile({false, {}});
        check(!gate.active() && plan.gate("guard").active(), "Independent protection lost its master policy");
        removed.clear(); plan.reconcile({true, {}}); plan.stop();
        check(removed == std::vector<std::string>({"effect", "guard"}), "Teardown order violated dependencies");
    } else if (name == "partial_failure") {
        bool cleanup_fails = true;
        int installed = 0;
        auto item = feature("effect");
        item.apply = [&](const Settings&) {
            ++installed;
            return Result::fail("Second hook failed");
        };
        item.remove = [&] {
            if (cleanup_fails) return Result::fail("Unhook failed");
            --installed; return Result::ready();
        };
        Plan plan({item});
        plan.reconcile({true, {}});
        check(!plan.gate("effect").active() && installed == 1, "Partial failure was published or lost");
        plan.reconcile({true, {}});
        check(installed == 1, "Failed cleanup permitted another installation");
        cleanup_fails = false; plan.reconcile({false, {}});
        check(installed == 0, "Cleanup could not be retried");
    } else if (name == "cleanup_retry") {
        auto item = feature("item");
        int removals = 0, applies = 0;
        item.apply = [&](const Settings&) { ++applies; return Result::fail("Partial setup"); };
        item.remove = [&] { return ++removals < 3 ? Result::fail("Still busy") : Result::ready(); };
        Plan plan({item});
        plan.reconcile({true, {}});
        plan.reconcile({true, {}});
        check(removals == 2 && applies == 1, "Cleanup failure retried or reapplied in the same update");
        plan.reconcile({false, {}});
        check(removals == 3 && !plan.gate("item").active(), "Next update did not retry cleanup");
    } else if (name == "retain_prerequisite") {
        bool fail_cleanup = true;
        bool guard_live = false;
        auto guard = feature("guard");
        guard.apply = [&](const Settings&) { guard_live = true; return Result::ready(); };
        guard.remove = [&] { guard_live = false; return Result::ready(); };
        auto dependent = feature("dependent", {"guard"});
        dependent.remove = [&] { return fail_cleanup ? Result::fail("Busy") : Result::ready(); };
        Plan plan({guard, dependent});
        plan.reconcile({true, {}}); plan.reconcile({false, {}});
        check(guard_live && !plan.gate("guard").active(), "Live dependent lost its prerequisite resource");
        fail_cleanup = false; plan.reconcile({false, {}});
        check(!guard_live, "Prerequisite was retained after successful cleanup");
    } else if (name == "shared_prerequisite") {
        bool busy = true;
        std::vector<std::string> cleanup;
        auto base = feature("base");
        auto left = feature("left", {"base"});
        auto right = feature("right", {"base"});
        auto leaf = feature("leaf", {"left", "right"});
        for (auto* group : {&base, &left, &right}) {
            group->remove = [&, id = group->id] { cleanup.push_back(id); return Result::ready(); };
        }
        leaf.remove = [&] { return busy ? Result::wait("Busy") : Result::ready(); };
        Plan plan({leaf, right, base, left});
        plan.reconcile({true, {}});
        plan.reconcile({false, {}});
        check(cleanup.empty(), "A busy leaf lost transitive or shared prerequisites");
        busy = false;
        plan.stop();
        check(cleanup.size() == 3 && cleanup.back() == "base", "Shared prerequisite released out of order");
    } else if (name == "retirement") {
        int cleanups = 0;
        auto item = feature("item");
        Plan* owner = nullptr;
        item.apply = [&](const Settings&) { owner->retire(); return Result::ready(); };
        item.remove = [&] { ++cleanups; return Result::ready(); };
        Plan plan({item}); owner = &plan;
        auto gate = plan.gate("item");
        plan.reconcile({true, {}}); plan.stop(); plan.reconcile({true, {}});
        check(!gate.active() && cleanups == 0, "Retirement invoked stale code or republished a feature");
    } else if (name == "exceptions") {
        int cleanups = 0;
        auto item = feature("item");
        item.apply = [](const Settings&) -> Result { throw std::runtime_error("fixture failure"); };
        item.remove = [&] { ++cleanups; return Result::ready(); };
        Plan plan({item}); plan.reconcile({true, {}});
        check(!plan.gate("item").active() && cleanups == 1, "Thrown installation did not clean up");
        check(plan.status().find("fixture failure") != std::string::npos, "Failure detail was lost");
    } else if (name == "coalescing") {
        std::mutex mutex;
        std::condition_variable changed;
        bool entered = false, release = false;
        std::atomic<int> value{0}, calls{0};
        auto item = feature("item");
        item.apply = [&](const Settings& settings) {
            if (++calls == 1) {
                std::unique_lock lock(mutex);
                entered = true; changed.notify_one();
                changed.wait(lock, [&] { return release; });
            }
            value = static_cast<int>(settings.number("value"));
            return Result::ready();
        };
        Runtime runtime({item});
        runtime.update({true, {{"value", 1}}});
        check(calls == 0, "Settings started adapters before initialization");
        runtime.start();
        {
            std::unique_lock lock(mutex);
            check(changed.wait_for(lock, 3s, [&] { return entered; }), "Worker did not enter");
        }
        const auto gate = runtime.gate("item");
        for (int i = 2; i <= 100; ++i) runtime.update({true, {{"value", i}}});
        check(!gate.active(), "An obsolete settings batch was active");
        check(runtime.status().find("settings pending") != std::string::npos, "Incomplete batch reported current");
        { std::lock_guard lock(mutex); release = true; }
        changed.notify_one();
        wait([&] { return gate.active(); });
        check(value == 100 && calls == 2, "Updates were lost or each intermediate value was replayed");
        wait([&] { return runtime.status().find("settings pending") == std::string::npos; });
        check(runtime.status().find("item: active") != std::string::npos, "Status did not catch up");
        runtime.update({false, {}});
        check(!gate.active(), "Disable left the previous generation active");
        wait([&] { return runtime.status().find("disabled") != std::string::npos; });
    } else if (name == "startup") {
        Runtime empty({});
        empty.start();
        empty.start();
        check(empty.status().find("no target adapters") != std::string::npos, "Missing empty plan status");
        std::atomic<int> calls{};
        auto item = feature("item");
        item.apply = [&](const Settings&) { ++calls; return Result::ready(); };
        for (int round = 1; round <= 10; ++round) {
            Runtime runtime({item});
            runtime.update({true, {}});
            std::vector<std::thread> contenders;
            for (int i = 0; i < 8; ++i) contenders.emplace_back([&] { runtime.start(); });
            for (auto& thread : contenders) thread.join();
            const auto gate = runtime.gate("item");
            wait([&] { return gate.active(); });
            check(calls == round, "Repeated start scheduled multiple updates");
            runtime.retire();
            check(!gate.active(), "Retired gate is still active");
            bool rejected = false;
            try { runtime.start(); } catch (const std::logic_error&) { rejected = true; }
            check(rejected, "Retired runtime accepted a restart");
        }
    } else if (name == "late_readiness") {
        std::atomic<bool> ready{false};
        std::atomic<int> calls{0};
        auto item = feature("item");
        item.apply = [&](const Settings&) {
            ++calls;
            return ready ? Result::ready() : Result::wait("Awaiting library");
        };
        Runtime runtime({item}); runtime.update({true, {}}); runtime.start();
        wait([&] { return runtime.status().find("Awaiting library") != std::string::npos; });
        std::this_thread::sleep_for(40ms);
        check(calls == 1, "Waiting adapters were polled");
        ready = true; runtime.refresh();
        wait([&] { return runtime.gate("item").active(); });
        check(calls == 2, "Explicit readiness did not retry once");
    } else return 2;
    std::cout << name << " passed\n";
}
