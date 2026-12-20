"""Narrow Office gateway to the local Command Hub. Never forward its token."""
import asyncio
import hashlib
import json
import re
import secrets
import time
import ssl
import urllib.error
from pathlib import Path
from typing import Literal

from localization import translate as t
from fastapi import HTTPException, Request
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException
from pydantic import BaseModel, Field
from presenter.cli import local_request, running_server


class Job(BaseModel):
    actor: str = ''
    turn: str = Field(default='',max_length=64)
    model: str = Field(default="", max_length=100, pattern=r"^[a-zA-Z0-9._-]*$")
    target: str = Field(pattern=r'^sol_[0-9a-f]{10}$')
    instruction: str = Field(min_length=1, max_length=4000)


class Decision(BaseModel):
    actor: str = ''
    target: str = ''
    item: str = Field(pattern=r'^inb_[0-9a-f]{10}$')
    key: str = Field(min_length=1, max_length=20)


class Enrollment(BaseModel):
    harness: Literal['codex', 'agy', 'antigravity', 'claude']
    name: str = Field(default='', max_length=80)
    role: str = Field(default='通用开发', max_length=80)
    permission: Literal['standard', 'readonly', 'bypass'] = 'standard'
    isolate: bool = False
    repo: str = Field(max_length=500)
    session: str = Field(default='', max_length=120)


async def command(path, body=None):
    try:
        server = await asyncio.to_thread(running_server)
        if server:
            return await asyncio.to_thread(local_request, server, '/api/command/' + path,
                                           'GET' if body is None else 'POST', payload=body, timeout=45)
    except urllib.error.HTTPError as exc:
        raise HTTPException(502, t('Lalo 拒绝请求（{0}），请检查会话状态。',exc.code)) from None
    except (ValueError, OSError):
        pass
    raise HTTPException(503, t('无法连接 Lalo 指挥台，请检查后端。派发超时请先核对进度。'))


async def queue_in_codex(job):
    """Use the Hub's durable chat delivery and original-window receipt tracking."""
    server = await asyncio.to_thread(running_server)
    if not server:
        raise HTTPException(503, t('指挥台未连接，未派发。'))
    text = job.instruction.strip()
    if re.fullmatch(r'(?:我选|选择|选)\s*[A-Ca-c1-9](?:项)?[。.!！]?', text):
        raise HTTPException(409, t('请通过审批面板选择选项。'))
    # Reuse the receipt on a retry, but never reuse it for an edited task.
    turn = job.turn or secrets.token_hex(16)
    message = 'office-' + hashlib.sha256((turn + '\0' + text).encode()).hexdigest()
    host = f"127.0.0.1:{server['port']}"
    tls = server.get('scheme') == 'https'
    origin = ('https://' if tls else 'http://') + host
    url = ('wss://' if tls else 'ws://') + host + '/ws/command/chat/' + job.target
    try:
        context = ssl.create_default_context(cafile=server.get('tls_ca') or None) if tls else None
        async with connect(url, origin=origin, ssl=context, proxy=None, close_timeout=2,
                           additional_headers={'Authorization': 'Bearer ' + server['token']}) as ws:
            await ws.send(json.dumps(dict(type='text', text=text, message_id=message)))
            deadline = asyncio.get_running_loop().time() + 25
            while True:
                raw = await asyncio.wait_for(ws.recv(), deadline - asyncio.get_running_loop().time())
                event = json.loads(raw)
                if event.get('message_id') != message:
                    continue
                kind = event['type']
                if kind == 'native_queued' or (kind == 'receipt' and event.get('delivery') == 'native_queued'):
                    return {'status': 'native_queued', 'message': message}
                if kind in ('turn_started', 'answer') or (kind == 'receipt' and event.get('delivery') == 'delivered'):
                    return {'status': 'delivered', 'message': message}
                if event.get('delivery') in ('unconfirmed','reply_unconfirmed'):
                    break
                if kind in ('writer_busy', 'reply_error', 'receipt'):
                    raise HTTPException(409, event.get('text') or t('未确认投递，请核对原窗口。'))
    except (OSError, asyncio.TimeoutError, WebSocketException, ValueError):
        pass
    if job.actor:
        import game
        game.track_job(job.target, message, text, time.time(), 'unknown')
    raise HTTPException(502, t('未收到入队回执，请先核对 Codex 原窗口，避免重复派发。'))


async def briefing(scope='since_last_seen'):
    return await command('catch-up', {'scope': scope, 'client_id': 'office'})


