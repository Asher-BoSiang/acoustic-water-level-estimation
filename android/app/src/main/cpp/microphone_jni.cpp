#include "estimator.h"

#include <jni.h>
#include <limits>

namespace {
struct Session {
    Estimator estimator;
    bool complete = false;
    Session(int sampleRate, bool vCup) : estimator(sampleRate, 0.05, vCup) {}
};
}

extern "C" JNIEXPORT jlong JNICALL
Java_org_waterlevel_MainActivity_createEstimator(JNIEnv*, jclass, jint sampleRate, jint cupType) {
    return reinterpret_cast<jlong>(new Session(sampleRate, cupType == 1));
}

extern "C" JNIEXPORT void JNICALL
Java_org_waterlevel_MainActivity_deleteEstimator(JNIEnv*, jclass, jlong handle) {
    delete reinterpret_cast<Session*>(handle);
}

extern "C" JNIEXPORT void JNICALL
Java_org_waterlevel_MainActivity_processAudio(JNIEnv* env, jclass, jlong handle,
                                               jshortArray audio, jint length, jdoubleArray result) {
    if (!handle || !audio || length < 0 || length > env->GetArrayLength(audio)) return;
    auto& session = *reinterpret_cast<Session*>(handle);
    jshort* samples = env->GetShortArrayElements(audio, nullptr);
    if (!samples) return;
    std::optional<Estimate> latest;
    for (int i = 0; i < length; ++i) {
        if (auto estimate = session.estimator.push(samples[i])) {
            // Check every emitted estimate, even when the UI is throttled.
            if (estimate->status == Status::Tracking && estimate->percent && *estimate->percent >= 90)
                session.complete = true;
            latest = estimate;
        }
    }
    env->ReleaseShortArrayElements(audio, samples, JNI_ABORT);

    if (latest && result && env->GetArrayLength(result) >= 8) {
        const double missing = std::numeric_limits<double>::quiet_NaN();
        const jdouble values[] = {
            double(latest->status), latest->time, latest->percent.value_or(missing),
            latest->rate.value_or(missing), latest->pitch.value_or(missing),
            session.complete ? 1.0 : 0.0,
            latest->waterHeightFraction.value_or(latest->percent.value_or(missing) / 100),
            latest->bottomRadiusRatio
        };
        env->SetDoubleArrayRegion(result, 0, 8, values);
    }
}
