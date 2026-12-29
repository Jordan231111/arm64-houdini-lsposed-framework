#include "feature_runtime.h"
#include <algorithm>
#include <cmath>
#include <map>
#include <stdexcept>

namespace features {
namespace {
std::uint64_t bit(std::size_t index) { return std::uint64_t{1} << (index % 64); }
const char* label(Phase phase) {
    switch (phase) {
        case Phase::disabled: return "disabled";
        case Phase::waiting: return "waiting";
        case Phase::active: return "active";
        case Phase::failed: return "failed";
        case Phase::cleanup_failed: return "cleanup failed";
    }
    return "failed";
}
template<class Callback> Result attempt(Callback&& callback) {
    try { return callback(); }
    catch (const std::exception& error) { return Result::fail(error.what()); }
    catch (...) { return Result::fail("Native callback threw"); }
}
}

double Settings::number(const std::string& key, double fallback) const {
    auto value = values.find(key);
    return value != values.end() && std::isfinite(value->second) ? value->second : fallback;
}
bool Gate::active() const noexcept {
    if (!publication_ || required_.empty() || publication_->retired.load(std::memory_order_acquire)) return false;
    const auto generation = publication_->requested.load(std::memory_order_acquire);
    if (publication_->applied.load(std::memory_order_acquire) != generation) return false;
    for (const auto& required : required_) {
        const auto current = publication_->words[required.word].load(std::memory_order_acquire);
        if ((current & required.mask) != required.mask) return false;
    }
    return publication_->requested.load(std::memory_order_acquire) == generation &&
            !publication_->retired.load(std::memory_order_acquire);
}
Plan::Plan(std::vector<Feature> features) : features_(std::move(features)),
        states_(features_.size()), required_(features_.size()), dependents_(features_.size()),
        publication_(std::make_shared<Gate::Publication>((features_.size() + 63) / 64)) {
    std::unordered_map<std::string, std::size_t> indices;
    for (std::size_t i = 0; i < features_.size(); ++i) {
        const auto& feature = features_[i];
        if (feature.id.empty() || !feature.apply || !feature.remove || !indices.emplace(feature.id, i).second)
            throw std::invalid_argument("Feature groups require unique IDs and apply/remove callbacks");
    }
    std::vector<std::vector<std::size_t>> dependencies(features_.size());
    std::vector<std::size_t> remaining(features_.size());
    for (std::size_t i = 0; i < features_.size(); ++i) {
        for (const auto& dependency : features_[i].dependencies) {
            auto found = indices.find(dependency);
            if (found == indices.end()) throw std::invalid_argument("Unknown feature dependency: " + dependency);
            dependencies[i].push_back(found->second);
            dependents_[found->second].push_back(i);
            ++remaining[i];
        }
        if (!remaining[i]) order_.push_back(i);
    }
    for (std::size_t cursor = 0; cursor < order_.size(); ++cursor) {
        const auto index = order_[cursor];
        std::map<std::size_t, std::uint64_t> words{{index / 64, bit(index)}};
        for (auto dependency : dependencies[index])
            for (const auto& required : required_[dependency]) words[required.word] |= required.mask;
        for (const auto& [word, mask] : words) required_[index].push_back({word, mask});
        for (auto dependent : dependents_[index])
            if (--remaining[dependent] == 0) order_.push_back(dependent);
    }
    if (order_.size() != features_.size()) throw std::invalid_argument("Feature dependency cycle");
}
Gate Plan::gate(const std::string& id) const {
    for (std::size_t i = 0; i < features_.size(); ++i) {
        if (features_[i].id != id) continue;
        Gate gate;
        gate.publication_ = publication_;
        gate.required_ = required_[i];
        return gate;
    }
    throw std::invalid_argument("Unknown feature gate: " + id);
}
void Plan::publish(std::size_t index, bool active) noexcept {
    auto& word = publication_->words[index / 64];
    if (active) word.fetch_or(bit(index), std::memory_order_release);
    else word.fetch_and(~bit(index), std::memory_order_release);
}
void Plan::close_gates() noexcept {
    for (std::size_t i = 0; i < publication_->size; ++i) publication_->words[i].store(0, std::memory_order_release);
}
bool Plan::depends_on(std::size_t dependent, std::size_t prerequisite) const {
    for (const auto& required : required_[dependent])
        if (required.word == prerequisite / 64) return required.mask & bit(prerequisite);
    return false;
}
void Plan::retire() noexcept { publication_->retired.store(true, std::memory_order_release); }
bool Plan::retired() const noexcept { return publication_->retired.load(std::memory_order_acquire); }
std::uint64_t Plan::changed() noexcept { return publication_->requested.fetch_add(1, std::memory_order_acq_rel) + 1; }

bool Plan::remove(std::size_t index) {
    auto& state = states_[index];
    publish(index, false);
    if (!state.engaged) return true;
    if (retired() || state.cleanup_failed_this_pass) return false;
    // Each engaged child retains its own prerequisites, including this group.
    for (auto child : dependents_[index]) {
        if (states_[child].engaged) {
            state.dirty = true;
            state.result = {Phase::cleanup_failed, "Dependent cleanup is pending"};
            return false;
        }
    }
    auto result = attempt(features_[index].remove);
    if (result.phase != Phase::active) {
        state.dirty = true;
        state.cleanup_failed_this_pass = true;
        state.result = {Phase::cleanup_failed, std::move(result.detail)};
        return false;
    }
    state.engaged = state.dirty = false;
    state.result = {Phase::disabled, {}};
    return true;
}
void Plan::remove_dependents(std::size_t index) {
    if (dependents_[index].empty()) {
        remove(index);
        return;
    }
    for (auto it = order_.rbegin(); it != order_.rend(); ++it)
        if (depends_on(*it, index)) remove(*it);
}
void Plan::reconcile(const Settings& settings, std::uint64_t generation) {
    if (retired()) return;
    std::vector<std::uint64_t> desired(publication_->size);
    for (std::size_t i = 0; i < features_.size(); ++i) {
        const auto& feature = features_[i];
        states_[i].cleanup_failed_this_pass = false;
        states_[i].requested = (!feature.follows_master || settings.enabled) &&
                (feature.toggle.empty() || settings.flag(feature.toggle));
        if (states_[i].requested) desired[i / 64] |= bit(i);
    }
    // Close dependent gates before any prerequisite is removed.
    close_gates();
    for (auto it = order_.rbegin(); it != order_.rend(); ++it) {
        const auto& requirements = required_[*it];
        const bool requested = std::all_of(requirements.begin(), requirements.end(),
                [&](const auto& need) { return (desired[need.word] & need.mask) == need.mask; });
        if (states_[*it].dirty || !requested) remove(*it);
    }
    for (auto i : order_) {
        if (retired()) return;
        auto& state = states_[i];
        if (!state.requested) {
            if (!state.dirty) state.result = {Phase::disabled, {}};
            continue;
        }
        const auto& requirements = required_[i];
        const bool dependencies_ready = std::all_of(requirements.begin(), requirements.end(), [&](const auto& need) {
            const auto mask = need.word == i / 64 ? need.mask & ~bit(i) : need.mask;
            return (publication_->words[need.word].load(std::memory_order_acquire) & mask) == mask;
        });
        if (!dependencies_ready) {
            if (remove(i)) state.result = Result::wait("Required feature group is inactive");
            continue;
        }
        if (state.dirty && !remove(i)) continue;
        publish(i, false);
        state.engaged = true;
        auto result = attempt([&] { return features_[i].apply(settings); });
        if (retired()) return;
        if (result.phase == Phase::active) {
            state.result = std::move(result);
            publish(i, true);
        } else {
            remove_dependents(i);
            if (!state.dirty) state.result = std::move(result);
        }
    }
    publication_->applied.store(generation, std::memory_order_release);
}
void Plan::stop() {
    changed();
    close_gates();
    for (auto it = order_.rbegin(); it != order_.rend(); ++it) {
        states_[*it].cleanup_failed_this_pass = false;
        remove(*it);
    }
}
std::string Plan::status() const {
    if (retired()) return "Native features: retired; restart required";
    if (empty()) return "Native features: no target adapters configured";
    std::string text;
    for (std::size_t i = 0; i < features_.size(); ++i) {
        if (!text.empty()) text += '\n';
        const auto& state = states_[i];
        text += features_[i].id + ": " + label(state.result.phase) +
                " (requested=" + (state.requested ? "true)" : "false)");
        if (!state.result.detail.empty()) text += " " + state.result.detail;
    }
    return text;
}

Runtime::~Runtime() {
    retire();
    {
        std::lock_guard lock(mutex_);
        stopping_ = true;
    }
    changed_.notify_one();
    if (worker_.joinable()) worker_.join();
}
void Runtime::schedule() {
    if (!started_ || stopping_ || plan_.retired() || plan_.empty()) return;
    pending_ = true;
    changed_.notify_one();
}
void Runtime::start() {
    std::lock_guard lock(mutex_);
    if (stopping_ || plan_.retired()) throw std::logic_error("Native runtime retired");
    if (started_) return;
    // Construct before publishing startup. A failed allocation or thread creation can be retried.
    if (plan_.empty()) status_ = plan_.status();
    else worker_ = std::thread(&Runtime::run, this);
    started_ = true;
    schedule();
}
void Runtime::update(Settings settings) {
    std::lock_guard lock(mutex_);
    settings_ = std::move(settings);
    generation_ = plan_.changed();
    schedule();
}
void Runtime::refresh() {
    std::lock_guard lock(mutex_);
    generation_ = plan_.changed();
    schedule();
}
std::string Runtime::status() const {
    std::lock_guard lock(mutex_);
    if (plan_.retired()) return "Native features: retired; restart required";
    // Publication of a gate can precede construction of its human-readable status.
    if (started_ && !plan_.empty() && status_generation_ != generation_)
        return "Native features: settings pending\nLast completed update\n" + status_;
    return status_;
}
void Runtime::run() {
    for (;;) {
        try {
            Settings current;
            std::uint64_t generation;
            {
                std::unique_lock lock(mutex_);
                changed_.wait(lock, [&] { return stopping_ || pending_; });
                if (stopping_) return;
                current = settings_;
                generation = generation_;
                pending_ = false;
            }
            plan_.reconcile(current, generation);
            auto status = plan_.status();
            std::lock_guard lock(mutex_);
            status_ = std::move(status);
            status_generation_ = generation;
        } catch (...) {
            plan_.retire();
            std::lock_guard lock(mutex_);
            status_ = "Native features: worker failed; restart required";
            return;
        }
    }
}
} // namespace features