def install(app, host, protocol, game_actors=None):
    from fastapi import APIRouter, Depends

    def authorize(request: Request):
        if (request.headers.get('origin', 'http://' + host) != 'http://' + host or
                not secrets.compare_digest(request.headers.get('x-office-token', ''), protocol)):
            raise HTTPException(403)

    router = APIRouter(prefix='/work', dependencies=[Depends(authorize)])

    from narration import narrate
    router.add_api_route('/narrate', narrate, methods=['POST'])

    recovered = set()

    @router.get('/state')
    async def state():
        data = await command('state')
        keys = ('id', 'name', 'harness', 'status', 'external_session_id', 'repo_path',
                'worktree_path', 'permission_mode')
        agents = [dict({k: s[k] for k in keys}, updated_at=s.get('updated_at', 0), cli=bool(s['metadata'].get('agy_cli'))) for s in data['soldiers']
                  if s['harness'] in ('codex', 'antigravity', 'claude')]
        reports = [dict({k: item[k] for k in ('id', 'soldier_id', 'kind', 'title', 'speech_text',
                                          'created_at', 'status', 'options')},
                        detail=item['visual_card'].get('summary') or item['visual_card'].get('impact', ''),
                        action=item['visual_card'].get('action', ''))
                   for item in data['inbox'] + data['resolved_inbox']]
        if game_actors:
            import game
            await game.apply_activity(agents, reports, recovered)
        return {'agents': agents, 'reports': reports,
                'agy': data['runtimes']['antigravity'].get('headless', False)}

    @router.post('/enroll')
    async def enroll(body: Enrollment):
        if not game_actors and (body.permission != 'standard' or body.isolate or body.harness == 'claude'):
            raise HTTPException(400, t('请在桌面游戏端配置。'))
        session = body.session.strip()
        if session and not game_actors and body.harness != 'antigravity':
            session = ''
        repo = body.repo.strip()
        if body.harness == 'antigravity':
            if not session:
                raise HTTPException(400, t('请填写现有 Antigravity 会话 ID。'))
        elif not (session and not repo) and (not Path(repo).is_absolute() or not Path(repo).is_dir()):
            raise HTTPException(400, t('请填写本机项目目录的绝对路径。'))
        if body.harness == 'agy' and not (await state())['agy']:
            raise HTTPException(409, t('请安装 agy 并启动新版 Lalo 后端。'))
        name = {'claude':'Claude Code', 'codex': 'Codex', 'antigravity': 'Agy MCP', 'agy': 'Agy CLI'}[body.harness]
        result = await command('soldiers/enroll', {
            'harness': 'antigravity' if body.harness == 'agy' else body.harness,
            'role': body.role, 'name': body.name or (name + ' · ' + (Path(repo).name or session[:8]))[:80],
            'external_session_id': session,
            'repo_path': repo, 'auto_worktree': body.isolate, 'permission_mode': body.permission,
            'headless': body.harness == 'agy'})
        return {'id': result['soldier']['id']}

    @router.post('/dispatch')
    async def dispatch(job: Job):
        if not game_actors:
            return await submit(job)
        import office_trace
        office_trace.record(job.actor,'派发请求',job.instruction,job.turn,job.target)
        started = time.time()
        try:
            response = await submit(job)
        except HTTPException as exc:
            office_trace.record(job.actor,'派发失败',exc.detail,job.turn,job.target)
            raise
        import game
        game.track_job(job.target, response.pop('message', None), job.instruction, started, response['status'])
        office_trace.record(job.actor,'后台接收',response['status'],job.turn,job.target)
        return response

    async def submit(job):
        if game_actors:
            import game
            member = game.roster().get(job.actor)
            if not member or member['target'] != job.target:
                raise HTTPException(409, t('角色绑定已改变，请重新打开并核对任务。'))
        data = await state()
        agent = next((a for a in data['agents'] if a['id'] == job.target), None)
        if not agent or not job.instruction.strip():
            raise HTTPException(400, t('请选择有效会话并填写任务。'))
        if agent['status'] in ('running', 'waiting_approval'):
            raise HTTPException(409, t('该会话正在执行或等待审批。'))
        if agent['harness'] == 'codex':
            chat = await command(f'chat/{job.target}')
            if chat['writer_busy']:
                if not chat.get('native_queue'):
                    raise HTTPException(409, t('原窗口正在使用此会话，当前不支持排队。草稿已保留。'))
                if job.model:
                    raise HTTPException(409, t('原窗口排队沿用窗口模型，请清空模型覆盖后再确认。'))
                return await queue_in_codex(job)
        result = await command(f'soldiers/{job.target}/dispatch',
                               {'instruction': job.instruction.strip(), 'background': True, 'model': job.model})
        return {'status': result.get('status') or result['result']['status']}

    @router.post('/catch-up')
    async def catch_up(scope: Literal['all', 'since_last_seen'] = 'since_last_seen'):
        return await briefing(scope)

    @router.post('/decision')
    async def resolve(body: Decision):
        items = (await state())['reports']
        item = next((i for i in items if i['id'] == body.item and i['kind'] == 'permission'
                     and i['status'] == 'pending'), None)
        if not item or not any(o['key'] == body.key and not (o['key']=='D' and '详情' in o['label'])
                               for o in item['options']):
            raise HTTPException(409, t('审批已变化，请刷新。'))
        if game_actors:
            import game
            member = game.roster().get(body.actor)
            if not member or member['target'] != body.target or body.target != item['soldier_id']:
                raise HTTPException(409, t('审批与员工绑定不一致，请重新召见。'))
        result = await command(f'inbox/{body.item}/resolve', {'option_key': body.key})
        resolved = result.get('item', {})
        if resolved.get('status') != 'resolved' or resolved.get('decision', {}).get('option') != body.key:
            raise HTTPException(409, t('审批状态已变化，请核对最新结果。'))
        if game_actors:
            import office_trace
            office_trace.record(body.actor, '审批回执', body.item+' · '+body.key, '', body.target)
        return {'ok': True}

    @router.post('/stop')
    async def stop(target: str):
        if not any(a['id'] == target for a in (await state())['agents']):
            raise HTTPException(404, t('会话已移除。'))
        return await command(f'soldiers/{target}/stop', {})

    if game_actors:
        import game
        import office_trace
        office_trace.install(router)
        game.install(router, game_actors, state)
    app.include_router(router)
