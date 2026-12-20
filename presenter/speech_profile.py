"""Validated, non-secret options for single-reader Qwen segmentation."""
import math


QWEN_VAD_MODEL = 'qwen-audio-3.1-asr-flash-streaming'
DEFAULT_SPEECH_PROFILE = {'distance':'near', 'environment':'quiet',
                          'silence_ms':800, 'threshold':'preset'}


def speech_profile(raw=None):
    raw = DEFAULT_SPEECH_PROFILE if raw is None else raw
    if not isinstance(raw, dict) or set(raw)-set(DEFAULT_SPEECH_PROFILE):
        raise ValueError('Invalid speech profile')
    profile = {**DEFAULT_SPEECH_PROFILE, **raw}
    if profile['distance'] not in ('near','far') or profile['environment'] not in ('quiet','noisy'):
        raise ValueError('Invalid speech environment')
    silence = profile['silence_ms']
    if type(silence) is not int or not 200 <= silence <= 6000:
        raise ValueError('Sentence silence must be an integer between 200 and 6000 ms')
    threshold = profile['threshold']
    if threshold not in ('preset','default'):
        if type(threshold) not in (float,int) or not math.isfinite(threshold) or not -1 <= threshold <= 1:
            raise ValueError('Noise threshold must be preset, default, or a number between -1 and 1')
    return profile


def vad_options(profile, provider='qwen'):
    owner = profile.get('vadOwner','client')
    if owner not in ('client','provider'):
        raise ValueError('Invalid VAD owner')
    value = speech_profile(profile.get('speechProfile'))
    idle = profile.get('idleSleepSeconds',45)
    if type(idle) is not int or not 15 <= idle <= 300:
        raise ValueError('Idle sleep must be an integer between 15 and 300 seconds')
    if owner=='provider' and (provider!='qwen' or profile.get('mode')!='stream' or profile.get('model')!=QWEN_VAD_MODEL):
        raise ValueError('Provider VAD requires Qwen 3.1 streaming ASR')
    return {'vadOwner':owner, 'speechProfile':value, 'idleSleepSeconds':idle}


def vad_parameters(profile):
    value = speech_profile(profile)
    result = {'vad_model':'near_meeting_16k' if value['distance']=='near' else 'far_field_meeting_16k',
              'max_sentence_silence':value['silence_ms'], 'multi_threshold_mode_enabled':False}
    threshold = value['threshold']
    if threshold=='preset':
        threshold = 'default' if value['environment']=='quiet' else 0.0
    if threshold!='default':
        result['speech_noise_threshold'] = float(threshold)
    return result
