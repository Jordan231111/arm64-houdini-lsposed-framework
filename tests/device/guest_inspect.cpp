// Managed diagnostic for the optional Vector acceptance fixture; not production.
#include "guest_session.h"
#include <jni.h>
#include <sstream>
#include <stdexcept>
#include <thread>
#include <android/log.h>
#ifndef GUEST_ENGINE_LIBRARY
#define GUEST_ENGINE_LIBRARY "libil2cpp.so"
#endif

namespace {
template<class T> T require(il2cpp::Result<T> value) {
    if (!value) throw std::runtime_error(value.error);
    return std::move(value.value);
}
std::string quote(std::string_view text) {
    std::string result = "\"";
    for (unsigned char c : text) {
        if (c == '"' || c == '\\') result += '\\';
        if (c >= 32) result += c;
    }
    return result + '"';
}
}
static std::string inspect() {
    static std::string result;
    try {
        guest::Session guest;
        __android_log_print(ANDROID_LOG_INFO, "GuestInspect", "bind");
        auto bound = guest.bind(GUEST_ENGINE_LIBRARY);
        const auto& image = guest.image();
        std::ostringstream out;
        out << "{\"guestArchitecture\":\"arm64\",\"image\":" << quote(image.path)
            << ",\"base\":" << quote(std::to_string(image.base))
            << ",\"segments\":" << image.ranges.size()
            << ",\"bound\":" << (bound ? "true" : "false");
        if (!bound) out << ",\"bindingError\":" << quote(bound.error);
#if GUEST_PROBE_MANAGED
        require(std::move(bound));
        // This variant is run only after the operator has observed the engine's
        // initialized UI. Production adapters must supply a real readiness event.
        guest.runtime.confirm_initialized();
        __android_log_print(ANDROID_LOG_INFO, "GuestInspect", "attach");
        auto thread = guest.runtime.attach();
        if (!thread) throw std::runtime_error("IL2CPP thread attachment failed");
        auto& vm = guest.runtime;
        const void* core = vm.api().get_corlib();
        const char* name = core ? vm.api().image_get_name(core) : nullptr;
        if (!name) throw std::runtime_error("Core library absent");
        auto math = require(vm.find_class(name, "System", "Math"));
        __android_log_print(ANDROID_LOG_INFO, "GuestInspect", "invoke");
        auto abs = require(vm.find_method(math, "Abs", "System.Int32", {"System.Int32"}, true));
        std::int32_t negative = -7;
        auto invocation = vm.invoke(abs, nullptr, {&negative});
        if (!invocation || require(vm.unbox<std::int32_t>(invocation.value)) != 7)
            throw std::runtime_error("Managed primitive invocation failed");
        auto strings=require(vm.find_class(name,"System","String"));
        auto concat=require(vm.find_method(strings,"Concat","System.String",{"System.String","System.String"},true));
        auto left=require(vm.string("guest-")),right=require(vm.string("audit"));
        auto combined=vm.invoke(concat,nullptr,{left.get(),right.get()});
        if(!combined || require(vm.string_value(combined.value))!=u"guest-audit")
            throw std::runtime_error("Managed reference invocation failed");
        auto integers=require(vm.find_class(name,"System","Int64"));
        auto parse=require(vm.find_method(integers,"Parse","System.Int64",{"System.String"},true));
        auto maximum_text=require(vm.string("9223372036854775807"));
        auto maximum=vm.invoke(parse,nullptr,{maximum_text.get()});
        if(!maximum || require(vm.unbox<std::int64_t>(maximum.value))!=INT64_MAX)
            throw std::runtime_error("Exact Int64 invocation failed");
        auto invalid=require(vm.string("not-an-integer"));
        auto exception=vm.invoke(parse,nullptr,{invalid.get()});
        if(exception || !exception.exception.get()) throw std::runtime_error("Managed exception was not captured");
        __android_log_print(ANDROID_LOG_INFO, "GuestInspect", "calibrate");
        auto layout = require(vm.calibrate_method_pointer());
        auto code = require(vm.code_pointer(abs, layout));
        out << ",\"primitiveInvoke\":true,\"referenceInvoke\":true,\"exactInt64\":true,\"exceptionCaught\":true,\"methodPointer\":" << quote(std::to_string(code.address))
            << ",\"calibratedSlots\":" << layout.slots.size();
#endif
        out << '}';
        result = out.str();
    } catch (const std::exception& error) {
        result = "{\"error\":" + quote(error.what()) + '}';
    }
    return result;
}
extern "C" JNIEXPORT jlong guest_probe(JNIEnv*, jclass) {
    static std::string result;
    // Give IL2CPP a genuine guest pthread/TLS lifetime, not the host Frida thread.
    std::thread worker([&] { result = inspect(); });
    worker.join();
    return reinterpret_cast<jlong>(result.c_str());
}
