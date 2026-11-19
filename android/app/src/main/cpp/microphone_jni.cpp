#include "estimator.h"

#include <jni.h>
#include <limits>

extern "C" JNIEXPORT jlong JNICALL
Java_org_waterlevel_MainActivity_createEstimator(JNIEnv*, jclass, jint sampleRate) {
    return reinterpret_cast<jlong>(new Estimator(sampleRate));
}

extern "C" JNIEXPORT void JNICALL
Java_org_waterlevel_MainActivity_deleteEstimator(JNIEnv*, jclass, jlong handle) {
    delete reinterpret_cast<Estimator*>(handle);
}

extern "C" JNIEXPORT void JNICALL
Java_org_waterlevel_MainActivity_processAudio(JNIEnv* env, jclass, jlong handle,
                                               jshortArray audio, jint length, jdoubleArray result) {
    auto& estimator = *reinterpret_cast<Estimator*>(handle);
    jshort* samples = env->GetShortArrayElements(audio, nullptr);
    if (!samples) return;
    std::optional<Estimate> latest;
    for (int i = 0; i < length; ++i) {
        if (auto estimate = estimator.push(samples[i])) latest = estimate;
    }
    env->ReleaseShortArrayElements(audio, samples, JNI_ABORT);

    if (latest && result) {
        const double missing = std::numeric_limits<double>::quiet_NaN();
        const jdouble values[] = {
            double(latest->status), latest->time, latest->percent.value_or(missing),
            latest->rate.value_or(missing), latest->pitch.value_or(missing)
        };
        env->SetDoubleArrayRegion(result, 0, 5, values);
    }
}
