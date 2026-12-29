#include <jni.h>
#include <cstdlib>
#include <memory>
#include <cmath>
#include <string>
#include <stdexcept>

#include "native_utils.h"
#if TEMPLATE_HOUDINI
#include "arm64_guest.h"
#else
#include <shadowhook.h>
#include "il2cpp_observer.h"
#endif
#include "module_features.h"

// Engine-neutral by default. Target features belong in the consuming module; no demonstration
// hooks, guessed function boundaries, automatic byte patches or application offsets are shipped.
namespace {
std::mutex installation_mutex;
bool module_started{};
jint install(JNIEnv* env, jclass, jstring package, jstring data_dir,
             jboolean il2cpp_enabled, jstring library_name) {
    try {
        std::lock_guard lock(installation_mutex);
#if TEMPLATE_HOUDINI
        if (il2cpp_enabled) return -20;
        (void)library_name;
#else
        // Java initializes the same process-wide SHARED instance. Repeating this with the
        // same mode is supported; mixing UNIQUE/SHARED defaults is deliberately avoided.
        const int error = shadowhook_init(SHADOWHOOK_MODE_SHARED, false);
        if (error) return error;
#endif
        if (!module_started) {
#if TEMPLATE_HOUDINI && TEMPLATE_VERBOSE_LOGS
            guest::StartupTrace trace;
#endif
            module_features::start(native_utils::copy_utf_chars(env, package),
                    native_utils::copy_utf_chars(env, data_dir));
            module_started = true;
        }
        module_features::runtime().start();
#if !TEMPLATE_HOUDINI
        if (il2cpp_enabled) {
            std::string reason;
            if (!il2cpp::start_observer(native_utils::copy_utf_chars(env, library_name), reason,
                    [](il2cpp::Runtime&) { module_features::runtime().refresh(); },
                    [] { module_features::runtime().retire(); })) return -20;
        }
#endif
        return 0; // Startup accepted, not proof that a target engine or feature is ready.
    } catch (...) { return -21; }
}

jstring records(JNIEnv* env, jclass) {
    try {
#if TEMPLATE_HOUDINI
        std::string out = guest::status();
#else
        std::string out = "Native helpers: available\nIL2CPP: " + il2cpp::observer_status();
#endif
        out += "\n" + module_features::runtime().status();
#if !TEMPLATE_HOUDINI
        std::unique_ptr<char, decltype(&std::free)> detail(shadowhook_get_records(SHADOWHOOK_RECORD_ITEM_ALL), &std::free);
        if (detail) { out += '\n'; out += detail.get(); }
#endif
        return env->NewStringUTF(out.c_str());
    } catch (...) { return env->NewStringUTF("Native status unavailable"); }
}

jboolean settings(JNIEnv* env, jclass, jboolean enabled, jobjectArray keys, jdoubleArray values) {
    try {
        if (!keys || !values) throw std::invalid_argument("Missing settings arrays");
        const auto count = env->GetArrayLength(keys);
        if (count != env->GetArrayLength(values))
            throw std::invalid_argument("Invalid settings array length");
        if (module_features::runtime().empty()) return JNI_TRUE;
        std::vector<jdouble> numbers(count);
        if (count) env->GetDoubleArrayRegion(values, 0, count, numbers.data());
        if (env->ExceptionCheck()) throw std::bad_alloc();
        features::Settings next;
        next.enabled = enabled == JNI_TRUE;
        next.values.reserve(count);
        for (jsize i = 0; i < count; ++i) {
            auto key = static_cast<jstring>(env->GetObjectArrayElement(keys, i));
            if (env->ExceptionCheck()) throw std::bad_alloc();
            auto name = native_utils::copy_utf_chars(env, key);
            if (key) env->DeleteLocalRef(key);
            if (name.empty() || name.size() > 96 || !std::isfinite(numbers[i]) ||
                    !next.values.emplace(std::move(name), numbers[i]).second)
                throw std::invalid_argument("Invalid feature setting");
        }
        module_features::runtime().update(std::move(next));
        return JNI_TRUE;
    } catch (...) {
        // Stale enabled settings cannot survive a rejected update.
        try { module_features::runtime().retire(); } catch (...) {}
        return JNI_FALSE;
    }
}
} // namespace

extern "C" JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM* vm, void*) {
    JNIEnv* env = nullptr;
    if (vm->GetEnv(reinterpret_cast<void**>(&env), JNI_VERSION_1_6) != JNI_OK || !env) return JNI_ERR;
    jclass cls = env->FindClass("com/template/lsposed/NativeBridge");
    if (!cls) return JNI_ERR;
    static JNINativeMethod methods[] = {
        {"nativeInstallHooks", "(Ljava/lang/String;Ljava/lang/String;ZLjava/lang/String;)I", reinterpret_cast<void*>(install)},
        {"nativeGetRecords", "()Ljava/lang/String;", reinterpret_cast<void*>(records)},
        {"nativeUpdateSettings", "(Z[Ljava/lang/String;[D)Z", reinterpret_cast<void*>(settings)},
    };
    if (env->RegisterNatives(cls, methods, sizeof(methods) / sizeof(methods[0])) != JNI_OK) return JNI_ERR;
#if !TEMPLATE_HOUDINI
    if (!native_utils::register_natives(env)) return JNI_ERR;
#endif
    return JNI_VERSION_1_6;
}
