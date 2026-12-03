// tapbridge.m: the only native (non-Python) part of the app.
//
// Real-time audio cannot run Python (GIL + garbage collector = crackles), so this
// small helper does the per-buffer work, in the audio device's own callback:
//
//   Core Audio IOProc on the tap aggregate device (HAL real-time thread)
//     inData  = the process tap (all system audio, minus us)
//       -> AVAudioEngine in manual rendering REALTIME mode
//          (graph built in Python: input -> Spatial Audio / EQ / ... -> main mixer)
//     outData = the real speakers (main sub-device of the same aggregate)
//
// One device, one clock, one callback: no ring buffer and no extra latency.
// Python owns the graph and all settings. This file only moves samples and keeps
// peak meters. Why not AVAudioEngine's own input node: it reports 0 input channels
// for a tap+speaker aggregate ("Input HW format is invalid").
//
// Build: scripts/build_native.sh   Python side: src/tapbridge.py
#import <AVFoundation/AVFoundation.h>
#import <CoreAudio/CoreAudio.h>
#include <math.h>
#include <stdatomic.h>
#include <string.h>

#define TB_MAX_CH 8
#define TB_MAX_STREAMS 32  // aggregate input streams: the output device's own inputs (if any), then the taps
#define TB_RING 16384      // recent output samples (mono) for the spectrum analyzer; power of two

enum {
    TB_OK = 0,
    TB_ERR_ENGINE_MODE = -1,    // engine is not in manual rendering realtime mode
    TB_ERR_FORMAT = -2,         // engine format is not deinterleaved Float32, <= TB_MAX_CH channels
    TB_ERR_INPUT_BLOCK = -3,    // setManualRenderingInputPCMFormat:inputBlock: failed
    TB_ERR_STREAM_FORMAT = -4,  // a device stream is not Float32 linear PCM
    TB_ERR_STATE = -5,          // already started
};

typedef struct {
    uint64_t callbacks;      // IOProc calls
    uint64_t frames;         // frames rendered
    uint64_t render_errors;  // manual render calls that did not succeed
    uint64_t input_short;    // callbacks where the tap delivered fewer frames than the speakers needed
    float in_peak;           // max |sample| of the captured system audio since the last read
    float out_peak;          // max |sample| we sent to the speakers since the last read
    int32_t last_error;      // last failing render status / OSStatus
} TBStats;

@interface TBBridge : NSObject {
@public
    AudioDeviceID device;
    AudioDeviceIOProcID proc;
    AVAudioEngine *engine;
    AVAudioEngineManualRenderingBlock render;
    AVAudioPCMBuffer *inBuf, *outBuf;
    AudioBufferList *inABL, *outABL;
    float *inCh[TB_MAX_CH], *outCh[TB_MAX_CH];
    UInt32 channels, maxFrames;
    _Atomic uint64_t callbacks, frames, renderErrors, inputShort;
    _Atomic uint32_t inPeak, outPeak;  // float bits: non-negative floats order like unsigned ints
    _Atomic int32_t lastError;
    _Atomic float streamGain[TB_MAX_STREAMS];  // Volume Mixer: gain per input stream (tap)
    _Atomic float outGain[TB_MAX_CH];          // Balance / software volume: gain per output channel
    _Atomic float width;                       // Stereo Width: 0 = mono, 1 = as is, 2 = extra wide
    float ring[TB_RING];                       // recent output, mono, for the analyzer
    _Atomic uint64_t ringPos;
}
@end

@implementation TBBridge
@end

static inline void peak_max(_Atomic uint32_t *slot, float p) {
    uint32_t bits;
    memcpy(&bits, &p, sizeof bits);
    uint32_t cur = atomic_load_explicit(slot, memory_order_relaxed);
    while (bits > cur &&
           !atomic_compare_exchange_weak_explicit(slot, &cur, bits, memory_order_relaxed, memory_order_relaxed)) {
    }
}

static inline float peak_take(_Atomic uint32_t *slot) {
    uint32_t bits = atomic_exchange_explicit(slot, 0, memory_order_relaxed);
    float p;
    memcpy(&p, &bits, sizeof p);
    return p;
}

static UInt32 frame_count(const AudioBufferList *abl) {
    if (!abl) return 0;
    for (UInt32 b = 0; b < abl->mNumberBuffers; b++) {
        const AudioBuffer *buf = &abl->mBuffers[b];
        if (buf->mNumberChannels && buf->mData) return buf->mDataByteSize / (buf->mNumberChannels * sizeof(float));
    }
    return 0;
}

