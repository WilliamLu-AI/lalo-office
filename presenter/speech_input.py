"""Shared microphone input, streaming recognition, endpoint and barge-in lifecycle."""
import asyncio

from .audio import Segmenter
from .meeting_gate import SpeechGate
from .provider_vad import ProviderVad
from .providers import ProviderError
from .speech_profile import vad_options
from .streaming import is_backchannel
from .streaming_asr import StreamingASR


class SpeechInput:
    """The host handles final text and decides what interrupting playback means.

    A reader may cancel its explanation. A command chat stops its audio while
    its Codex task keeps running. Stream ownership and endpointing are shared.
    """
    # Hosts may allow a longer thinking pause before completing a spoken turn.
    minimum_silence_ms = 0

    def init_speech_input(self):
        self.segmenter = Segmenter()
        self.speech_gate = SpeechGate()
        self.provider_vad = self.voice_providers = None
        self.endpoint_task = self.recognition_task = self.asr = None
        self.provider_pending_text = self.latest_partial = self.pending_prefix = ''
        self.holding = False

    def record_speech_event(self, kind, **fields):
        pass

    async def close_speech_input(self):
        await self.stop_provider_vad()
        if self.endpoint_task:
            self.endpoint_task.cancel()
            await asyncio.gather(self.endpoint_task, return_exceptions=True)
        await self.stop_recognition()

    async def stop_recognition(self, preserve=False):
        if preserve:
            if self.recognition_task and not self.recognition_task.done() and self.latest_partial.strip():
                self.pending_prefix = (self.pending_prefix + ' ' + self.latest_partial.strip()).strip()[:4000]
                self.record_speech_event('recognition_segment_preserved', text=self.pending_prefix)
        else:
            self.pending_prefix = ''
        self.latest_partial = ''
        if self.recognition_task:
            self.recognition_task.cancel()
            await asyncio.gather(self.recognition_task, return_exceptions=True)
            self.recognition_task = None
        if self.asr:
            await self.asr.close()
            self.asr = None
        self.holding = False

    async def speech_started(self, *, report_idle=False):
        busy = self.speech_output_active()
        self.holding = busy and self.speech_gate.should_hold_on_speech_start()
        if self.holding:
            await self.send('playback_hold')
        elif report_idle and not busy:
            await self.send('status', message='正在聆听')

    async def partial(self, text):
        self.latest_partial = text
        await self.send('transcript_partial', text=text)
        active_output = self.holding if self.speech_gate.mode == 'open' else (
            self.holding or self.speech_output_active())
        if active_output and self.speech_gate.should_interrupt_on_partial(text, is_backchannel_fn=is_backchannel):
            self.holding = False
            await self.interrupt_for_speech('wake_word' if self.speech_gate.mode == 'wake_word' else 'speech_start')

    async def recognize(self, pcm, asr):
        try:
            try:
                text = await asr.finish() if asr else await self.providers.transcribe(pcm)
            except Exception as exc:
                if not asr or getattr(exc, 'code', '')=='configuration' or not getattr(self.providers,'can_fallback',True):
                    raise
                await self.send('status', message='流式识别暂不可用，正在用整句识别恢复')
                text = await self.providers.transcribe(pcm)
            text = (self.pending_prefix + ' ' + text).strip()
            self.pending_prefix = ''
            self.latest_partial = ''
            if self.holding and (not text.strip() or is_backchannel(text)):
                self.holding = False
                await self.send('backchannel', text=text)
                await self.send('playback_resume', message=self.response_status)
            elif text.strip():
                await self.handle_final_speech(text)
            else:
                if self.speech_gate.mode == 'wake_word' and not self.speech_gate.is_follow_up_active():
                    await self.send('status', message=f'旁听中（说“{self.speech_gate.primary_wake_word}”唤醒）')
                else:
                    await self.send('status', message='未识别到内容，继续聆听')
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.holding = False
            await self.send('playback_resume')
            await self.send('error', message=str(exc) if isinstance(exc,ProviderError) else '语音识别连接或响应异常，请在设置中测试 ASR 地址、模型和凭据',
                            stage='asr', code=getattr(exc,'code','recognition'))
        finally:
            if asr:
                await asr.close()

    async def finish_speech(self):
        pcm = self.segmenter.take()
        self.segmenter = Segmenter()
        asr, self.asr = self.asr, None
        self.recognition_task = asyncio.create_task(self.recognize(pcm, asr))

    async def stop_provider_vad(self):
        controller, self.provider_vad = self.provider_vad, None
        self.provider_pending_text = ''
        if controller:
            await controller.close()

    async def start_provider_vad(self, data):
        await self.stop_provider_vad()
        profile = self.voice_providers.profiles['asr'] if self.voice_providers else {}
        requested = data.get('vadOwner')=='provider' and data.get('providerVadVersion')==1
        if not requested or profile.get('vadOwner')!='provider':
            await self.send('asr_state',state='local',vadOwner='client')
            return
        options = vad_options(profile,profile.get('provider'))
        speech = options['speechProfile']
        speech['silence_ms'] = max(speech['silence_ms'], self.minimum_silence_ms)
        async def on_partial(text,key):
            self.record_speech_event('asr_partial',turnId=key,text=text)
            await self.partial(text)
        async def on_final(text,key):
            self.record_speech_event('asr_final',turnId=key,text=text)
            self.latest_partial = ''
            if self.speech_gate.mode == 'open' and is_backchannel(text) and (self.holding or self.speech_output_active()):
                await self.resume_hold(text)
                return
            await self.handle_final_speech(text, from_provider=True)
        async def on_state(**fields):
            await self.send('asr_state',**fields)
        async def on_fallback(frames):
            self.segmenter = Segmenter()
            self.latest_partial = ''
            self.pending_prefix = self.provider_pending_text
            for frame in frames:
                if self.live:
                    await self.local_audio(frame)
            if self.holding and not self.segmenter.active and not (self.recognition_task and not self.recognition_task.done()):
                await self.resume_hold('')
        async def on_quiet():
            if self.holding:
                await self.resume_hold('')
            else:
                await self.provider_no_transcript()
        self.provider_vad = ProviderVad(self.voice_providers.settings,options,
            on_partial=on_partial,on_final=on_final,on_start=self.speech_started,on_state=on_state,
            on_fallback=on_fallback,on_quiet=on_quiet,
            can_retry=lambda:not self.segmenter.active and not (self.recognition_task and not self.recognition_task.done()))
        await self.provider_vad.start()

    async def provider_no_transcript(self):
        pass

    async def resume_hold(self,text):
        self.holding = False
        await self.send('backchannel',text=text)
        await self.send('playback_resume',message=self.response_status)

    async def audio(self, frame):
        if self.provider_vad and await self.provider_vad.feed(frame):
            return
        await self.local_audio(frame)

    async def local_audio(self, frame):
        action = self.segmenter.feed(frame)
        if action == 'start':
            self.record_speech_event('speech_detected')
            await self.stop_recognition(preserve=True)
            await self.speech_started(report_idle=True)
            if self.voice_providers:
                self.asr = self.voice_providers.start_asr(self.partial, self.segmenter.frames)
            elif self.settings.get('STREAMING_ASR') != 'off':
                self.asr = StreamingASR(self.settings, self.partial)
                self.asr.start(self.segmenter.frames)
        else:
            if self.asr and self.segmenter.active:
                self.asr.feed(frame)
            if action == 'limit':
                await self.finish_speech()
            elif action == 'endpoint' and (not self.endpoint_task or self.endpoint_task.done()):
                self.endpoint_task = asyncio.create_task(self.endpoint())

    async def endpoint(self):
        segment = self.segmenter
        minimum_frames = max(35, (self.minimum_silence_ms + 19) // 20)
        if segment.silent < minimum_frames:
            return
        count = len(segment.frames)
        pcm = b''.join(segment.frames)
        try:
            probability = await asyncio.to_thread(self.tad.probability, pcm) if self.tad else 1.0
        except Exception:
            segment.take()
            await self.stop_recognition()
            await self.send('playback_resume')
            await self.send('error', message='话轮检测失败，请重试或检查本地模型')
            return
        # Speech may resume while the CPU model is running.
        if self.segmenter is not segment or not segment.active or len(segment.frames) < count or segment.silent < minimum_frames:
            return
        if probability >= .5 or segment.silent >= 125:
            await self.send('endpoint', probability=round(probability, 3), forced=probability < .5)
            await self.finish_speech()
