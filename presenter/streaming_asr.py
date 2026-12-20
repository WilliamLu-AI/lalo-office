"""Standalone adapter for the same duplex protocol used by Unmute captions."""
import asyncio
import json
import uuid
from async_timeout import timeout
from websockets.asyncio.client import connect
from .providers import ProviderError
from .speech_profile import QWEN_VAD_MODEL, vad_parameters


class StreamingASR:
    def __init__(self, settings, on_partial):
        self.settings = settings
        self.on_partial = on_partial
        self.queue = asyncio.Queue(maxsize=1600)
        self.task = None
        self.finished = False

    def start(self, frames):
        for frame in frames:
            self.feed(frame)
        self.task = asyncio.create_task(self.run())

    def feed(self, frame):
        if not self.finished:
            self.queue.put_nowait(frame)

    async def finish(self):
        self.finished = True
        self.queue.put_nowait(None)
        async with timeout(12):
            return await self.task

    async def close(self):
        self.finished = True
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def run(self):
        settings = self.settings
        task_id = str(uuid.uuid4())
        key = settings.get('STREAMING_ASR_API_KEY') or settings.get('OMNI_API_KEY')
        url = settings.get('STREAMING_ASR_URL') or 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'
        model = settings.get('STREAMING_ASR_MODEL') or 'qwen-audio-3.0-asr-flash-streaming'
        languages = (settings.get('STREAMING_ASR_LANGUAGES') or 'zh,en').split(',')
        if not key:
            raise ProviderError('ASR credential is not configured')
        async with timeout(45):
            async with connect(url, additional_headers={'Authorization': 'Bearer ' + key},
                               open_timeout=5, close_timeout=2, max_size=1024 * 1024) as ws:
                await ws.send(json.dumps({'header': {'action': 'run-task', 'task_id': task_id, 'streaming': 'duplex'},
                    'payload': {'task_group': 'audio', 'task': 'asr', 'function': 'recognition',
                        'model': model, 'input': {}, 'parameters': {'format': 'pcm', 'sample_rate': 16000,
                        'semantic_punctuation_enabled': False, 'heartbeat': True,
                        'language_hints': [s.strip() for s in languages if s.strip()][:4]}}}))
                async with timeout(8):
                    event = json.loads(await ws.recv())
                if event.get('header', {}).get('event') != 'task-started':
                    raise ProviderError('Streaming ASR start failed')

                async def transmit():
                    while True:
                        frame = await self.queue.get()
                        if frame is None:
                            await ws.send(json.dumps({'header': {'action': 'finish-task', 'task_id': task_id,
                                'streaming': 'duplex'}, 'payload': {'input': {}}}))
                            return
                        await ws.send(frame)

                sender = asyncio.create_task(transmit())
                sentences = {}
                try:
                    async for raw in ws:
                        if sender.done() and sender.exception():
                            raise ProviderError('Streaming ASR send failed')
                        event = json.loads(raw)
                        header = event.get('header', {})
                        if header.get('task_id') != task_id:
                            continue
                        kind = header.get('event')
                        if kind == 'task-failed':
                            raise ProviderError('Streaming ASR task failed')
                        if kind == 'task-finished':
                            return ''.join(sentences[k] for k in sorted(sentences)).strip()
                        sentence = event.get('payload', {}).get('output', {}).get('sentence', {})
                        if kind == 'result-generated' and not sentence.get('heartbeat'):
                            index, text = sentence.get('sentence_id'), sentence.get('text')
                            if isinstance(index, int) and isinstance(text, str):
                                sentences[index] = text
                                await self.on_partial(''.join(sentences[k] for k in sorted(sentences)))
                    raise ProviderError('Streaming ASR disconnected')
                finally:
                    sender.cancel()
                    await asyncio.gather(sender, return_exceptions=True)


