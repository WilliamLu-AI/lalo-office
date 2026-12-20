"""Opt-in Speech-to-Speech Realtime frontend (DashScope Qwen Audio 3.1 Realtime).

Runs alongside existing Lalo modes (`tiered`, `codex`, `cloud`, `claude`) without
replacing them: streams 16 kHz PCM directly to DashScope Realtime and pipes 24 kHz
PCM responses straight back to the browser while supporting `navigate_to_block`
document following.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from urllib.parse import urlencode

from websockets.asyncio.client import connect as ws_connect

DEFAULT_REALTIME_URL = 'wss://dashscope.aliyuncs.com/api-ws/v1/realtime'
DEFAULT_REALTIME_MODEL = 'qwen-audio-3.1-realtime-plus'
DEFAULT_REALTIME_VOICE = 'longanqian_v3.1'
REALTIME_INPUT_RATE = 16000
REALTIME_OUTPUT_RATE = 24000

_LOG = logging.getLogger('uvicorn.error')


def _event_id() -> str:
    return 'event_' + uuid.uuid4().hex


def build_realtime_instructions(
    blocks: list[dict],
    *,
    current_block_id: str | None = None,
    background: str = '',
    max_chars: int = 14000,
) -> str:
    lines = [
        '你是 Lalo 方案讲解助手（极速实时语音前台模式）。',
        '请用简洁、自然、像同事实时通话一样的中文口语回答读者围绕当前方案的问题，每次回答控制在 2～4 句，避免念代码符号或冗长列表。',
        '凡是回答涉及具体章节或段落，请立即调用工具 `navigate_to_block`（传入对应的 block_id）把阅读器高亮并滚动到对应位置，同时用语音讲解。',
        '不要编造文档中没有的事实；如果问题需要深度查代码或修改文件，如实说明并提示可切回分级/Codex模式或稍后交给后台处理。',
    ]
    if current_block_id:
        lines.append(f'读者当前正在阅读内容块：[{current_block_id}]。')
    if background and background.strip():
        lines.append('补充背景：\n' + background.strip()[:2500])
    lines.append('当前方案内容块（格式为 [block_id] 文本）：')
    used = sum(len(x) for x in lines)
    for block in blocks or []:
        bid = str(block.get('id') or '').strip()
        text = ' '.join(str(block.get('text') or '').split())
        if not bid or not text:
            continue
        prefix = '# ' if block.get('heading') else ''
        entry = f'[{bid}] {prefix}{text[:500]}'
        if used + len(entry) + 1 > max_chars:
            lines.append('（后续内容已截断）')
            break
        lines.append(entry)
        used += len(entry) + 1
    return '\n'.join(lines)


def build_realtime_tools() -> list[dict]:
    return [
        {
            'type': 'function',
            'name': 'navigate_to_block',
            'description': '将阅读器滚动并高亮定位到方案文档中的指定内容块（block_id）。每当讲解或回答指向具体章节或段落时调用。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'block_id': {
                        'type': 'string',
                        'description': '文档内容块 ID，必须来自给定列表（例如 block-2）。',
                    },
                    'reason': {
                        'type': 'string',
                        'description': '简短说明定位原因。',
                    },
                },
                'required': ['block_id'],
            },
        }
    ]


async def _default_connect(url: str, headers: dict[str, str]):
    return await ws_connect(
        url,
        additional_headers=headers,
        open_timeout=10,
        close_timeout=2,
        max_size=4 * 1024 * 1024,
    )


class DashScopeRealtimeBridge:
    """Bridges one Lalo browser Session to DashScope Qwen Audio Realtime WS."""

    def __init__(
        self,
        *,
        api_key: str,
        blocks: list[dict],
        emit,
        model: str = DEFAULT_REALTIME_MODEL,
        voice: str = DEFAULT_REALTIME_VOICE,
        endpoint: str = DEFAULT_REALTIME_URL,
        current_block_id: str | None = None,
        background: str = '',
        connect_fn=_default_connect,
    ):
        self.api_key = (api_key or '').strip()
        self.blocks = list(blocks or [])
        self._block_ids = {str(b.get('id')) for b in self.blocks if b.get('id')}
        self.emit = emit
        self.model = (model or DEFAULT_REALTIME_MODEL).strip()
        self.voice = (voice or DEFAULT_REALTIME_VOICE).strip()
        self.endpoint = (endpoint or DEFAULT_REALTIME_URL).strip()
        self.current_block_id = current_block_id
        self.background = background or ''
        self._connect_fn = connect_fn

        self._ws = None
        self._reader_task: asyncio.Task | None = None
        self._send_lock = asyncio.Lock()
        self._closed = asyncio.Event()
        self._stopping = False

        # Per-response tracking
        self._speech_stopped_at: float | None = None
        self._response_started_at: float | None = None
        self._first_audio_at: float | None = None
        self._response_text = ''
        self._audio_bytes = 0
        self._response_active = False
        self._last_nav_block: str | None = None

    def _ws_url(self) -> str:
        sep = '&' if '?' in self.endpoint else '?'
        return f'{self.endpoint}{sep}{urlencode({"model": self.model})}'

    async def start(self) -> None:
        if not self.api_key:
            raise ValueError('未配置 DashScope API Key（OMNI_API_KEY / QWEN_AUDIO_REALTIME_API_KEY）')
        url = self._ws_url()
        headers = {'Authorization': f'Bearer {self.api_key}'}
        self._ws = await self._connect_fn(url, headers)
        await self._send_upstream({
            'type': 'session.update',
            'session': self.session_options(),
        })
        self._reader_task = asyncio.create_task(self._read_loop())

    def session_options(self):
        return {
            'instructions': build_realtime_instructions(
                self.blocks,
                current_block_id=self.current_block_id,
                background=self.background,
            ),
            'modalities': ['text', 'audio'],
            'voice': self.voice,
            'input_audio_format': 'pcm',
            'output_audio_format': 'pcm',
            'turn_detection': {'type': 'smart_turn_v2'},
            'tools': build_realtime_tools(),
        }

    async def update_view(self, current_block_id: str | None) -> None:
        if current_block_id == self.current_block_id:
            return
        self.current_block_id = current_block_id
        if self._ws is None or self._stopping:
            return
        await self._send_upstream({
            'type': 'session.update',
            'session': {
                'instructions': build_realtime_instructions(
                    self.blocks,
                    current_block_id=self.current_block_id,
                    background=self.background,
                ),
            },
        })

    async def send_audio(self, pcm: bytes) -> None:
        if not pcm or self._ws is None or self._stopping:
            return
        encoded = base64.b64encode(pcm).decode('ascii')
        await self._send_upstream({
            'type': 'input_audio_buffer.append',
            'audio': encoded,
        })

    async def send_text(self, text: str) -> None:
        cleaned = (text or '').strip()
        if not cleaned or self._ws is None or self._stopping:
            return
        self._speech_stopped_at = time.perf_counter()
        await self.emit('transcript', text=cleaned)
        await self._send_upstream({
            'type': 'conversation.item.create',
            'item': {
                'id': 'item_' + uuid.uuid4().hex,
                'type': 'message',
                'role': 'user',
                'content': [{'type': 'input_text', 'text': cleaned}],
            },
        })
        await self._send_upstream({'type': 'response.create'})

    async def cancel(self) -> None:
        if self._ws is not None and not self._stopping and self._response_active:
            try:
                await self._send_upstream({'type': 'response.cancel'})
            except Exception:
                pass
        self._response_active = False
        self._response_text = ''

    async def wait_closed(self, timeout: float = 5.0) -> None:
        await asyncio.wait_for(self._closed.wait(), timeout=timeout)

    async def close(self) -> None:
        self._stopping = True
        task = self._reader_task
        self._reader_task = None
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass
        self._closed.set()

    async def _send_upstream(self, payload: dict) -> None:
        ws = self._ws
        if ws is None:
            return
        envelope = {'event_id': _event_id(), **payload}
        async with self._send_lock:
            await ws.send(json.dumps(envelope, ensure_ascii=False))

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                if self._stopping:
                    break
                if isinstance(raw, bytes):
                    raw = raw.decode('utf-8', errors='replace')
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    await self._handle_event(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._stopping:
                _LOG.warning('realtime bridge closed with error: %s', exc)
                await self.emit('error', message=f'极速语音连接中断：{exc}', stage='realtime', code='realtime_error')
        finally:
            self._closed.set()

    async def _handle_event(self, event: dict) -> None:
        kind = event.get('type') or ''
        if kind == 'input_audio_buffer.speech_started':
            self._response_active = False
            self._response_text = ''
            self._first_audio_at = None
            await self.emit('interrupted', reason='realtime_barge_in')
            await self.emit('status', message='正在聆听…')
            return

        if kind == 'input_audio_buffer.speech_stopped':
            self._speech_stopped_at = time.perf_counter()
            await self.emit('status', message='正在思考…')
            return

        if kind == 'conversation.item.input_audio_transcription.completed':
            transcript = str(event.get('transcript') or '').strip()
            if transcript:
                await self.emit('transcript', text=transcript)
            return

        if kind == 'response.created':
            self._response_active = True
            self._response_started_at = time.perf_counter()
            self._first_audio_at = None
            self._response_text = ''
            self._audio_bytes = 0
            self._last_nav_block = None
            await self.emit('turn_started')
            return

        if kind in ('response.audio_transcript.delta', 'response.text.delta'):
            delta = str(event.get('delta') or '')
            if delta:
                self._response_text += delta
                await self.emit('answer_partial', text=self._response_text)
            return

        if kind == 'response.audio.delta':
            delta = str(event.get('delta') or '')
            if delta:
                if self._first_audio_at is None:
                    self._first_audio_at = time.perf_counter()
                    await self.emit('status', message='正在播报')
                self._audio_bytes += (len(delta) * 3) // 4
                await self.emit('audio', pcm=delta, rate=REALTIME_OUTPUT_RATE, sentence=0)
            return

        if kind == 'response.function_call_arguments.done':
            await self._handle_tool_call(event)
            return

        if kind == 'response.done':
            self._response_active = False
            anchor = self._speech_stopped_at or self._response_started_at or time.perf_counter()
            now = time.perf_counter()
            timings = {}
            if self._response_started_at is not None:
                timings['responseStartedMs'] = max(0, round((self._response_started_at - anchor) * 1000))
            if self._first_audio_at is not None:
                timings['firstAudioMs'] = max(0, round((self._first_audio_at - anchor) * 1000))
            if self._response_text:
                await self.emit('answer', text=self._response_text, blockId=self._last_nav_block, force=False)
            if self._audio_bytes > 0:
                await self.emit('sentence_end', sentence=0)
            await self.emit(
                'audio_end',
                elapsedMs=max(0, round((now - anchor) * 1000)),
                bytes=self._audio_bytes,
                timings=timings,
            )
            self._speech_stopped_at = None
            return

        if kind == 'error':
            err = event.get('error') or {}
            msg = str(err.get('message') or event.get('message') or 'Realtime provider error')
            if 'no active response' in msg.lower():
                return
            await self.emit('error', message=msg, stage='realtime', code=str(err.get('code') or 'realtime_error'))

    async def _handle_tool_call(self, event: dict) -> None:
        call_id = str(event.get('call_id') or '')
        name = str(event.get('name') or '')
        raw_args = event.get('arguments') or '{}'
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
        except ValueError:
            args = {}

        if name == 'navigate_to_block':
            block_id = str(args.get('block_id') or '').strip()
            if block_id in self._block_ids:
                self._last_nav_block = block_id
                self.current_block_id = block_id
                await self.emit('navigate_current', blockId=block_id, force=True)
                result = {'ok': True, 'block_id': block_id}
            else:
                result = {'ok': False, 'error': f'Unknown block_id: {block_id}'}
        else:
            result = {'ok': False, 'error': f'Unsupported tool: {name}'}

        if call_id:
            await self._send_upstream({
                'type': 'conversation.item.create',
                'item': {
                    'id': 'item_' + uuid.uuid4().hex,
                    'type': 'function_call_output',
                    'call_id': call_id,
                    'output': json.dumps(result, ensure_ascii=False),
                },
            })
            await self._send_upstream({'type': 'response.create'})
