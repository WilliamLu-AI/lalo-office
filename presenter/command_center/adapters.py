"""L3 Real Harness Adapters: Codex app-server JSON-RPC 2.0, Claude Code CLI, and MCP Mailbox."""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
import shutil
from typing import Protocol

from ..commands import claude_command
from ..codex import resolve_binary
from ..settings import Settings
from .store import Soldier


class WriterBusy(RuntimeError):
    def __init__(self):
        super().__init__('原 Codex 会话正由其他进程写入，本条未送达。')


def codex_writer_busy(soldier):
    """Advisory check only. The resume RPC remains authoritative."""
    import errno
    import uuid
    if soldier.harness != 'codex':
        return False
    key = soldier.metadata.get('codex_thread_id') or soldier.external_session_id
    try:
        thread = str(uuid.UUID(str(key)))
    except ValueError:
        return False
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    try:
        with (home / 'thread-writer-locks' / (thread + '.lock')).open('rb') as file:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBRLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError as error:
                return error.errno in (errno.EACCES, errno.EAGAIN)
    except OSError:
        pass
    return False


class HubCallback(Protocol):
    def record_session(self, soldier: Soldier, field: str, session_id: str) -> None: ...

    async def request_approval_and_wait(
        self,
        *,
        soldier_id: str,
        action: str,
        impact: str,
        options: list[dict] | None = None,
    ) -> str: ...

    async def submit_stage_report(
        self,
        *,
        soldier_id: str,
        title: str,
        summary: str,
        findings: list[dict] | None = None,
        diff_summary: dict | None = None,
        priority: str = 'P1',
    ) -> object: ...


def agy_binary():
    binary = shutil.which('agy')
    if binary:
        return binary
    folder = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else str(Path.home() / '.local')
    if folder:
        path = Path(folder) / ('agy/bin/agy.exe' if os.name == 'nt' else 'bin/agy')
        if path.is_file():
            return str(path)
    return ''


def detect_local_runtimes(settings: Settings | None = None) -> dict[str, dict[str, object]]:
    s = settings or Settings()
    codex_bin = resolve_binary(s.get('CODEX_BINARY')) or shutil.which('codex') or ''
    claude_cmd = s.get('CLAUDE_COMMAND') or shutil.which('claude') or ''
    agy_bin = agy_binary()
    ollama_bin = shutil.which('ollama') or ''
    return {
        'codex': {'available': bool(codex_bin and Path(codex_bin).exists()), 'path': str(codex_bin)},
        'claude': {'available': bool(claude_cmd), 'path': str(claude_cmd)},
        'antigravity': {'available': True, 'mode': 'mcp', 'cli_path': str(agy_bin), 'headless': bool(agy_bin)},
        'opensource': {'available': bool(ollama_bin), 'path': str(ollama_bin)},
    }


class HarnessAdapter:
    async def dispatch(self, soldier: Soldier, instruction: str, hub: HubCallback) -> dict:
        raise NotImplementedError

    async def set_permission_mode(self, soldier: Soldier, mode: str) -> None:
        return None


def quick_question(text):
    text = text.strip().rstrip('。！？.!?')
    if text.startswith(('快答：', '快速回答：')):
        return True
    if len(text) > 60 or re.search(r'仓库|文件|代码|改|检查|运行|命令|实现|权限|上次|刚才|这个|上面|之前|设计|分析|架构|测试|证明|推导|修复|优化|对比|评估|部署|重构', text):
        return False
    return bool(re.fullmatch(r'你好|您好|在吗|听得见吗|谢谢|早上好|晚上好', text) or
                re.match(r'^(你好[，, ]*)?(请问|请回答|简单介绍|简单解释)', text))


def available_fast_model(settings):
    explicit = settings.get('LALO_CODEX_FAST_MODEL')
    if explicit:
        return explicit
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    try:
        models = json.loads((home / 'models_cache.json').read_text(encoding='utf-8'))['models']
        visible = {m.get('slug') for m in models if m.get('visibility') == 'list'}
    except (OSError, ValueError, KeyError, TypeError):
        return ''
    return next((name for name in ('gpt-6.2-sol', 'gpt-6.1-sol') if name in visible), '')