// HAL input streams (one AudioBuffer per tap, interleaved) -> engine channels (one array each).
// Every stream is mixed in with its own gain (Volume Mixer); a mono stream feeds all channels.
// Returns the peak of the mix.
static float gather(TBBridge *s, const AudioBufferList *abl, UInt32 off, UInt32 n) {
    for (UInt32 c = 0; c < s->channels; c++) memset(s->inCh[c], 0, n * sizeof(float));
    for (UInt32 b = 0; abl && b < abl->mNumberBuffers && b < TB_MAX_STREAMS; b++) {
        const AudioBuffer *buf = &abl->mBuffers[b];
        UInt32 nch = buf->mNumberChannels;
        if (!nch || !buf->mData || (off + n) * nch * sizeof(float) > buf->mDataByteSize) continue;
        float g = atomic_load_explicit(&s->streamGain[b], memory_order_relaxed);
        if (g == 0.f) continue;
        const float *src = (const float *)buf->mData;
        for (UInt32 c = 0; c < s->channels; c++) {
            UInt32 k = nch == 1 ? 0 : c;
            if (k >= nch) continue;
            float *d = s->inCh[c];
            for (UInt32 i = 0; i < n; i++) d[i] += g * src[(off + i) * nch + k];
        }
    }
    float peak = 0.f;
    for (UInt32 c = 0; c < s->channels; c++)
        for (UInt32 i = 0; i < n; i++) {
            float v = fabsf(s->inCh[c][i]);
            if (v > peak) peak = v;
        }
    return peak;
}

// Engine output (one buffer per channel) -> HAL buffers, times the per-channel output gain
// (Balance). Extra device channels get silence. Also feeds the analyzer ring. Returns the peak.
static float scatter(TBBridge *st, AudioBufferList *abl, UInt32 off, UInt32 n, const AudioBufferList *src) {
    UInt32 c = 0;
    float peak = 0.f;
    for (UInt32 b = 0; abl && b < abl->mNumberBuffers; b++) {
        AudioBuffer *buf = &abl->mBuffers[b];
        UInt32 nch = buf->mNumberChannels;
        if (!nch || !buf->mData) continue;
        if ((off + n) * nch * sizeof(float) > buf->mDataByteSize) { c += nch; continue; }
        float *dst = (float *)buf->mData;
        for (UInt32 k = 0; k < nch; k++, c++) {
            const float *s = c < src->mNumberBuffers ? (const float *)src->mBuffers[c].mData : NULL;
            float g = c < TB_MAX_CH ? atomic_load_explicit(&st->outGain[c], memory_order_relaxed) : 0.f;
            for (UInt32 i = 0; i < n; i++) {
                float v = s ? s[i] * g : 0.f;
                dst[(off + i) * nch + k] = v;
                v = fabsf(v);
                if (v > peak) peak = v;
            }
        }
    }
    // analyzer: mono mix of what the speakers get
    uint64_t pos = atomic_load_explicit(&st->ringPos, memory_order_relaxed);
    UInt32 chans = src->mNumberBuffers < st->channels ? src->mNumberBuffers : st->channels;
    for (UInt32 i = 0; i < n; i++) {
        float m = 0.f;
        for (UInt32 ch = 0; ch < chans; ch++)
            m += ((const float *)src->mBuffers[ch].mData)[i] * atomic_load_explicit(&st->outGain[ch], memory_order_relaxed);
        st->ring[(pos + i) & (TB_RING - 1)] = chans ? m / chans : 0.f;
    }
    atomic_store_explicit(&st->ringPos, pos + n, memory_order_release);
    return peak;
}

// Runs on the real-time thread: no locks, no allocation, no Objective-C messaging.
static void tb_io(TBBridge *s, const AudioBufferList *inData, AudioBufferList *outData) {
    UInt32 total = frame_count(outData);
    UInt32 inFrames = frame_count(inData);
    atomic_fetch_add_explicit(&s->callbacks, 1, memory_order_relaxed);
    if (inFrames < total) atomic_fetch_add_explicit(&s->inputShort, 1, memory_order_relaxed);
    float pin = 0.f, pout = 0.f;
    for (UInt32 off = 0; off < total;) {
        UInt32 n = total - off < s->maxFrames ? total - off : s->maxFrames;
        UInt32 nin = inFrames > off ? (inFrames - off < n ? inFrames - off : n) : 0;
        float p = gather(s, nin == n ? inData : NULL, off, n);
        // Stereo Width (mid/side), before the effects so the limiter at the end still catches peaks
        float w = atomic_load_explicit(&s->width, memory_order_relaxed);
        if (s->channels == 2 && w != 1.f) {
            float *l = s->inCh[0], *r = s->inCh[1];
            for (UInt32 i = 0; i < n; i++) {
                float mid = 0.5f * (l[i] + r[i]), side = 0.5f * (l[i] - r[i]) * w;
                l[i] = mid + side;
                r[i] = mid - side;
            }
        }
        if (p > pin) pin = p;

        for (UInt32 c = 0; c < s->outABL->mNumberBuffers; c++) {
            s->outABL->mBuffers[c].mData = s->outCh[c];
            s->outABL->mBuffers[c].mDataByteSize = n * sizeof(float);
        }
        OSStatus err = noErr;
        AVAudioEngineManualRenderingStatus r = s->render(n, s->outABL, &err);
        if (r != AVAudioEngineManualRenderingStatusSuccess) {
            atomic_fetch_add_explicit(&s->renderErrors, 1, memory_order_relaxed);
            atomic_store_explicit(&s->lastError, err ? (int32_t)err : (int32_t)r, memory_order_relaxed);
            for (UInt32 c = 0; c < s->outABL->mNumberBuffers; c++) {
                s->outABL->mBuffers[c].mData = s->outCh[c];
                memset(s->outCh[c], 0, n * sizeof(float));
            }
        }
        p = scatter(s, outData, off, n, s->outABL);
        if (p > pout) pout = p;
        off += n;
    }
    atomic_fetch_add_explicit(&s->frames, total, memory_order_relaxed);
    peak_max(&s->inPeak, pin);
    peak_max(&s->outPeak, pout);
}