class ContinuousASR:
    """One Qwen task, with independent exact-once sentence final callbacks."""
    def __init__(self, settings, profile, on_partial, on_final, on_error=None):
        self.settings, self.profile = settings, profile
        self.on_partial, self.on_final, self.on_error = on_partial, on_final, on_error
        self.queue = asyncio.Queue(maxsize=600)
        self.task = None
        self.ready = None
        self.closing = False
        self.task_id = str(uuid.uuid4())
        self.final_count = 0
        self.finalized = set()
        self.highest = -1

    async def start(self, frames=()):
        if self.task is not None:
            raise RuntimeError('Recognition stream already started')
        self.ready = asyncio.get_running_loop().create_future()
        for frame in frames:
            self.feed(frame)
        self.task = asyncio.create_task(self.run())
        await asyncio.wait_for(asyncio.shield(self.ready), 10)

    def feed(self, frame):
        if len(frame)!=640:
            raise ValueError('Expected 20ms PCM16 mono audio at 16kHz')
        if not self.closing:
            try:
                self.queue.put_nowait(frame)
            except asyncio.QueueFull:
                raise ProviderError('Recognition audio queue is full', stage='asr', code='asr_backpressure') from None

    async def finish(self, drain_timeout=3):
        if self.closing or not self.task:
            return
        self.closing = True
        try:
            self.queue.put_nowait(None)
            await asyncio.wait_for(asyncio.shield(self.task), drain_timeout)
        except (asyncio.TimeoutError, asyncio.QueueFull):
            pass
        finally:
            await self.close()

    async def close(self):
        self.closing = True
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.ready:
            if not self.ready.done():
                self.ready.cancel()
            elif not self.ready.cancelled():
                self.ready.exception()

    async def run(self):
        workers = []
        try:
            key = self.settings.get('STREAMING_ASR_API_KEY') or self.settings.get('OMNI_API_KEY')
            model = self.settings.get('STREAMING_ASR_MODEL')
            if not key or model!=QWEN_VAD_MODEL:
                raise ProviderError('Provider VAD requires configured Qwen 3.1 streaming ASR', stage='asr', code='configuration')
            url = self.settings.get('STREAMING_ASR_URL') or 'wss://dashscope.aliyuncs.com/api-ws/v1/inference'
            params = {'format':'pcm', 'sample_rate':16000, 'heartbeat':True,
                      'semantic_punctuation_enabled':False, **vad_parameters(self.profile)}
            languages = self.settings.get('STREAMING_ASR_LANGUAGES')
            if languages:
                params['language_hints'] = [v.strip() for v in languages.split(',') if v.strip()][:4]
            async with connect(url, additional_headers={'Authorization':'Bearer '+key},
                               open_timeout=5, close_timeout=2, max_size=1024*1024) as ws:
                await ws.send(json.dumps({'header':{'action':'run-task','task_id':self.task_id,'streaming':'duplex'},
                    'payload':{'task_group':'audio','task':'asr','function':'recognition',
                               'model':model,'input':{},'parameters':params}}))
                async with timeout(8):
                    event = json.loads(await ws.recv())
                if event.get('header',{}).get('event')!='task-started' or event['header'].get('task_id')!=self.task_id:
                    raise ProviderError('Recognition handshake failed', stage='asr', code='asr_handshake')
                self.ready.set_result(True)
                sender = asyncio.create_task(self.transmit(ws))
                receiver = asyncio.create_task(self.receive(ws))
                workers = [sender,receiver]
                done, _ = await asyncio.wait(workers, return_when=asyncio.FIRST_COMPLETED)
                for worker in done:
                    worker.result()
                if receiver not in done:
                    await receiver
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            code = getattr(exc,'code','asr_connection')
            status = getattr(getattr(exc,'response',None),'status_code',None)
            if type(status) is int:
                code = 'asr_http_'+str(status)
            safe = ProviderError('实时识别连接或响应失败，请检查实时地址、模型权限、凭据与网络。', stage='asr', code=code)
            safe.__cause__ = exc
            if self.ready and not self.ready.done():
                self.ready.set_exception(safe)
            elif not self.closing and self.on_error:
                await self.on_error(safe)
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    async def transmit(self, ws):
        while True:
            frame = await self.queue.get()
            if frame is None:
                await ws.send(json.dumps({'header':{'action':'finish-task','task_id':self.task_id,'streaming':'duplex'},
                                          'payload':{'input':{}}}))
                return
            await ws.send(frame)

    async def receive(self, ws):
        async for raw in ws:
            event = json.loads(raw)
            header = event.get('header',{})
            if header.get('task_id')!=self.task_id:
                continue
            kind = header.get('event')
            if kind=='task-failed':
                raise ProviderError('Recognition task failed', code='asr_task_failed')
            if kind=='task-finished':
                if not self.closing:
                    raise ProviderError('Recognition task ended unexpectedly', code='asr_stream_ended')
                return
            if kind!='result-generated':
                continue
            sentence = event.get('payload',{}).get('output',{}).get('sentence',{})
            index, text = sentence.get('sentence_id'), sentence.get('text')
            if sentence.get('heartbeat') or type(index) is not int or not isinstance(text,str) or not text.strip():
                continue
            if index<self.highest or index in self.finalized:
                continue
            self.highest = index
            text = text.strip()[:4000]
            key = self.task_id+'-s'+str(index)
            if sentence.get('sentence_end') is True:
                self.finalized.add(index)
                self.final_count += 1
                await self.on_final(text,key)
            else:
                await self.on_partial(text,key)
        raise ProviderError('Recognition stream disconnected', code='asr_connection')