class CodexRpcAdapter(HarnessAdapter):
    """Real bidirectional JSON-RPC 2.0 adapter for `codex app-server`.

    Supports both:
    - Real `codex.exe app-server` protocol (`initialize` -> `initialized` -> `thread/start|resume` -> `turn/start`)
    - Lightweight test JSON-RPC subprocesses (`handshake=False` direct `turn/start`)
    """

    def __init__(
        self,
        command: list[str] | None = None,
        *,
        settings: Settings | None = None,
        handshake: bool | None = None,
    ):
        self.settings = settings or Settings()
        if command is not None:
            self.command = list(command)
            self.handshake = False if handshake is None else handshake
        else:
            binary = resolve_binary(self.settings.get('CODEX_BINARY')) or shutil.which('codex') or 'codex'
            self.command = [binary, 'app-server']
            self.handshake = True if handshake is None else handshake

        self._prepared = {}
        self.active_steering = {}

    async def _launch(self, cwd):
        # A standalone app-server cannot use the parent desktop app's registered
        # Windows launch context. Keep the CLI's normal sandbox and approvals.
        env = {key: value for key, value in os.environ.items() if key not in {
            'CODEX_WINDOWS_REGISTERED_CORE', 'CODEX_APP_TOOLS_PIPE_PATH',
            'CODEX_THREAD_ID', 'CODEX_SESSION_ID', 'LALO_SESSION_TOKEN'}}
        proxy = self.settings.get('CODEX_PROXY')
        if proxy:
            for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'WS_PROXY', 'WSS_PROXY'):
                env[key] = proxy
                env.pop(key.lower(), None)

        return await asyncio.create_subprocess_exec(
            *self.command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=env,
            limit=8 * 1024 * 1024,
        )
    async def _start_rpc(self, cwd):
        proc = await self._launch(cwd)
        if self.handshake:
            request = {'id': 1, 'method': 'initialize', 'params': {
                'clientInfo': {'name': 'lalo_command_center', 'version': '0.1'},
                'capabilities': {'experimentalApi': True},
            }}
            try:
                proc.stdin.write((json.dumps(request) + '\n').encode())
                await proc.stdin.drain()
            except BaseException:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
                raise
        return proc

    def prepare(self, soldier):
        if not self.handshake or soldier.id in self._prepared:
            return
        cwd = soldier.worktree_path or soldier.repo_path or str(Path.cwd())
        self._prepared[soldier.id] = asyncio.create_task(self._start_rpc(cwd))

    async def release_prepared(self, soldier_id):
        prepared = self._prepared.pop(soldier_id, None)
        if prepared:
            try:
                proc = await prepared
            except OSError:
                return
            if proc.returncode is None:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), 2)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()

    async def dispatch(self, soldier: Soldier, instruction: str, hub: HubCallback, *, model: str = "") -> dict:
        cwd = soldier.worktree_path or soldier.repo_path or str(Path.cwd())
        prepared = self._prepared.pop(soldier.id, None)
        proc = await prepared if prepared is not None else await self._start_rpc(cwd)
        assert proc.stdin is not None and proc.stdout is not None
        stderr_lines: list[str] = []

        async def _drain_stderr() -> None:
            if not proc.stderr:
                return
            try:
                while True:
                    raw_err = await proc.stderr.readline()
                    if not raw_err:
                        break
                    stderr_lines.append(raw_err.decode('utf-8', errors='replace').rstrip())
                    if len(stderr_lines) > 25:
                        del stderr_lines[:-25]
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        stderr_task = asyncio.create_task(_drain_stderr())
        seq = 0

        async def send_json(obj: dict) -> None:
            proc.stdin.write((json.dumps(obj, ensure_ascii=False) + '\n').encode('utf-8'))
            await proc.stdin.drain()

        declined = False
        pending_changes = {}

        async def handle_server_request(msg: dict) -> None:
            nonlocal declined
            params = msg.get('params') or {}
            method = str(msg.get('method') or '受控操作')
            if method == 'item/tool/requestUserInput':
                answers = {}
                for question in params.get('questions', []):
                    choices = question.get('options') or []
                    if not choices or question.get('isSecret'):
                        await send_json({'id': msg['id'], 'error': {'code': -32602,
                            'message': '请在原客户端处理自由输入或保密问题'}})
                        return
                    options = [{'key': str(i + 1), 'label': o['label'], 'desc': o.get('description', '')}
                               for i, o in enumerate(choices)]
                    key = await hub.request_approval_and_wait(
                        soldier_id=soldier.id, action=question['question'],
                        impact=question.get('header', ''), options=options)
                    answers[question['id']] = {'answers': [next(o['label'] for o in options if o['key'] == key)]}
                await send_json({'id': msg['id'], 'result': {'answers': answers}})
                return
            if method not in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval'):
                await send_json({'id': msg['id'], 'error': {'code': -32601, 'message': 'Unsupported request: ' + method}})
                return
            cmd_desc = str(
                params.get('command')
                or params.get('parsedCmd')
                or params.get('reason')
                or method
            )
            reason = str(params.get('reason') or params.get('cwd') or f'工作区 {cwd} 内请求授权')

            if method == 'item/fileChange/requestApproval':
                changes = pending_changes.get(params.get('itemId'))
                if changes:
                    cmd_desc = '修改文件：' + '、'.join(str(c.get('path', '')) for c in changes)
                    reason += '\n' + '\n'.join(str(c.get('diff', '')) for c in changes)[:6000]
            live_soldier = hub.store.get_soldier(soldier.id) if hasattr(hub, 'store') else soldier
            live_mode = live_soldier.permission_mode if live_soldier else soldier.permission_mode
            if live_mode == 'bypass':
                decision = 'accept' if self.handshake else 'accept_bypass'
            else:
                choice = await hub.request_approval_and_wait(
                    soldier_id=soldier.id,
                    action=f'执行操作：{cmd_desc}',
                    impact=reason,
                )
                if choice == 'B':
                    decision = 'acceptForSession' if self.handshake else 'accept'
                elif choice == 'A':
                    decision = 'accept'
                else:
                    declined = True
                    decision = 'decline'

            await send_json({'id': msg['id'], 'result': {'decision': decision}})

        async def wait_response(expected_id: int, pending_events: list[dict]) -> dict:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    err_txt = ' | '.join(stderr_lines[-5:])[:400]
                    raise RuntimeError(f'Codex 进程已断开连接：{err_txt}')
                line = raw.decode('utf-8', errors='replace').strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if 'method' in msg and 'id' in msg:
                    await handle_server_request(msg)
                    continue
                if msg.get('id') == expected_id:
                    if 'error' in msg:
                        error = msg['error']
                        if isinstance(error, dict) and error.get('code') == -32600 and 'already has an active writer' in str(error.get('message')):
                            raise WriterBusy()
                        raise RuntimeError(f"Codex RPC 错误: {msg['error']}")
                    return msg.get('result') or {}
                pending_events.append(msg)

        steering_replies = {}

        async def steer(text):
            nonlocal seq
            seq += 1
            request_id = seq
            future = asyncio.get_running_loop().create_future()
            steering_replies[request_id] = future
            try:
                await send_json({'id': request_id, 'method': 'turn/steer', 'params': {
                    'threadId': thread_id, 'expectedTurnId': turn_id,
                    'input': [{'type': 'text', 'text': text}]}})
                await asyncio.wait_for(future, 10)
            finally:
                steering_replies.pop(request_id, None)

        pending_events: list[dict] = []
        agent_chunks: list[str] = []
        final_agent_messages: list[str] = []
        final_items = set()
        last_agent_message = ''
        from .session_chat import chat_event
        notify = chat_event.get()
        turn_id = None
        turn_patch = ''
        final_summary = ''
        forced_shutdown = False

        try:
            if self.handshake:
                seq += 1
                await wait_response(seq, pending_events)
                await send_json({'method': 'initialized', 'params': {}})

                approval_policy = 'never' if soldier.permission_mode == 'bypass' else 'on-request'
                sandbox = 'read-only' if soldier.permission_mode == 'readonly' else 'workspace-write'

                thread_id = ''
                meta_tid = str((soldier.metadata or {}).get('codex_thread_id') or '').strip()
                ext = meta_tid or str(soldier.external_session_id or '').strip()
                if ext and not ext.startswith('codex-') and len(ext) >= 16:
                    seq += 1
                    await send_json({
                        'id': seq,
                        'method': 'thread/resume',
                        'params': {'threadId': ext, 'cwd': cwd, 'approvalPolicy': approval_policy, 'sandbox': sandbox},
                    })
                    res = await wait_response(seq, pending_events)
                    thread_id = res.get('thread', {}).get('id') or ext

                if not thread_id:
                    seq += 1
                    await send_json({
                        'id': seq,
                        'method': 'thread/start',
                        'params': {'ephemeral': False, 'cwd': cwd, 'approvalPolicy': approval_policy, 'sandbox': sandbox},
                    })
                    res = await wait_response(seq, pending_events)
                    thread_id = res['thread']['id']
                    hub.record_session(soldier, 'codex_thread_id', thread_id)

                params = {'threadId': thread_id, 'input': [{'type': 'text', 'text': instruction}]}
                metadata = soldier.metadata or {}
                fast = available_fast_model(self.settings) if notify else ''
                active_model = res.get('model')
                if model:
                    params['model'] = model
                elif notify and fast and active_model and quick_question(instruction):
                    if active_model != fast:
                        hub.record_session(soldier, 'chat_programming_model', active_model)
                    params.update(model=fast, effort='low')
                elif notify and active_model == fast and metadata.get('chat_programming_model'):
                    params['model'] = metadata['chat_programming_model']
                seq += 1
                await send_json({
                    'id': seq,
                    'method': 'turn/start',
                    'params': params,
                })
                response = await wait_response(seq, pending_events)
                turn_id = (response.get('turn') or {}).get('id')
                if turn_id:
                    self.active_steering[soldier.id] = steer
                if notify:
                    await notify({'type': 'turn_started', 'threadId': thread_id, 'quick': params.get('effort') == 'low'})
            else:
                await send_json({
                    'jsonrpc': '2.0',
                    'id': 1,
                    'method': 'turn/start',
                    'params': {
                        'sessionId': soldier.external_session_id,
                        'instruction': instruction,
                        'permissionMode': soldier.permission_mode,
                    },
                })

            while True:
                if pending_events:
                    msg = pending_events.pop(0)
                else:
                    raw = await proc.stdout.readline()
                    if not raw:
                        raise RuntimeError('Codex 进程在任务完成前断开连接')
                    line = raw.decode('utf-8', errors='replace').strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue

                if 'method' in msg and 'id' in msg:
                    await handle_server_request(msg)
                    continue

                receipt = steering_replies.get(msg.get('id')) if 'method' not in msg else None
                if receipt is not None and not receipt.done():
                    if 'error' in msg:
                        receipt.set_exception(RuntimeError(str(msg['error'])))
                    else:
                        receipt.set_result(None)
                    continue

                method = msg.get('method')
                params = msg.get('params') or {}
                if method == 'error' and not params.get('willRetry'):
                    err_msg = str(params.get('message') or params.get('error') or 'Codex 请求失败')
                    raise RuntimeError(f'Codex 错误：{err_msg}')
                elif method == 'turn/diff/updated':
                    turn_patch = str(params.get('diff') or '')
                elif method == 'item/started':
                    item = params.get('item') or {}
                    if item.get('type') == 'fileChange' and item.get('id'):
                        pending_changes[item['id']] = item.get('changes') or []
                    if item.get('phase') == 'final_answer' and item.get('id'):
                        final_items.add(item['id'])
                elif method == 'item/agentMessage/delta':
                    delta = str(params.get('delta') or '')
                    if delta:
                        agent_chunks.append(delta)
                        if notify:
                            await notify({'type': 'delta', 'text': delta, 'speakable': params.get('itemId') in final_items})
                elif method == 'item/completed':
                    item_obj = params.get('item') or {}
                    if item_obj.get('type') == 'agentMessage' and item_obj.get('text'):
                        txt = str(item_obj['text']).strip()
                        last_agent_message = txt
                        if item_obj.get('phase') == 'final_answer':
                            final_agent_messages.append(txt)
                elif method == 'turn/completed':
                    turn_status = (params.get('turn') or {}).get('status') or params.get('status')
                    if turn_status not in ('completed', 'ok'):
                        err_detail = (params.get('turn') or {}).get('error') or turn_status
                        raise RuntimeError(f'Codex 任务未正常完成：{err_detail}')
                    final_summary = str(
                        params.get('summary')
                        or ('\n'.join(final_agent_messages).strip())
                        or last_agent_message
                        or ''.join(agent_chunks).strip()
                        or 'Codex 本轮任务已完成。'
                    )
                    break
        except asyncio.CancelledError:
            if turn_id and proc.returncode is None:
                try:
                    await asyncio.wait_for(send_json({'id': seq + 1, 'method': 'turn/interrupt',
                        'params': {'threadId': thread_id, 'turnId': turn_id}}), 1)
                except (OSError, asyncio.TimeoutError):
                    pass
            raise
        finally:
            self.active_steering.pop(soldier.id, None)
            for receipt in steering_replies.values():
                if not receipt.done():
                    receipt.set_exception(RuntimeError('原任务已结束'))
            try:
                proc.stdin.close()
            except Exception:
                pass
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    forced_shutdown = True
                    if os.name == 'nt':
                        killer = await asyncio.create_subprocess_exec(
                            'taskkill', '/PID', str(proc.pid), '/T', '/F',
                            stdout=asyncio.subprocess.DEVNULL,
                            stderr=asyncio.subprocess.DEVNULL,
                            creationflags=0x08000000,
                        )
                        try:
                            await asyncio.wait_for(killer.wait(), timeout=3.0)
                        except asyncio.TimeoutError:
                            killer.kill()
                    else:
                        proc.kill()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=2.0)
                    except asyncio.TimeoutError:
                        pass
            stderr_task.cancel()
            await asyncio.gather(stderr_task, return_exceptions=True)
            transport = getattr(proc, '_transport', None)
            if transport is not None:
                try:
                    transport.close()
                except Exception:
                    pass

        if proc.returncode and not forced_shutdown:
            raise RuntimeError(f'Codex 退出码 {proc.returncode}')
        diff_info = {}
        if soldier.worktree_path and hasattr(hub, 'worktrees'):
            try:
                diff_info = hub.worktrees.diff_summary(soldier.worktree_path)
            except Exception:
                diff_info = {}
        if turn_patch:
            diff_info['patch'] = turn_patch[:256000]
            diff_info['truncated'] = len(turn_patch) > 256000
        if declined or not notify or diff_info.get('changed_files') or turn_patch:
            await hub.submit_stage_report(
                soldier_id=soldier.id,
                title=f'{soldier.name} · 操作被拒绝，请核对结果' if declined else f'{soldier.name} · 执行回报',
                priority='P0' if declined else 'P1',
                summary=final_summary,
                diff_summary=diff_info,
            )
        return {'status': 'completed', 'summary': final_summary}