static int32_t check_float_streams(AudioDeviceID dev) {
    AudioObjectPropertyScope scopes[2] = {kAudioObjectPropertyScopeInput, kAudioObjectPropertyScopeOutput};
    for (int i = 0; i < 2; i++) {
        AudioObjectPropertyAddress a = {kAudioDevicePropertyStreams, scopes[i], kAudioObjectPropertyElementMain};
        UInt32 size = 0;
        if (AudioObjectGetPropertyDataSize(dev, &a, 0, NULL, &size) != noErr || size == 0) continue;
        UInt32 count = size / sizeof(AudioStreamID);
        AudioStreamID ids[32];
        if (count > 32) count = 32;
        size = count * sizeof(AudioStreamID);
        if (AudioObjectGetPropertyData(dev, &a, 0, NULL, &size, ids) != noErr) continue;
        for (UInt32 k = 0; k < size / sizeof(AudioStreamID); k++) {
            AudioStreamBasicDescription f;
            UInt32 fs = sizeof f;
            AudioObjectPropertyAddress fa = {kAudioStreamPropertyVirtualFormat, kAudioObjectPropertyScopeGlobal,
                                             kAudioObjectPropertyElementMain};
            if (AudioObjectGetPropertyData(ids[k], &fa, 0, NULL, &fs, &f) != noErr) return TB_ERR_STREAM_FORMAT;
            if (f.mFormatID != kAudioFormatLinearPCM || !(f.mFormatFlags & kAudioFormatFlagIsFloat) ||
                f.mBitsPerChannel != 32)
                return TB_ERR_STREAM_FORMAT;
        }
    }
    return TB_OK;
}

// ---- public C API (called from Python with ctypes) ----

// engine_ptr: an AVAudioEngine already in manual rendering REALTIME mode, not yet started.
// Installs the input block that feeds the engine's input node with the tap audio.
void *tb_new(void *engine_ptr, uint32_t device, int32_t *error) {
    @autoreleasepool {
        AVAudioEngine *engine = (__bridge AVAudioEngine *)engine_ptr;
        if (!engine.isInManualRenderingMode || engine.manualRenderingMode != AVAudioEngineManualRenderingModeRealtime) {
            *error = TB_ERR_ENGINE_MODE;
            return NULL;
        }
        AVAudioFormat *fmt = engine.manualRenderingFormat;
        if (fmt.channelCount == 0 || fmt.channelCount > TB_MAX_CH || fmt.commonFormat != AVAudioPCMFormatFloat32 ||
            fmt.isInterleaved) {
            *error = TB_ERR_FORMAT;
            return NULL;
        }
        TBBridge *b = [TBBridge new];
        for (int i = 0; i < TB_MAX_STREAMS; i++) atomic_init(&b->streamGain[i], 1.f);
        for (int i = 0; i < TB_MAX_CH; i++) atomic_init(&b->outGain[i], 1.f);
        atomic_init(&b->width, 1.f);
        b->engine = engine;
        b->device = device;
        b->channels = fmt.channelCount;
        b->maxFrames = engine.manualRenderingMaximumFrameCount;
        b->inBuf = [[AVAudioPCMBuffer alloc] initWithPCMFormat:fmt frameCapacity:b->maxFrames];
        b->outBuf = [[AVAudioPCMBuffer alloc] initWithPCMFormat:fmt frameCapacity:b->maxFrames];
        b->inABL = b->inBuf.mutableAudioBufferList;
        b->outABL = b->outBuf.mutableAudioBufferList;
        for (UInt32 c = 0; c < b->channels; c++) {
            b->inCh[c] = b->inBuf.floatChannelData[c];
            b->outCh[c] = b->outBuf.floatChannelData[c];
        }
        // Only our IOProc calls render(), and render() is what calls this block, so an unretained
        // pointer is safe: tb_free() stops the IOProc before releasing the bridge.
        __unsafe_unretained TBBridge *s = b;
        BOOL ok = [engine.inputNode setManualRenderingInputPCMFormat:fmt
                                                          inputBlock:^const AudioBufferList *(AVAudioFrameCount n) {
                                                              if (n > s->maxFrames) n = s->maxFrames;
                                                              for (UInt32 c = 0; c < s->inABL->mNumberBuffers; c++) {
                                                                  s->inABL->mBuffers[c].mData = s->inCh[c];
                                                                  s->inABL->mBuffers[c].mDataByteSize =
                                                                      n * sizeof(float);
                                                              }
                                                              return s->inABL;
                                                          }];
        if (!ok) {
            *error = TB_ERR_INPUT_BLOCK;
            return NULL;
        }
        b->render = engine.manualRenderingBlock;
        *error = TB_OK;
        return (void *)CFBridgingRetain(b);
    }
}

