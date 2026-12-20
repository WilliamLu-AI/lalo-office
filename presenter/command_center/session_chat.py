"""One direct conversation per connection, with independent capture, ASR and reply tasks."""
from __future__ import annotations

import asyncio
import re
import subprocess
import time
from contextvars import ContextVar
from uuid import uuid4

from ..speech_input import SpeechInput
from .adapters import WriterBusy
from .native_queue import enqueue


# Adapter callbacks belong to the dispatch task that created them.
chat_event = ContextVar('command_chat_event', default=None)


class ChatSpeechInput(SpeechInput):
    """Translate the reader's speech events into session chat events."""
    minimum_silence_ms = 2200

    def __init__(self, chat, recognize, tad, runtime_factory):
        self.chat = chat
        self.batch_recognize = recognize
        self.runtime_factory = runtime_factory
        self.tad = tad
        self.settings = {'STREAMING_ASR': 'off'}
        self.providers = self
        self.live = True
        self.response_status = ''
        self.speech_id = 0
        self.init_speech_input()

    async def start(self):
        self.live = True
        if self.runtime_factory:
            self.voice_providers = await self.runtime_factory()
            if self.voice_providers:
                self.providers = self.voice_providers
                await self.start_provider_vad({'vadOwner': 'provider', 'providerVadVersion': 1})

    async def transcribe(self, pcm):
        return (await self.batch_recognize(pcm))['text']

    def speech_output_active(self):
        return self.chat.playing or bool(self.chat.reply and not self.chat.reply.done())

    async def interrupt_for_speech(self, reason):
        await self.chat.send({'type': 'interrupt_playback'})

    async def speech_started(self, *, report_idle=False):
        self.speech_id += 1
        self.started_at = time.monotonic()
        await super().speech_started(report_idle=report_idle)
        if not self.holding:
            await self.chat.send({'type': 'speech_start', 'speechId': self.speech_id})

    async def send(self, kind, **data):
        if kind == 'playback_hold':
            await self.chat.send({'type': 'speech_start', 'speechId': self.speech_id})
        elif kind == 'transcript_partial':
            await self.chat.send({'type': kind, 'text': data['text']})
        elif kind == 'playback_resume':
            await self.chat.send({'type': 'continue_playback', 'speechId': self.speech_id})
        elif kind == 'status':
            await self.chat.send({'type': 'listen_status', 'text': data['message']})
        elif kind == 'endpoint':
            await self.chat.send({'type': 'listen_status', 'text': '已检测到停顿，正在识别'})
        elif kind == 'asr_state' and data.get('state') == 'fallback':
            await self.chat.send({'type': 'listen_status', 'text': '实时识别连接失败，正在用整句识别恢复'})
        elif kind == 'error':
            await self.chat.send({'type': 'listen_error', 'text': data['message'], 'speechId': self.speech_id})

    async def provider_no_transcript(self):
        await self.send('status', message='检测到了声音，实时识别还没有返回文字')

    async def handle_final_speech(self, text, *, from_provider=False):
        self.holding = False
        if not text.strip():
            await self.provider_no_transcript()
            return
        if self.speech_id <= self.chat.text_cutoff:
            return
        duration = time.monotonic() - self.started_at if hasattr(self, 'started_at') else None
        await self.chat.submit_spoken(text, speech_id=self.speech_id, duration=duration)

    async def close(self):
        self.live = False
        await self.close_speech_input()
        if self.voice_providers:
            await self.voice_providers.close()
        self.init_speech_input()
        self.providers = self