class ClaudeCliAdapter(HarnessAdapter):
    """Real Claude Code CLI execution adapter using local `claude` binary."""

    def __init__(self, command: list[str] | None = None, *, settings: Settings | None = None):
        self.settings = settings or Settings()
        if command is not None:
            self.command = list(command)
        else:
            raw = self.settings.get('CLAUDE_COMMAND') or shutil.which('claude') or 'claude'
            self.command = claude_command(raw, validate=False)

    async def dispatch(self, soldier: Soldier, instruction: str, hub: HubCallback) -> dict:
        cwd = soldier.worktree_path or soldier.repo_path or str(Path.cwd())
        args = [*self.command, '-p', instruction, '--output-format', 'stream-json', '--verbose']
        if soldier.permission_mode == 'bypass':
            args += ['--permission-mode', 'bypassPermissions']
        elif soldier.permission_mode == 'readonly':
            args += ['--tools', 'Read,Glob,Grep']
        ext = (soldier.metadata or {}).get('claude_session_id') or soldier.external_session_id or ''
        if ext and not ext.startswith('claude-') and len(ext) >= 16:
            args += ['--resume', ext]

        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=8 * 1024 * 1024,
        )
        assert proc.stdout is not None
        stderr_lines: list[str] = []

        async def _drain_claude_stderr() -> None:
            if not proc.stderr:
                return
            try:
                while True:
                    raw_err = await proc.stderr.readline()
                    if not raw_err:
                        break
                    stderr_lines.append(raw_err.decode('utf-8', errors='replace').rstrip())
                    if len(stderr_lines) > 25:
                        del stderr_lines[:-25]
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        stderr_task = asyncio.create_task(_drain_claude_stderr())
        final_text = ''
        chunks: list[str] = []
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode('utf-8', errors='replace').strip()
                if not line:
                    continue
                try:
                    evt = json.loads(line)
                except ValueError:
                    continue
                sid = evt.get('session_id')
                if sid and sid != ext:
                    hub.record_session(soldier, 'claude_session_id', sid)
                    ext = sid
                if evt.get('type') == 'result':
                    if evt.get('is_error') or evt.get('subtype', 'success') != 'success':
                        raise RuntimeError(str(evt.get('result') or 'Claude Code 执行失败'))
                    final_text = str(evt.get('result') or ''.join(chunks) or 'Claude Code 本轮执行完成。')
                elif evt.get('type') == 'assistant':
                    for blk in evt.get('message', {}).get('content', []):
                        if blk.get('type') == 'text' and blk.get('text'):
                            chunks.append(str(blk['text']))
            await proc.wait()
            if proc.returncode != 0:
                err_txt = ' | '.join(stderr_lines[-5:])[:400]
                raise RuntimeError(f'Claude Code 退出码 {proc.returncode}: {err_txt}')
            if not final_text:
                raise RuntimeError('Claude Code 在返回执行结果前退出')
            summary = final_text
            await hub.submit_stage_report(
                soldier_id=soldier.id,
                title=f'{soldier.name} · Claude 任务完成汇报',
                summary=summary,
            )
            return {'status': 'completed', 'summary': summary}
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            stderr_task.cancel()
            await asyncio.gather(stderr_task, return_exceptions=True)