// Call after the engine has started. Starts audio flowing: tap -> engine -> speakers.
int32_t tb_start(void *h) {
    TBBridge *b = (__bridge TBBridge *)h;
    if (b->proc) return TB_ERR_STATE;
    int32_t fe = check_float_streams(b->device);
    if (fe) return fe;
    __unsafe_unretained TBBridge *s = b;
    OSStatus st = AudioDeviceCreateIOProcIDWithBlock(
        &b->proc, b->device, NULL,
        ^(const AudioTimeStamp *now, const AudioBufferList *inData, const AudioTimeStamp *inTime,
          AudioBufferList *outData, const AudioTimeStamp *outTime) {
            tb_io(s, inData, outData);
        });
    if (st != noErr) {
        b->proc = NULL;
        return st;
    }
    st = AudioDeviceStart(b->device, b->proc);
    if (st != noErr) {
        AudioDeviceDestroyIOProcID(b->device, b->proc);
        b->proc = NULL;
        return st;
    }
    return TB_OK;
}

// Stops the IOProc. When this returns, the real-time callback is no longer running.
void tb_stop(void *h) {
    TBBridge *b = (__bridge TBBridge *)h;
    if (!b->proc) return;
    AudioDeviceStop(b->device, b->proc);
    AudioDeviceDestroyIOProcID(b->device, b->proc);
    b->proc = NULL;
}

// Counters since start; the two peaks reset on every read.
void tb_stats(void *h, TBStats *out) {
    TBBridge *b = (__bridge TBBridge *)h;
    out->callbacks = atomic_load_explicit(&b->callbacks, memory_order_relaxed);
    out->frames = atomic_load_explicit(&b->frames, memory_order_relaxed);
    out->render_errors = atomic_load_explicit(&b->renderErrors, memory_order_relaxed);
    out->input_short = atomic_load_explicit(&b->inputShort, memory_order_relaxed);
    out->in_peak = peak_take(&b->inPeak);
    out->out_peak = peak_take(&b->outPeak);
    out->last_error = atomic_load_explicit(&b->lastError, memory_order_relaxed);
}

// Gain of input stream `index`: Volume Mixer taps, 0 for the output device's own inputs (src/live.py).
void tb_set_stream_gain(void *h, uint32_t index, float gain) {
    TBBridge *b = (__bridge TBBridge *)h;
    if (index < TB_MAX_STREAMS) atomic_store_explicit(&b->streamGain[index], gain, memory_order_relaxed);
}

// Balance / software volume: gain of output channel `index` (0 = left, 1 = right).
void tb_set_output_gain(void *h, uint32_t index, float gain) {
    TBBridge *b = (__bridge TBBridge *)h;
    if (index < TB_MAX_CH) atomic_store_explicit(&b->outGain[index], gain, memory_order_relaxed);
}

// Stereo Width: 0 = mono, 1 = unchanged, 2 = side signal doubled.
void tb_set_width(void *h, float width) {
    TBBridge *b = (__bridge TBBridge *)h;
    atomic_store_explicit(&b->width, width, memory_order_relaxed);
}

// Copies the most recent `n` output samples (mono, oldest first) into dst. Returns how many.
// Not real-time critical: a sample being overwritten while we copy only blurs one analyzer frame.
uint32_t tb_read_recent(void *h, float *dst, uint32_t n) {
    TBBridge *b = (__bridge TBBridge *)h;
    uint64_t pos = atomic_load_explicit(&b->ringPos, memory_order_acquire);
    if (n > TB_RING) n = TB_RING;
    if (n > pos) n = (uint32_t)pos;
    for (uint32_t i = 0; i < n; i++) dst[i] = b->ring[(pos - n + i) & (TB_RING - 1)];
    return n;
}

void tb_free(void *h) {
    if (!h) return;
    tb_stop(h);
    CFBridgingRelease(h);
}
