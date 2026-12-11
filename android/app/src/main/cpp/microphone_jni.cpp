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
    // Java reads in blocks, and the estimator keeps its frame buffer between blocks.
    std::optional<Estimate> latest;
    for (int i = 0; i < length; ++i) {
        if (auto estimate = session.estimator.push(samples[i])) {
            // Remember the first valid 90% crossing even if another estimate follows in this block.
            if (estimate->reachesCompletion())
                session.complete = true;
            latest = estimate;
        }
    }
    env->ReleaseShortArrayElements(audio, samples, JNI_ABORT);

    if (latest && result && env->GetArrayLength(result) >= 11) {
        // Send NaN for an estimate that's still missing so Java can keep listening.
        const double missing = std::numeric_limits<double>::quiet_NaN();
        const jdouble values[] = {
            double(latest->status), latest->time, latest->percent.value_or(missing),
            latest->rate.value_or(missing), latest->pitch.value_or(missing),
            session.complete ? 1.0 : 0.0,
            latest->waterHeightFraction.value_or(latest->percent.value_or(missing) / 100),
            latest->bottomRadiusRatio,
            latest->pouring ? 1.0 : 0.0,
            latest->previewConfirmed ? 1.0 : 0.0,
            latest->paused ? 1.0 : 0.0
        };
        env->SetDoubleArrayRegion(result, 0, 11, values);
    }
}
