"""Single-reader recognition lifecycle; independent of LLM and playback backends."""
import asyncio
import time
from collections import deque

from .audio import Segmenter
from .speech_profile import vad_parameters
from .streaming_asr import ContinuousASR


class ProviderVad:
    ROTATE_SECONDS = 20*60
    MAX_STREAM_SECONDS = 25*60
    ROTATE_SENTENCES = 200

    def __init__(self, settings, options, *, on_partial, on_final, on_start,
                 on_state, on_fallback, can_retry=lambda:True, on_quiet=None):
        self.settings = settings
        self.options = options
        self.on_partial, self.on_final, self.on_start = on_partial, on_final, on_start
        self.on_state, self.on_fallback = on_state, on_fallback
        self.can_retry, self.on_quiet = can_retry, on_quiet
        self.stream = None
        self.job = self.watcher = None
        self.closed = self.sleeping = self.failed = self.switching = False
        self.pre = deque(maxlen=30)
        self.pending = deque()
        self.recovery = deque(maxlen=1500)
        self.detector = Segmenter()
        self.generation = 0
        self.last_activity = self.last_voice = self.started = time.monotonic()
        self.last_frame_at = self.started
        self.retry_at = 0
        self.failures = 0
        self.partial_text = ''
        self.awaiting_voice = False

    async def start(self):
        self.watcher = asyncio.create_task(self.watch())
        self.schedule()

    async def state(self, state, **fields):
        effective = self.stream.profile if state=='online' and self.stream else self.options['speechProfile']
        await self.on_state(state=state, vadOwner='provider' if state in ('online','sleeping') else 'client',
            generation=self.generation, speechProfile=effective,
            idleSleepSeconds=self.options['idleSleepSeconds'], **fields)

    def schedule(self, *, replace=False):
        if self.closed or (self.job and not self.job.done()):
            return
        self.switching = replace
        self.job = asyncio.create_task(self.replace() if replace else self.open())

    async def open(self):
        if self.closed:
            return
        self.sleeping = self.failed = False
        self.generation += 1
        generation = self.generation
        await self.state('starting')

        async def partial(text,key):
            if self.closed or generation!=self.generation:
                return
            self.last_activity = time.monotonic()
            self.partial_text = text
            await self.on_partial(text,key)

        async def final(text,key):
            if self.closed or generation!=self.generation:
                return
            self.last_activity = time.monotonic()
            self.partial_text = ''
            self.awaiting_voice = False
            self.recovery.clear()
            self.detector = Segmenter()
            await self.on_final(text,key)

        async def failed(error):
            if generation==self.generation:
                await self.failure(error)

        stream = ContinuousASR(self.settings,self.options['speechProfile'],partial,final,failed)
        self.stream = stream
        frames = list(self.pending)
        self.pending.clear()
        self.switching = False
        try:
            await stream.start(frames)
            if self.closed or self.stream is not stream:
                await stream.close()
                return
            self.started = self.last_activity = time.monotonic()
            self.failures = 0
            await self.state('online', vadParameters=vad_parameters(stream.profile))
        except asyncio.CancelledError:
            await stream.close()
            raise
        except Exception as exc:
            await self.failure(exc)

    async def failure(self, error):
        if self.closed or self.failed:
            return
        self.failed = True
        self.switching = False
        self.generation += 1
        old, self.stream = self.stream, None
        self.failures += 1
        code = getattr(error,'code','asr_connection')
        permanent = code in ('configuration','asr_http_401','asr_http_403')
        self.retry_at = float('inf') if permanent else time.monotonic()+min(120,30*self.failures)
        if old:
            await old.close()
        frames = list(self.recovery)
        self.recovery.clear()
        self.pending.clear()
        self.partial_text = ''
        await self.state('fallback',code=code)
        await self.on_fallback(frames)

    async def feed(self, frame):
        if self.closed:
            return False
        now = time.monotonic()
        if now-self.last_frame_at>.65:
            self.pre.clear()
        self.last_frame_at = now
        self.pre.append(frame)
        action = self.detector.feed(frame)
        if self.detector.contains_speech:
            self.last_voice = self.last_activity = now
        if action in ('endpoint','limit'):
            self.detector = Segmenter()
        if self.failed:
            return False
        self.recovery.append(frame)
        if action=='start':
            self.awaiting_voice = True
            await self.on_start()
        if self.sleeping:
            if self.detector.contains_speech or action=='start':
                self.pending.extend(self.pre)
                self.sleeping = False
                self.schedule()
            return True
        if self.switching or self.stream is None:
            if len(self.pending)>=600:
                from .contracts import ProviderError
                await self.failure(ProviderError('Recognition queue full',code='asr_backpressure'))
            else:
                self.pending.append(frame)
            return True
        try:
            self.stream.feed(frame)
        except Exception as exc:
            await self.failure(exc)
        return True

    async def reconfigure(self, options):
        if options==self.options:
            return
        self.options = options
        self.schedule(replace=True)

    async def replace(self):
        await self.state('reconnecting')
        old = self.stream
        if old:
            # Drain an in-flight final before replacing its generation.
            await old.finish()
        if self.closed:
            return
        if self.partial_text:
            from .contracts import ProviderError
            await self.failure(ProviderError('No final received before ASR switch',code='asr_final_timeout'))
            return
        self.stream = None
        await self.open()

    async def discard_pending(self):
        """Explicit user interruption discards the unfinished ASR sentence."""
        if not self.partial_text and not self.awaiting_voice:
            return
        self.generation += 1
        self.switching = True
        old, self.stream = self.stream, None
        if self.job and not self.job.done():
            self.job.cancel()
            await asyncio.gather(self.job,return_exceptions=True)
        self.job = None
        if old:
            await old.close()
        self.partial_text = ''
        self.recovery.clear()
        self.pending.clear()
        self.awaiting_voice = False
        self.schedule()

    async def tick(self):
        if self.closed:
            return
        now = time.monotonic()
        busy = self.job and not self.job.done()
        if self.failed:
            if now>=self.retry_at and now-self.last_voice>=1 and self.can_retry() and not busy:
                self.schedule()
            return
        if self.sleeping or busy or not self.stream:
            return
        if self.stream.profile!=self.options['speechProfile']:
            self.schedule(replace=True)
            return
        final_deadline = max(8,self.options['speechProfile']['silence_ms']/1000+5)
        if now-self.started>=self.MAX_STREAM_SECONDS or (self.partial_text and now-max(self.last_voice,self.last_activity)>final_deadline):
            self.schedule(replace=True)
            return
        if self.awaiting_voice and not self.partial_text and now-self.last_voice>self.options['speechProfile']['silence_ms']/1000+2:
            self.awaiting_voice = False
            if self.on_quiet:
                await self.on_quiet()
        if not self.partial_text and now-self.last_activity>=self.options['idleSleepSeconds']:
            old, self.stream = self.stream, None
            self.generation += 1
            self.sleeping = True
            self.recovery.clear()
            await old.close()
            await self.state('sleeping')
        elif (now-self.started>=self.ROTATE_SECONDS or self.stream.final_count>=self.ROTATE_SENTENCES) and not self.partial_text and now-self.last_voice>=1:
            self.schedule(replace=True)

    async def watch(self):
        while True:
            await asyncio.sleep(.25)
            await self.tick()

    async def close(self):
        self.closed = True
        self.generation += 1
        current = asyncio.current_task()
        tasks = [t for t in (self.job,self.watcher) if t and t is not current]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        if self.stream:
            await self.stream.close()
            self.stream = None
        self.pending.clear()
        self.pre.clear()
        self.recovery.clear()
