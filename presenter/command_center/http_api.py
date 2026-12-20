"""FastAPI router, WebSocket proactive push, real TTS/LLM, Claude Hooks, and Local MCP endpoint."""
from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
import sys
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from ..paths import DATA_ROOT
from ..providers import wav_bytes
from ..settings import ROOT, Settings
from .store import VOICE_POOL
from .hub import CommandHub
from .mcp_server import LocalLaloMcpServer


class EnrollSoldierBody(BaseModel):
    harness: str = Field(min_length=1, max_length=40)
    role: str = Field(default='通用开发', max_length=80)
    name: str = Field(default='', max_length=80)
    external_session_id: str = Field(default='', max_length=120)
    permission_mode: str = Field(default='standard', max_length=30)
    repo_path: str = Field(default='', max_length=500)
    voice_id: str | None = None
    auto_worktree: bool | None = None
    headless: bool = False


class UpdateSoldierBody(BaseModel):
    name: str | None = None
    role: str | None = None
    voice_id: str | None = None
    permission_mode: str | None = None
    active_in_scope: bool | None = None


class DispatchBody(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    background: bool = True
    model: str = Field(default="", max_length=100, pattern=r"^[a-zA-Z0-9._-]*$")


class PermissionBody(BaseModel):
    mode: str = Field(min_length=1, max_length=30)


class ResolveInboxBody(BaseModel):
    option_key: str = Field(default='A', max_length=20)
    note: str = Field(default='', max_length=1000)


class DraftHandoffBody(BaseModel):
    source_soldier_id: str
    target_soldier_id: str
    selected_items: list[str] = Field(min_length=1)
    leader_note: str = ''
    acceptance_criteria: str = ''


class ApproveHandoffBody(BaseModel):
    approved: bool


class BriefingRequest(BaseModel):
    client_id: str | None = Field(default=None, max_length=80)
    scope: str = Field(default='since_last_seen', pattern='^(since_last_seen|all)$')
    soldier_id: str | None = None
    since_ts: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class VoiceCommandBody(BaseModel):
    decision_id: str | None = None
    soldier_id: str | None = None
    text: str = Field(min_length=1, max_length=2000)


class TtsBody(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    voice_id: str | None = None


class AsrBody(BaseModel):
    pcm: str = Field(min_length=4)
    sample_rate: int = Field(default=16000)


def bind_command_hub(app: FastAPI, hub: CommandHub) -> CommandHub:
    app.state.command_hub = hub
    app.state.command_mcp = LocalLaloMcpServer(hub)
    return hub


def get_command_hub(app: FastAPI) -> CommandHub:
    hub = getattr(app.state, 'command_hub', None)
    if hub is None:
        db_dir = DATA_ROOT / 'command_center'
        hub = CommandHub(
            db_path=db_dir / 'command.sqlite3',
            worktree_root=db_dir / 'worktrees',
            providers=getattr(app.state, 'providers', None),
            voice_store=getattr(app.state, 'voice_store', None),
            settings=Settings(),
            enable_real_adapters=True,
        )
        bind_command_hub(app, hub)
        hub.resume_queued_handoffs()
    else:
        if hub.providers is None and getattr(app.state, 'providers', None) is not None:
            hub.providers = app.state.providers
        if hub.voice_store is None and getattr(app.state, 'voice_store', None) is not None:
            hub.voice_store = app.state.voice_store
    return hub


def command_router(authorized) -> APIRouter:
    router = APIRouter()

    def _hub(request: Request) -> CommandHub:
        return get_command_hub(request.app)

    @router.get('/command')
    async def command_ui():
        target = ROOT / 'web' / 'command.html'
        if not target.is_file():
            raise HTTPException(503, 'Command Center UI not found')
        return FileResponse(target)

    @router.post('/api/command/cli')
    async def cli_command(body: VoiceCommandBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        from .cli_client import CommandCliRunner
        return {'output': await CommandCliRunner(_hub(request)).execute(body.text)}

    @router.get('/api/command/state')
    async def get_state(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        hub = _hub(request)
        snap = hub.snapshot(include_barracks=False)
        snap['runtimes'] = hub.runtime_status()
        return JSONResponse(snap, headers={'Cache-Control': 'no-store'})

    @router.post('/api/command/seen')
    async def seen(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        _hub(request).store.mark_seen()
        return {'ok': True}

    @router.get('/api/command/catch-up/preview')
    async def preview_briefing(request: Request, since_ts: float | None = None):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        from .catch_up import preview
        data = preview(_hub(request).store.catch_up_snapshot(since_ts))
        return JSONResponse(data, headers={'Cache-Control': 'no-store'})

    @router.post('/api/command/catch-up')
    async def catch_up(request: Request, body: BriefingRequest = BriefingRequest()):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            return await _hub(request).catch_up(body.scope, body.soldier_id, body.since_ts, body.client_id)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @router.get('/api/command/history')
    async def companion_history(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        return JSONResponse(_hub(request).store.companion_history(), headers={'Cache-Control': 'no-store'})

    @router.get('/api/command/chat/{soldier_id}')
    async def chat_status(soldier_id: str, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        hub = _hub(request)
        soldier = hub.store.get_soldier(soldier_id)
        if not soldier or not soldier.active_in_scope:
            raise HTTPException(404, '会话未录入')
        busy = hub.chat_writer_busy(soldier)
        for entry in hub.store.native_pending(soldier_id):
            hub.native_queue.follow(entry)
        return JSONResponse({'writer_busy': busy,
                             'native_queue': busy and bool(await hub.native_queue.target(soldier)),
                             'messages': hub.store.recent_chat_deliveries(soldier_id)},
                            headers={'Cache-Control': 'no-store'})

    @router.get('/api/command/connect-guide')
    async def connect_guide(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        hub = _hub(request)
        base_url = str(request.base_url).rstrip('/')
        mcp_url = f'{base_url}/api/command/mcp'
        py_exec = sys.executable
        soldiers = [s.to_dict() for s in hub.store.list_soldiers(active_only=True)]
        claude_ids = [s['id'] for s in soldiers if s['harness'] == 'claude']
        sample_sid = claude_ids[0] if len(claude_ids) == 1 else '<YOUR_SOLDIER_ID>'
        bridge = ['--server-file', str(DATA_ROOT / 'run/server.json')] if os.environ.get('LALO_SESSION_TOKEN') else ['--url', mcp_url]
        def hook_config(event):
            argv = [py_exec, str(ROOT / 'presenter/command_center/mcp_stdio.py'), *bridge, '--hook', event, '--soldier', sample_sid]
            command = subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)
            return [{'hooks': [{'type': 'command', 'command': command, 'timeout': 600}]}]
        return JSONResponse(
            {
                'base_url': base_url,
                'mcp_http_url': mcp_url,
                'runtimes': hub.runtime_status(),
                'mcp_stdio_config': {
                    'mcpServers': {
                        'lalo-command': {
                            'command': py_exec,
                            'args': ['-m', 'presenter.command_center.mcp_stdio', *bridge],
                            'cwd': str(ROOT),
                            'env': {'PYTHONPATH': str(ROOT)},
                        }
                    }
                },
                'claude_hooks_config': {
                    'hooks': {
                        'PermissionRequest': hook_config('PermissionRequest'),
                        'Stop': hook_config('Stop'),
                    }
                },
                'soldiers': soldiers,
            },
            headers={'Cache-Control': 'no-store'},
        )

    @router.get('/api/command/barracks')
    async def list_barracks(request: Request, q: str = '', harness: str = ''):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        hub = _hub(request)
        enrolled = {s.external_session_id for s in hub.store.list_soldiers(active_only=True)}
        items = hub.scanner.scan(enrolled_external_ids=enrolled, harness=harness, query=q)
        return {'barracks': [b.to_dict() for b in items]}

    @router.post('/api/command/soldiers/enroll')
    async def enroll_soldier(body: EnrollSoldierBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            soldier = await _hub(request).enroll_soldier(**body.model_dump())
            return {'ok': True, 'soldier': soldier.to_dict()}
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(400, str(exc)) from None

    @router.patch('/api/command/soldiers/{soldier_id}')
    async def patch_soldier(soldier_id: str, body: UpdateSoldierBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            soldier = await _hub(request).update_soldier(soldier_id, **body.model_dump(exclude_none=True))
            return {'ok': True, 'soldier': soldier.to_dict()}
        except (KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @router.delete('/api/command/soldiers/{soldier_id}')
    async def remove_soldier(soldier_id: str, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            soldier = await _hub(request).remove_from_scope(soldier_id)
            return {'ok': True, 'soldier': soldier.to_dict()}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

    @router.post('/api/command/soldiers/{soldier_id}/permission')
    async def set_permission(soldier_id: str, body: PermissionBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            soldier = await _hub(request).set_permission_mode(soldier_id, body.mode)
            return {'ok': True, 'soldier': soldier.to_dict()}
        except (KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post('/api/command/soldiers/{soldier_id}/stop')
    async def stop_execution(soldier_id: str, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        return {'message': await _hub(request).stop_execution(soldier_id)}

    @router.post('/api/command/soldiers/{soldier_id}/dispatch')
    async def dispatch_soldier(soldier_id: str, body: DispatchBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        hub = _hub(request)
        soldier = hub.store.get_soldier(soldier_id)
        if soldier is None or not soldier.active_in_scope:
            raise HTTPException(404, f'Active soldier not found: {soldier_id}')
        if body.background and hub.dispatch_adapter(soldier) is not hub._default_adapter:
            hub.start_background_dispatch(soldier_id, body.instruction, model=body.model)
            return {'ok': True, 'status': 'started_background', 'soldier_id': soldier_id}
        result = await hub.dispatch_task(soldier_id, body.instruction, model=body.model)
        return {'ok': True, 'result': result}

    @router.post('/api/command/inbox/{item_id}/resolve')
    async def resolve_inbox(item_id: str, body: ResolveInboxBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            item = await _hub(request).resolve_inbox_item(item_id, option_key=body.option_key, note=body.note)
            return {'ok': True, 'item': item.to_dict()}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post('/api/command/inbox/{item_id}/defer')
    async def defer_inbox(item_id: str, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            item = await _hub(request).defer_inbox_item(item_id)
            return {'ok': True, 'item': item.to_dict()}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

    @router.post('/api/command/handoffs')
    async def draft_handoff(body: DraftHandoffBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            pkt = _hub(request).draft_handoff(**body.model_dump())
            return {'ok': True, 'handoff': pkt.to_dict()}
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

    @router.post('/api/command/handoffs/{handoff_id}/approve')
    async def approve_handoff(handoff_id: str, body: ApproveHandoffBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        try:
            pkt = await _hub(request).dispatch_handoff(handoff_id, approved_by_human=body.approved)
            return {'ok': True, 'handoff': pkt.to_dict()}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from None

        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post('/api/command/voice-command')
    async def voice_command(body: VoiceCommandBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        return await _hub(request).handle_voice_command(body.text, decision_id=body.decision_id, soldier_id=body.soldier_id)

    @router.post('/api/command/asr')
    async def transcribe_asr(body: AsrBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        import base64
        try:
            pcm = base64.b64decode(body.pcm, validate=True)
        except ValueError:
            raise HTTPException(400, '无效的音频数据（需要 base64 PCM16）') from None
        return await recognize_pcm(pcm, request)

    async def recognize_pcm(pcm, request):
        import logging
        from urllib.parse import urlparse
        from async_timeout import timeout as async_timeout
        from ..contracts import ProviderError
        from ..model_adapters.voice import VoiceProviders
        from ..streaming_asr import ContinuousASR

        log = logging.getLogger('lalo.command.asr')
        if not pcm or len(pcm) % 2 or len(pcm) > 960_000:
            raise HTTPException(400, '请提供 16kHz 单声道 PCM16 音频（最长 30 秒）')

        hub = _hub(request)
        asr_backend = str(hub.store.get_settings().get('asr_backend', 'lalo'))
        if asr_backend == 'whisper':
            try:
                import numpy as np
                from faster_whisper import WhisperModel
            except ImportError:
                raise HTTPException(
                    400,
                    '当前选择了本地 faster-whisper，但尚未安装：请运行 uv pip install faster-whisper 后重试',
                ) from None

            def _run_whisper() -> str:
                model = getattr(request.app.state, '_whisper_model', None)
                if model is None:
                    model = WhisperModel('base', device='cpu', compute_type='int8')
                    request.app.state._whisper_model = model
                audio_f32 = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
                segs, _ = model.transcribe(audio_f32, language='zh')
                return ''.join(seg.text for seg in segs).strip()

            text = await asyncio.to_thread(_run_whisper)
            return {'ok': True, 'text': text, 'backend': 'whisper'}

        voice_store = getattr(request.app.state, 'voice_store', None)
        base_providers = getattr(request.app.state, 'providers', None)
        if base_providers is None:
            raise HTTPException(503, 'Lalo ASR 服务未初始化')

        runtime = None
        target_host = ''
        try:
            async with async_timeout(35):
                if voice_store is not None:
                    profiles = voice_store.resolve()
                    asr_cfg = profiles['asr']
                    target_host = urlparse(asr_cfg.get('streamUrl') or asr_cfg.get('baseUrl') or '').hostname or ''
                    runtime = await VoiceProviders(base_providers, Settings(), profiles).init()
                    text = ''
                    stream_err: Exception | None = None
                    if asr_cfg.get('vadOwner') == 'provider':
                        finals: list[str] = []
                        partials: list[str] = []

                        async def on_partial(t: str, key=None):
                            if t:
                                partials.append(t)

                        async def on_final(t: str, key=None):
                            if t:
                                finals.append(t)

                        stream = ContinuousASR(runtime.settings, asr_cfg['speechProfile'], on_partial, on_final)
                        try:
                            await stream.start()
                            padded = pcm + bytes((-len(pcm)) % 640)
                            for offset in range(0, len(padded), 640):
                                stream.feed(padded[offset : offset + 640])
                                await asyncio.sleep(0.01)
                            await stream.finish(drain_timeout=10)
                            text = ' '.join(finals).strip() or (partials[-1].strip() if partials else '')
                        except Exception as exc:
                            stream_err = exc
                        finally:
                            await stream.close()
                    else:
                        async def ignore(_t: str):
                            pass

                        stream = runtime.start_asr(ignore, [pcm])
                        try:
                            text = await stream.finish() if stream else ''
                        except Exception as exc:
                            stream_err = exc
                        finally:
                            if stream:
                                await stream.close()

                    if not text:
                        try:
                            text = await runtime.transcribe(pcm)
                        except Exception as fb_exc:
                            raise (stream_err or fb_exc) from None
                else:
                    text = await base_providers.transcribe(pcm)
            return {'ok': True, 'text': (text or '').strip(), 'backend': 'lalo'}
        except HTTPException:
            raise
        except ProviderError as exc:
            cause_name = type(exc.__cause__).__name__ if exc.__cause__ else ''
            log.warning('Command ASR ProviderError code=%s stage=%s host=%s cause=%s', exc.code, exc.stage, target_host, cause_name)
            host_hint = f'（目标地址 {target_host} 连接异常：{cause_name or exc.code}，请检查本机代理/分流规则）' if target_host else ''
            raise HTTPException(502, f'Lalo ASR 识别失败：{exc}{host_hint}') from None
        except Exception as exc:
            log.warning('Command ASR error type=%s host=%s', type(exc).__name__, target_host)
            host_hint = f'（目标地址 {target_host}）' if target_host else ''
            raise HTTPException(502, f'Lalo ASR 识别失败（{type(exc).__name__}）{host_hint}，请检查网络、代理或凭据') from None
        finally:
            if runtime is not None:
                await runtime.close()

    @router.post('/api/command/tts')
    async def synthesize_tts(body: TtsBody, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        from ..model_adapters.voice import VoiceProviders

        hub = _hub(request)
        backend = hub.store.get_settings()['tts_backend']
        settings = hub.app_settings or Settings()
        profile = next((p for p in VOICE_POOL if p['id'] == body.voice_id), {})
        voice_key = str(profile.get('id', '')).upper()
        if backend in ('kokoro', 'piper', 'cosyvoice'):
            import httpx
            prefix = 'COMMAND_TTS_' + backend.upper()
            endpoint = settings.get(prefix + '_URL')
            if not endpoint:
                raise HTTPException(503, f'请配置 {prefix}_URL，指向该引擎兼容的 /v1/audio/speech 接口')
            voice = settings.get(prefix + '_' + voice_key) or settings.get(prefix + '_VOICE')
            if not voice:
                raise HTTPException(503, f'请配置 {prefix}_VOICE 或该士兵的音色 {prefix}_{voice_key}')
            payload = {'model': settings.get(prefix + '_MODEL', backend), 'voice': voice, 'input': body.text,
                       'response_format': 'wav', 'speed': profile.get('rate', 1)}
            try:
                async with httpx.AsyncClient(timeout=45) as client:
                    result = await client.post(endpoint, json=payload)
                    result.raise_for_status()
                if not result.content.startswith(b'RIFF') or result.content[8:12] != b'WAVE':
                    raise ValueError('Expected WAV audio')
            except (httpx.HTTPError, ValueError) as exc:
                raise HTTPException(502, f'{backend} 合成失败：{type(exc).__name__}') from None
            return Response(result.content, media_type='audio/wav', headers={'Cache-Control': 'no-store'})
        if backend != 'lalo':
            raise HTTPException(400, '请选择可用的服务端语音引擎')
        base_providers = getattr(request.app.state, 'providers', None)
        voice_store = getattr(request.app.state, 'voice_store', None)
        if base_providers is None:
            raise HTTPException(503, 'Lalo TTS provider unavailable')
        runtime = None
        try:
            speaker = base_providers
            if voice_store is not None:
                profiles = voice_store.resolve()
                voice = settings.get('COMMAND_TTS_LALO_' + voice_key)
                if voice:
                    profiles = {**profiles, 'tts': {**profiles['tts'], 'voice': voice}}
                runtime = await VoiceProviders(base_providers, settings, profiles).init()
                speaker = runtime
            chunks: list[bytes] = []
            async for chunk in speaker.speech(body.text):
                chunks.append(chunk)
                if sum(len(c) for c in chunks) > 2_000_000:
                    break
            if not chunks:
                raise HTTPException(502, 'Empty TTS audio')
            audio = wav_bytes(b''.join(chunks), rate=round(32000 * float(profile.get('pitch', 1))))
            return Response(content=audio, media_type='audio/wav', headers={'Cache-Control': 'no-store'})
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(502, f'Lalo TTS synthesis failed: {type(exc).__name__}') from None
        finally:
            if runtime is not None:
                await runtime.close()

    @router.put('/api/command/settings')
    async def put_settings(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        data = await request.json()
        if not isinstance(data, dict):
            raise HTTPException(400, 'Expected JSON object')
        try:
            updated = await _hub(request).update_settings(data)
            return {'ok': True, 'settings': updated}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @router.post('/api/command/mcp')
    async def mcp_endpoint(request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        payload = await request.json()
        get_command_hub(request.app)
        mcp: LocalLaloMcpServer = request.app.state.command_mcp
        return await mcp.handle_jsonrpc(payload)

    @router.post('/api/command/hooks/claude/{event_name}')
    async def claude_hook(event_name: str, request: Request):
        if not authorized(request):
            raise HTTPException(401, 'Unauthorized')
        payload: dict[str, Any] = await request.json()
        hub = _hub(request)
        soldier_id = str(payload.get('soldier_id') or '')
        if not soldier_id:
            active = hub.store.list_soldiers(active_only=True)
            if not active:
                raise HTTPException(400, 'No active soldier found')
            soldier_id = active[0].id
        if event_name == 'PermissionRequest':
            if payload.get('wait_for_decision'):
                choice = await hub.request_approval_and_wait(
                    soldier_id=soldier_id, action=str(payload.get('action') or 'Claude 工具审批'),
                    impact=str(payload.get('impact') or '等待人工审批'),
                    options=[{'key': 'A', 'label': '允许本次'}, {'key': 'C', 'label': '拒绝本次'}],
                )
                return {'choice': choice}
            item = await hub.submit_permission_request(
                soldier_id=soldier_id,
                action=str(payload.get('action') or payload.get('tool_name') or '受控操作审批'),
                impact=str(payload.get('impact') or '需要领导拍板授权'),
                options=payload.get('options'),
            )
            return {'ok': True, 'item': item.to_dict()}
        item = await hub.submit_stage_report(
            soldier_id=soldier_id,
            title=str(payload.get('title') or f'Claude Hook · {event_name}'),
            summary=str(payload.get('summary') or '阶段任务已完成，请验收汇报。'),
            findings=payload.get('findings'),
        )
        return {'ok': True, 'item': item.to_dict()}

    def allowed_socket(ws):
        expected = ('https://' if ws.url.scheme == 'wss' else 'http://') + ws.headers.get('host', '')
        return ws.headers.get('origin') == expected and authorized(ws)

    @router.websocket('/ws/command/chat/{soldier_id}')
    async def session_chat(ws: WebSocket, soldier_id: str):
        import json
        from .session_chat import SessionChat
        if not allowed_socket(ws):
            await ws.close(code=1008)
            return
        hub = get_command_hub(ws.app)
        soldier = hub.store.get_soldier(soldier_id)
        if not soldier or not soldier.active_in_scope:
            await ws.close(code=1008)
            return
        await ws.accept()
        send_lock = asyncio.Lock()
        realtime = None

        async def send(event):
            if realtime and event.get('message_id') in realtime.pending:
                event = {**event, 'realtime': True}
                realtime.observe(event)
            async with send_lock:
                try:
                    await ws.send_json(event)
                except (WebSocketDisconnect, OSError, RuntimeError):
                    return

        async def voice_runtime():
            store = getattr(ws.app.state, 'voice_store', None)
            if not store or hub.store.get_settings().get('asr_backend', 'lalo') != 'lalo':
                return None
            from ..model_adapters.voice import VoiceProviders
            return await VoiceProviders(ws.app.state.providers, Settings(), store.resolve()).init()

        chat = SessionChat(hub, soldier_id, lambda pcm: recognize_pcm(pcm, ws), send,
                           tad=getattr(ws.app.state, 'tad', None), runtime_factory=voice_runtime)
        chat.briefing_client = ws.query_params.get('client_id')
        try:
            await send({'type': 'ready', 'soldier': soldier.name})
            while True:
                message = await ws.receive()
                if message['type'] == 'websocket.disconnect':
                    break
                frame = message.get('bytes')
                if frame is not None:
                    if len(frame) != 640:
                        await ws.close(code=1003)
                        break
                    if realtime:
                        await realtime.feed(frame)
                    elif not chat.mic_failed:
                        await chat.frame(frame)
                else:
                    event = json.loads(message['text'])
                    if event.get('type') == 'playback':
                        chat.playing = bool(event.get('active'))
                    elif event.get('type') == 'mic_stopped':
                        if realtime:
                            await realtime.close()
                            realtime = None
                        chat.mic_failed = True
                        await chat.stop_microphone()
                        await hub.release_voice_turn(soldier_id)
                    elif event.get('type') == 'mic_started':
                        if realtime or chat.listening:
                            continue
                        chat.mic_failed = False
                        if event.get('mode') == 'realtime':
                            from .realtime import CommandRealtime
                            realtime = CommandRealtime(chat, send, Settings(), getattr(ws.app.state, 'voice_store', None))
                            await realtime.open()
                        else:
                            hub.prepare_voice_turn(soldier_id)
                    elif event.get('type') == 'realtime_stop' and realtime:
                        await realtime.cancel()
                    elif event.get('type') == 'text':
                        text = event.get('text')
                        if not isinstance(text, str) or not 0 < len(text.strip()) <= 4000:
                            await send({'type': 'reply_error', 'text': '消息需为 1 至 4000 字'})
                        else:
                            message_id = event.get('message_id')
                            if message_id is not None and (not isinstance(message_id, str) or not 1 <= len(message_id) <= 80):
                                await send({'type': 'reply_error', 'text': '无效的消息编号'})
                            else:
                                duration = event.get('duration')
                                if not isinstance(duration, (int, float)) or not 0 < duration <= 30:
                                    duration = None
                                submit = chat.submit_spoken if duration is not None else chat.submit
                                await submit(text, message_id=message_id, duration=duration)
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            if realtime:
                await realtime.close()
            await chat.detach()
            await hub.release_voice_turn(soldier_id)

    @router.websocket('/ws/command')
    async def command_ws(ws: WebSocket):
        if not allowed_socket(ws):
            await ws.close(code=1008)
            return
        await ws.accept()
        hub = get_command_hub(ws.app)
        queue: asyncio.Queue[dict] = asyncio.Queue()

        def on_event(evt: dict) -> None:
            queue.put_nowait(evt)

        unsub = hub.subscribe(on_event)
        try:
            snap = hub.snapshot(include_barracks=False)
            snap['runtimes'] = hub.runtime_status()
            await ws.send_json(snap)

            async def sender() -> None:
                while True:
                    evt = await queue.get()
                    await ws.send_json(evt)

            send_task = asyncio.create_task(sender())
            try:
                while True:
                    msg = await ws.receive_json()
                    mtype = msg.get('type')
                    if mtype == 'voice_busy':
                        await hub.set_voice_busy(bool(msg.get('busy')), msg.get('soldier_id'), ws)
                    elif mtype == 'voice_command' and msg.get('text'):
                        res = await hub.handle_voice_command(str(msg['text']))
                        await ws.send_json({'type': 'voice_command_result', **res})
                    elif mtype == 'ping':
                        await ws.send_json({'type': 'pong'})
            except WebSocketDisconnect:
                pass
            finally:
                send_task.cancel()
        finally:
            unsub()
            await hub.set_voice_busy(False, listener=ws)

    return router
