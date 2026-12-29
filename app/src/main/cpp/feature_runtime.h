#pragma once
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

namespace features {
struct Settings {
    bool enabled{};
    std::unordered_map<std::string, double> values;
    double number(const std::string& key, double fallback = 0) const;
    bool flag(const std::string& key) const { return number(key) != 0; }
};

enum class Phase { disabled, waiting, active, failed, cleanup_failed };
struct Result {
    Phase phase;
    std::string detail;
    static Result ready() { return {Phase::active, {}}; }
    static Result wait(std::string reason) { return {Phase::waiting, std::move(reason)}; }
    static Result fail(std::string reason) { return {Phase::failed, std::move(reason)}; }
};

struct Feature {
    std::string id;
    // Empty toggle means requested whenever the master policy permits it.
    std::string toggle;
    std::vector<std::string> dependencies;
    bool follows_master{true};
    // Apply validates/resolves, installs or updates, and publishes its own immutable settings.
    // Both callbacks must be idempotent. Remove must clean up a partially failed apply.
    std::function<Result(const Settings&)> apply;
    std::function<Result()> remove;
};

class Gate {
public:
    bool active() const noexcept;
private:
    friend class Plan;
    struct Requirement { std::size_t word; std::uint64_t mask; };
    struct Publication {
        explicit Publication(std::size_t count) : size(count), words(new std::atomic<std::uint64_t>[count]{}) {}
        std::size_t size;
        std::unique_ptr<std::atomic<std::uint64_t>[]> words;
        std::atomic<bool> retired{false};
        std::atomic<std::uint64_t> requested{1}, applied{0};
    };
    std::shared_ptr<Publication> publication_;
    std::vector<Requirement> required_;
};

// An explicit feature graph for one engine lifetime. Reconcile, stop and status share one owner
// thread. Gate reads and retire() are thread-safe. The consumer quiesces in-flight calls before
// unloading code or releasing callback-owned resources.
class Plan {
public:
    explicit Plan(std::vector<Feature> features);
    ~Plan() { retire(); }
    Plan(const Plan&) = delete;
    Plan& operator=(const Plan&) = delete;
    Gate gate(const std::string& id) const;
    void reconcile(const Settings& settings) { reconcile(settings, changed()); }
    void stop(); // Removes in reverse dependency order while the target runtime is still live.
    void retire() noexcept; // Only closes gates. Safe to call from a loader/lifecycle callback.
    bool retired() const noexcept;
    bool empty() const { return features_.empty(); }
    bool pending() const noexcept {
        return publication_->requested.load(std::memory_order_acquire) !=
                publication_->applied.load(std::memory_order_acquire);
    }
    std::string status() const;
private:
    friend class Runtime;
    struct State {
        Result result{Phase::disabled, {}};
        bool requested{}, engaged{}, dirty{}, cleanup_failed_this_pass{};
    };
    std::vector<Feature> features_;
    std::vector<State> states_;
    std::vector<std::vector<Gate::Requirement>> required_;
    std::vector<std::vector<std::size_t>> dependents_;
    std::vector<std::size_t> order_;
    std::shared_ptr<Gate::Publication> publication_;
    void reconcile(const Settings& settings, std::uint64_t generation);
    std::uint64_t changed() noexcept;
    void publish(std::size_t index, bool active) noexcept;
    void close_gates() noexcept;
    bool depends_on(std::size_t dependent, std::size_t prerequisite) const;
    bool remove(std::size_t index);
    void remove_dependents(std::size_t index);
};

// Coalesces settings and explicit readiness notifications on one worker. No periodic retries.
// The empty template starts no worker. A fresh Runtime is required after retirement.
class Runtime {
public:
    explicit Runtime(std::vector<Feature> features) : plan_(std::move(features)) {}
    ~Runtime();
    Runtime(const Runtime&) = delete;
    Runtime& operator=(const Runtime&) = delete;
    Gate gate(const std::string& id) const { return plan_.gate(id); }
    bool empty() const { return plan_.empty(); }
    void start();
    void update(Settings settings);
    void refresh();
    void retire() noexcept { plan_.retire(); }
    std::string status() const;
private:
    Plan plan_;
    mutable std::mutex mutex_;
    std::condition_variable changed_;
    Settings settings_;
    std::uint64_t generation_{1}, status_generation_{};
    bool pending_{}, stopping_{}, started_{};
    std::thread worker_;
    std::string status_{"Native features: awaiting settings"};
    void schedule();
    void run();
};
} // namespace features
