#include <jni.h>

extern "C" __attribute__((noinline, visibility("default"))) int fixture_compute(int value) {
    return value * 2;
}
extern "C" JNIEXPORT jint JNICALL
Java_org_template_audit_host_MainActivity_computeValue(JNIEnv*, jclass, jint value) {
    return fixture_compute(value);
}