class SessionChat:
    def __init__(self, hub, soldier_id, recognize, send, *, tad=None, runtime_factory=None):
        self.hub = hub
        self.briefing_client = None
        self.soldier_id = soldier_id
        self.send = send
        self.speech = ChatSpeechInput(self, recognize, tad, runtime_factory)
        self.listening = self.mic_failed = False
        self.text_cutoff = -1
        self.turn_lock = asyncio.Lock()
        self.dispatch_lock = asyncio.Lock()
        self.tasks = {}
        self.reply = None
        self.paused = self.playing = False

    async def submit_spoken(self, text, *, speech_id=None, message_id=None, duration=None):
        spoken = text.strip().rstrip('。！？.!?')
        hub = self.hub
        if hasattr(hub, 'catch_up'):
            from .catch_up import handle_spoken
            if await handle_spoken(self, spoken):
                return
        if hasattr(hub, 'stop_execution'):
            soldiers = hub.store.list_soldiers()
            matches = [s for s in soldiers
                       if spoken in (f'让{s.name}停下来', f'停止{s.name}的任务')]
            if len(matches) > 1:
                await self.send({'type': 'listen_status', 'text': '有重名分身，请从侧栏选择对应任务。'})
                return
            if len(matches) == 1:
                await self.send({'type': 'native_stop', 'text': await hub.stop_execution(matches[0].id)})
                return
            addressed = [(s, m.group(1)) for s in soldiers
                         if (m := re.fullmatch(r'(?:让|给|@)?' + re.escape(s.name) + r'(?:那边|[，,：:\s]+)(.+)', spoken))]
            if len(addressed) > 1:
                await self.send({'type': 'listen_status', 'text': '有重名分身，请选择接收分身后再发送。'})
                return
            if len(addressed) == 1 and addressed[0][0].id != self.soldier_id:
                soldier, instruction = addressed[0]
                async def routed(event):
                    if event['type'] in ('user_text', 'receipt', 'queued', 'reply_error'):
                        await hub.notify_chat_updated(soldier.id)
                other = SessionChat(hub, soldier.id, None, routed)
                await other.submit(instruction, duration=duration, message_id=message_id)
                for task in other.tasks:
                    hub.retain_background_task(task)
                await self.send({'type': 'listen_status', 'text': '已转交给' + soldier.name})
                return
        if spoken == '停止当前任务':
            await self.stop_turn()
            return
        await self.submit(text.strip(), speech_id=speech_id, message_id=message_id, duration=duration)

    async def frame(self, pcm):
        if self.paused or self.mic_failed:
            return
        try:
            if not self.listening:
                await self.speech.start()
                self.listening = True
            await self.speech.audio(pcm)
        except Exception as error:
            await self.stop_microphone()
            self.mic_failed = True
            await self.send({'type': 'mic_error', 'text': '语音输入失败：' + (str(error) or type(error).__name__)})

    async def stop_microphone(self):
        await self.speech.close()
        self.listening = False
        self.playing = False

    async def stop_turn(self):
        task = self.reply
        message_id = self.tasks.get(task)
        queue = getattr(self.hub, 'native_queue', None)
        if queue and ((self.soldier_id, message_id) in queue.sending or
                      (not task or task.done()) and self.hub.store.native_pending(self.soldier_id)):
            await self.send({'type': 'native_stop', 'text': '这条消息由 Codex 原窗口处理，请在原窗口停止。'})
            return
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self.send({'type': 'turn_stopped', 'message_id': message_id})

    async def submit(self, text, speech_id=None, message_id=None, duration=None):
        # Claim each message once before placing it behind the active turn.
        async with self.turn_lock:
            if speech_id is not None and speech_id <= self.text_cutoff:
                return
            message_id = message_id or str(uuid4())
            store = self.hub.store
            if not store.claim_chat_message(self.soldier_id, message_id, text, voice=speech_id is not None or duration is not None, duration=duration):
                receipt = store.chat_delivery(self.soldier_id, message_id)
                await self.send({'type': 'receipt', **receipt})
                return
            if speech_id is None and (self.speech.segmenter.active or
                                      self.speech.provider_vad and self.speech.provider_vad.awaiting_voice or
                                      self.speech.recognition_task and not self.speech.recognition_task.done()):
                self.text_cutoff = self.speech.speech_id
            choice = re.fullmatch(r'(?:我选|选择|选)\s*([A-Ca-c1-9])(?:项)?[。.!！]?\s*', text.strip())
            if choice and hasattr(self.hub, 'resolve_inbox_item'):
                pending = [i for i in store.list_inbox(status='pending')
                           if i.soldier_id == self.soldier_id and i.kind == 'permission']
                if pending:
                    key = choice.group(1).upper()
                    if len(pending) == 1 and any(o['key'] == key for o in pending[0].options):
                        item = await self.hub.resolve_inbox_item(pending[0].id, option_key=key)
                        actual = item.decision.get('option', '')
                        result = f'已处理「{item.title}」，选择了 {actual}。'
                    else:
                        result = '请点击对应审批卡片上的选项。'
                    store.save_chat_reply(self.soldier_id, message_id, result, 'handled')
                    await self.send({'type': 'receipt', 'message_id': message_id, 'original': text, 'delivery': 'handled'})
                    await self.send({'type': 'decision_result', 'message_id': message_id, 'text': result})
                    await self.hub.notify_chat_updated(self.soldier_id)
                    return
            steer = getattr(self.hub, 'current_steering', lambda _: None)(self.soldier_id)
            if steer:
                try:
                    await steer(text)
                    result, delivery = '补充要求已送达当前运行中的任务。', 'handled'
                except (RuntimeError, OSError, asyncio.TimeoutError):
                    result, delivery = '未收到掌舵回执，请核对当前任务后再继续。', 'unconfirmed'
                store.save_chat_reply(self.soldier_id, message_id, result, delivery)
                await self.send({'type': 'receipt', 'message_id': message_id, 'original': text, 'delivery': delivery})
                await self.send({'type': 'decision_result', 'message_id': message_id, 'text': result})
                await self.hub.notify_chat_updated(self.soldier_id)
                return
            if self.paused and speech_id is not None:
                store.set_chat_delivery(self.soldier_id, message_id, 'not_sent')
                await self.send({'type': 'receipt', **store.chat_delivery(self.soldier_id, message_id)})
                return
            if sum(not task.done() for task in self.tasks) >= 4:
                store.set_chat_delivery(self.soldier_id, message_id, 'not_sent')
                await self.send({'type': 'receipt', **store.chat_delivery(self.soldier_id, message_id)})
                return
            await self.send({'type': 'user_text', 'text': text, 'speechId': speech_id, 'message_id': message_id,
                             'waiting': any(not task.done() for task in self.tasks)})
            task = asyncio.create_task(self._run_turn(text, message_id))
            self.tasks[task] = message_id
            task.add_done_callback(self.tasks.pop)

    async def _run_turn(self, text, message_id):
        async with self.dispatch_lock:
            if self.paused:
                self.hub.store.set_chat_delivery(self.soldier_id, message_id, 'not_sent')
                await self.send({'type': 'receipt', **self.hub.store.chat_delivery(self.soldier_id, message_id)})
                return
            self.reply = asyncio.current_task()
            await self._dispatch(text, message_id)

    async def _dispatch(self, text, message_id):
        async def notify(event):
            if event['type'] == 'turn_started':
                self.hub.store.set_chat_delivery(self.soldier_id, message_id, 'delivered')
            await self.send({**event, 'message_id': message_id})
        token = chat_event.set(notify)
        try:
            result = await self.hub.dispatch_task(self.soldier_id, text)
            if result.get('status') == 'completed':
                self.hub.store.save_chat_reply(self.soldier_id, message_id, result['summary'])
                self.paused = False
                await notify({'type': 'answer', 'text': result['summary']})
                if hasattr(self.hub, 'notify_chat_updated'):
                    await self.hub.notify_chat_updated(self.soldier_id)
            else:
                self.hub.store.set_chat_delivery(self.soldier_id, message_id, 'queued')
                await notify({'type': 'queued', 'text': '已投递到外部会话邮箱，等待对方领取。'})
        except WriterBusy as exc:
            if await self._queue_busy_turn(text, message_id, notify):
                return
            self.paused = True
            self.hub.store.set_chat_delivery(self.soldier_id, message_id, 'not_sent')
            await notify({'type': 'writer_busy', 'text': str(exc)})
        except asyncio.CancelledError:
            self.hub.store.set_chat_delivery(self.soldier_id, message_id, 'stopped')
            await notify({'type': 'receipt', 'original': text, 'delivery': 'stopped'})
            raise
        except Exception as exc:
            error_text = str(exc) or type(exc).__name__
            delivery = self.hub.store.chat_delivery(self.soldier_id, message_id)['delivery']
            state = 'failed' if delivery == 'delivered' else 'unconfirmed'
            self.hub.store.save_chat_reply(self.soldier_id, message_id, error_text, state)
            await notify({'type': 'reply_error', 'text': error_text, 'delivery': state})
            if hasattr(self.hub, 'notify_chat_updated'):
                await self.hub.notify_chat_updated(self.soldier_id)
        finally:
            chat_event.reset(token)
            if self.listening and not self.paused and hasattr(self.hub, 'prepare_voice_turn'):
                self.hub.prepare_voice_turn(self.soldier_id)

    async def _queue_busy_turn(self, text, message_id, notify):
        queue = getattr(self.hub, 'native_queue', None)
        store = self.hub.store
        soldier = store.get_soldier(self.soldier_id) if queue else None
        target = await queue.target(soldier) if soldier and soldier.active_in_scope else None
        if not target:
            return False
        binary, thread, path = target
        try:
            reserved = store.reserve_native(soldier.id, message_id, thread, text, path)
        except OSError:
            return False
        if not reserved:
            store.set_chat_delivery(soldier.id, message_id, 'not_sent')
            await notify({'type': 'reply_error', 'delivery': 'not_sent', 'text': '相同原文正在等待原窗口接收，本条已保留。'})
            return True
        key = soldier.id, message_id
        queue.sending.add(key)
        try:
            receipt = await asyncio.to_thread(enqueue, binary, thread, text)
        except OSError:
            store.finish_native(soldier.id, message_id, '无法启动 Codex，原文已保留。', 'not_sent')
            await notify({'type': 'reply_error', 'delivery': 'not_sent', 'text': '无法启动 Codex，原文已保留。'})
            return True
        except (RuntimeError, TimeoutError, subprocess.TimeoutExpired):
            await notify({'type': 'reply_error', 'delivery': 'unconfirmed',
                          'text': 'Codex 未确认入队，原文已保留。请先查看原窗口。'})
        else:
            store.acknowledge_native(soldier.id, message_id, receipt)
            await notify({'type': 'native_queued'})
        finally:
            queue.sending.discard(key)
        for entry in store.native_pending(soldier.id):
            queue.follow(entry)
        await self.hub.notify_chat_updated(soldier.id)
        return True

    async def detach(self):
        # The connection owns capture. Accepted turns belong to the hub until completion.
        async def offline(event):
            pass
        self.listening = False
        self.send = offline
        for task in self.tasks:
            self.hub.retain_background_task(task)
        await self.speech.close()

    async def close(self):
        await self.speech.close()
        tasks = list(self.tasks)
        for task in tasks:
            if task is not self.reply and not task.done():
                self.hub.store.set_chat_delivery(self.soldier_id, self.tasks[task], 'not_sent')
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