class AntigravityCliAdapter(HarnessAdapter):
    async def dispatch(self, soldier, instruction, hub):
        binary = agy_binary()
        cwd = soldier.worktree_path or soldier.repo_path
        if not binary or not cwd or not Path(cwd).is_absolute() or not Path(cwd).is_dir():
            raise RuntimeError('请确认 agy 已安装，且项目目录存在。')
        if soldier.permission_mode != 'standard':
            raise RuntimeError('Agy CLI 仅支持标准权限，请在指挥台检查设置。')
        args = [binary, '--output-format', 'json', '--disable-slash-commands', '--print-timeout', '15m']
        session = soldier.metadata.get('agy_conversation_id')
        if session:
            args.extend(['--conversation', session])
        env = {k: v for k, v in os.environ.items() if not k.startswith('LALO_')}
        proc = await asyncio.create_subprocess_exec(
            *args, '--print=' + instruction, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=930)
        except asyncio.TimeoutError:
            raise RuntimeError('Agy 执行超时，请检查原会话。') from None
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        try:
            result = json.loads(stdout)
        except ValueError:
            result = {}
        if proc.returncode or not isinstance(result, dict) or result.get('status') != 'SUCCESS':
            raise RuntimeError('Agy 未成功返回，请检查 agy login、网络、项目权限和配额。')
        if result.get('conversation_id'):
            hub.record_session(soldier, 'agy_conversation_id', result['conversation_id'])
        summary = (result.get('response') or '').strip()
        if not summary:
            raise RuntimeError('Agy 未返回可核实的答复。')
        await hub.submit_stage_report(soldier_id=soldier.id, title=f'{soldier.name} · 执行回报',
                                      summary=summary[:12000])
        return {'status': 'completed', 'summary': summary}


class McpMailboxAdapter(HarnessAdapter):
    """Real async mailbox adapter for Antigravity and MCP-connected external sessions.

    Enqueues instructions into SQLite so Antigravity / external agents pull via `lalo_inbox`,
    execute on their side, acknowledge via `lalo_inbox_ack`, and push reports via `lalo_report`.
    """

    async def dispatch(self, soldier: Soldier, instruction: str, hub: HubCallback) -> dict:
        msg = hub.store.push_agent_inbox(
            soldier.id,
            instruction,
            payload={'type': 'dispatch', 'permission_mode': soldier.permission_mode},
        )
        return {'status': 'queued_in_mcp_inbox', 'message': msg}
