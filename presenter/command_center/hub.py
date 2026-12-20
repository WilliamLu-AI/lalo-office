"""Central L2 Command Hub uniting Store, Barracks, Worktrees, Commander, Adapters, and Proactive Push."""
from __future__ import annotations

import asyncio
from collections import deque
from weakref import WeakValueDictionary
import inspect
from pathlib import Path
from typing import Callable
import uuid

from .adapters import AntigravityCliAdapter, WriterBusy, codex_writer_busy, ClaudeCliAdapter, CodexRpcAdapter, HarnessAdapter, McpMailboxAdapter, detect_local_runtimes
from .barracks import BarracksScanner, parse_external_session_id
from .commander import CommanderBrain, CommanderConfig
from .native_queue import NativeChatQueue
from .speech import VoiceArbitrator
from .store import CommandStore, HandoffPacket, InboxItem, Soldier, VOICE_POOL
from .worktree import WorktreeManager


class CommandHub:
    def __init__(
        self,
        *,
        db_path: str | Path,
        worktree_root: str | Path,
        scanner: BarracksScanner | None = None,
        providers=None,
        voice_store=None,
        settings=None,
        enable_real_adapters: bool = False,
    ):
        self.store = CommandStore(db_path)
        self.worktrees = WorktreeManager(worktree_root)
        self.scanner = scanner or BarracksScanner()
        self.providers = providers
        self.voice_store = voice_store
        self.app_settings = settings
        self._settings = self.store.get_settings()
        self.arbitrator = VoiceArbitrator(
            mode=str(self._settings.get('arbitration_mode', 'priority_interrupt')),
            focus_mode=bool(self._settings.get('focus_mode', False)),
        )
        self.commander = CommanderBrain(
            CommanderConfig(
                backend=str(self._settings.get('commander_backend', 'api')),
                model=str(self._settings.get('commander_model', '')),
                base_url=str(self._settings.get('commander_base_url', '')),
                cli_session_id=str(self._settings.get('commander_cli_session_id', '')),
            )
        )
        self._default_adapter = McpMailboxAdapter()
        self._adapters: dict[str, HarnessAdapter] = {}
        self._agy_cli = AntigravityCliAdapter() if enable_real_adapters else None
        if enable_real_adapters:
            self._adapters['codex'] = CodexRpcAdapter(settings=settings, handshake=True)
            self._adapters['claude'] = ClaudeCliAdapter(settings=settings)
        self._subscribers: list[Callable[[dict], object]] = []
        self._approval_futures: dict[str, asyncio.Future[str]] = {}
        self._bg_tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()
        self._dispatch_locks = WeakValueDictionary()
        self.native_queue = NativeChatQueue(self)
        self.active_executions = {}
        self.last_briefing = None
        self._briefing_lock = asyncio.Lock()
        self._speech_queue = deque()
        self._busy_listeners = set()

    def start_background_dispatch(self, soldier_id: str, instruction: str, *, model: str = "") -> asyncio.Task:
        return self._background(self.dispatch_task(soldier_id, instruction, model=model))

    def _background(self, coroutine):
        return self.retain_background_task(asyncio.create_task(coroutine))

    def retain_background_task(self, task):
        self._bg_tasks.add(task)
        def finished(done):
            self._bg_tasks.discard(done)
            if not done.cancelled():
                done.exception()  # dispatch_task records errors in the inbox

        task.add_done_callback(finished)
        return task

    def runtime_status(self) -> dict:
        return detect_local_runtimes(self.app_settings)

    def register_adapter(self, harness: str, adapter: HarnessAdapter) -> None:
        self._adapters[harness.lower()] = adapter

    def subscribe(self, callback: Callable[[dict], object]) -> Callable[[], None]:
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

        return unsubscribe

    async def _emit(self, event: dict) -> None:
        for cb in list(self._subscribers):
            try:
                res = cb(event)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                continue

    async def catch_up(self, scope='since_last_seen', soldier_id=None, since_ts=None, client_id=None):
        from .catch_up import build_briefing
        async with self._briefing_lock:
            snapshot = self.store.catch_up_snapshot(since_ts, scope, soldier_id)
            result = await build_briefing(self, snapshot)
            if not soldier_id:
                self.store.mark_seen(snapshot['generated_at'])
            self.last_briefing = {**result, 'client_id': client_id}
            await self._emit({'type': 'briefing_ready', 'briefing': result})
            return result

    def snapshot(self, *, include_barracks: bool = False) -> dict:
        soldiers = self.store.list_soldiers(active_only=True)
        enrolled_ext = {s.external_session_id for s in soldiers}
        return {
            'type': 'state_snapshot',
            'soldiers': [s.to_dict() for s in soldiers],
            'inbox': [i.to_dict() for i in self.store.list_inbox(status='pending')],
            'deferred_inbox': [i.to_dict() for i in self.store.list_inbox(status='deferred')],
            'resolved_inbox': [i.to_dict() for i in self.store.list_inbox(status='resolved')[:10]],
            'handoffs': [h.to_dict() for h in self.store.list_handoffs()[:15]],
            'barracks': [b.to_dict() for b in self.scanner.scan(enrolled_external_ids=enrolled_ext)] if include_barracks else [],
            'settings': self.store.get_settings(),
            'voice_pool': VOICE_POOL,
        }

    async def enroll_soldier(
        self,
        *,
        harness: str,
        role: str,
        name: str = '',
        external_session_id: str = '',
        permission_mode: str = 'standard',
        repo_path: str = '',
        voice_id: str | None = None,
        auto_worktree: bool | None = None,
        headless: bool = False,
    ) -> Soldier:
        parsed_harness, clean_ext_id = parse_external_session_id(external_session_id, default_harness=harness)
        effective_harness = parsed_harness or harness
        effective_repo = repo_path.strip()
        if headless and (effective_harness != 'antigravity' or clean_ext_id or
                         not self._agy_cli or not Path(effective_repo).is_absolute() or
                         not Path(effective_repo).is_dir() or permission_mode != 'standard'):
            raise ValueError('Agy CLI 需要新建标准权限会话并指定本机项目目录。')
        effective_name = name.strip()

        # When enrolling an existing external session (e.g. codex://threads/<uuid>), auto-fill repo_path if known
        if clean_ext_id:
            for existing in self.store.list_soldiers(active_only=True):
                if existing.harness == effective_harness and existing.external_session_id == clean_ext_id:
                    return existing
        if clean_ext_id and not effective_repo:
            matches = self.scanner.scan(harness=effective_harness, query=clean_ext_id)
            exact = next((m for m in matches if m.external_session_id == clean_ext_id), None)
            if exact:
                if exact.repo_path:
                    effective_repo = exact.repo_path
                if not effective_name and exact.title:
                    effective_name = exact.title[:28]

        # Existing external sessions resume directly in their own repo_path unless auto_worktree=True is explicit
        if auto_worktree is None:
            use_wt = False if clean_ext_id else bool(self.store.get_settings().get('auto_worktree', True))
        else:
            use_wt = auto_worktree

        wt_path = ''
        branch_name = ''
        if use_wt and effective_repo and self.worktrees.should_isolate(effective_repo, permission_mode=permission_mode):
            slug = f'lalo/{effective_harness}-{uuid.uuid4().hex[:6]}'
            created = self.worktrees.create_worktree(effective_repo, branch_name=slug)
            wt_path = str(created)
            branch_name = slug

        soldier = self.store.enroll_soldier(
            harness=effective_harness,
            role=role,
            name=effective_name,
            external_session_id=clean_ext_id,
            permission_mode=permission_mode,
            repo_path=effective_repo,
            worktree_path=wt_path,
            branch_name=branch_name,
            voice_id=voice_id,
        )
        if headless:
            soldier = self.store.update_soldier(soldier.id, metadata={'agy_cli': True})
        await self._emit({'type': 'soldier_enrolled', 'soldier': soldier.to_dict()})
        return soldier

    async def update_soldier(self, soldier_id: str, **fields) -> Soldier:
        updated = self.store.update_soldier(soldier_id, **fields)
        await self._emit({'type': 'soldier_updated', 'soldier': updated.to_dict()})
        return updated

    async def remove_from_scope(self, soldier_id: str) -> Soldier:
        updated = self.store.set_active_scope(soldier_id, active=False)
        await self._emit({'type': 'soldier_removed', 'soldier': updated.to_dict()})
        return updated

    async def set_permission_mode(self, soldier_id: str, mode: str) -> Soldier:
        updated = self.store.update_soldier(soldier_id, permission_mode=mode)
        adapter = self._adapters.get(updated.harness)
        if adapter:
            await adapter.set_permission_mode(updated, mode)
        speech = f'已将{updated.name}的权限调整为{mode}。'
        await self._emit({'type': 'permission_changed', 'soldier': updated.to_dict(), 'speech_text': speech})
        action = self.arbitrator.decide_action(priority='P1', kind='permission_changed')
        if action == 'silent_queue':
            return updated
        await self._announce({
            'type': 'voice_speak',
            'action': action,
            'priority': 'P1',
            'soldier_id': updated.id,
            'soldier_name': updated.name,
            'voice_id': updated.voice_id,
            'voice_label': updated.voice_label,
            'speech_text': speech,
        })
        return updated

    @staticmethod
    def _session_key(soldier):
        field = {'codex': 'codex_thread_id', 'antigravity': 'agy_conversation_id'}.get(soldier.harness, 'claude_session_id')
        return soldier.harness, soldier.metadata.get(field) or soldier.external_session_id

    def chat_writer_busy(self, soldier):
        lock = self._dispatch_locks.get(self._session_key(soldier))
        return not (lock and lock.locked()) and codex_writer_busy(soldier)

    def prepare_voice_turn(self, soldier_id):
        soldier = self.store.get_soldier(soldier_id)
        adapter = self._adapters.get(soldier.harness) if soldier else None
        if isinstance(adapter, CodexRpcAdapter) and not self.chat_writer_busy(soldier):
            adapter.prepare(soldier)

    async def release_voice_turn(self, soldier_id):
        adapter = self._adapters.get('codex')
        if isinstance(adapter, CodexRpcAdapter):
            await adapter.release_prepared(soldier_id)

    async def stop_execution(self, soldier_id):
        task = self.active_executions.get(soldier_id)
        if not task or task.done():
            return '本机没有正在执行的任务。外部客户端任务请在原窗口停止。'
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await self.notify_chat_updated(soldier_id)
        return '已停止这个分身的当前任务。'

    def current_steering(self, soldier_id):
        adapter = self._adapters.get('codex')
        steer = getattr(adapter, 'active_steering', {}).get(soldier_id)
        if steer and self.store.get_soldier(soldier_id).status == 'running':
            return steer
        return None

    async def notify_chat_updated(self, soldier_id):
        await self._emit({'type': 'chat_updated', 'soldier_id': soldier_id})

    def record_session(self, soldier, field, session_id):
        writer = self._dispatch_locks.get(self._session_key(soldier))
        if writer is not None and field in ('codex_thread_id', 'claude_session_id', 'agy_conversation_id'):
            self._dispatch_locks[soldier.harness, session_id] = writer
        current = self.store.get_soldier(soldier.id)
        self.store.update_soldier(soldier.id, metadata={**current.metadata, field: session_id})

    def dispatch_adapter(self, soldier):
        if soldier.harness == 'antigravity' and soldier.metadata.get('agy_cli'):
            if not self._agy_cli:
                raise RuntimeError('Agy CLI 未启用')
            return self._agy_cli
        return self._adapters.get(soldier.harness, self._default_adapter)

    async def dispatch_task(self, soldier_id: str, instruction: str, *, model: str = "") -> dict:
        soldier = self.store.get_soldier(soldier_id)
        if soldier is None or not soldier.active_in_scope:
            raise KeyError(f'Active soldier not found: {soldier_id}')
        # A new soldier keeps its stable enrollment key while its first thread is created.
        enrollment = self._dispatch_locks.setdefault(('soldier', soldier.id), asyncio.Lock())
        async with enrollment:
            soldier = self.store.get_soldier(soldier_id)
            writer = self._dispatch_locks.setdefault(self._session_key(soldier), asyncio.Lock())
            async with writer:
                soldier = self.store.get_soldier(soldier_id)
                if not soldier.active_in_scope:
                    raise KeyError(f'Active soldier not found: {soldier_id}')
                if codex_writer_busy(soldier):
                    raise WriterBusy()
                previous_status = soldier.status
                await self.update_soldier(soldier_id, status='running')
                adapter = self.dispatch_adapter(soldier)
                try:
                    self.active_executions[soldier_id] = asyncio.current_task()
                    if model and isinstance(adapter, CodexRpcAdapter):
                        result = await adapter.dispatch(soldier, instruction, self, model=model)
                    else:
                        result = await adapter.dispatch(soldier, instruction, self)
                except WriterBusy:
                    await self.update_soldier(soldier_id, status=previous_status)
                    raise
                except asyncio.CancelledError:
                    await self.update_soldier(soldier_id, status='idle')
                    raise
                except Exception as exc:
                    await self.submit_stage_report(soldier_id=soldier_id, title=f'{soldier.name} · 执行异常',
                                                   summary=str(exc), priority='P0')
                    raise
                finally:
                    self.active_executions.pop(soldier_id, None)
                if self.store.get_soldier(soldier_id).status == 'running':
                    await self.update_soldier(soldier_id, status='idle')
                return result

    async def submit_permission_request(
        self,
        *,
        soldier_id: str,
        action: str,
        impact: str,
        options: list[dict] | None = None,
    ) -> InboxItem:
        async with self._lock:
            soldier = self.store.get_soldier(soldier_id)
            if soldier is None:
                raise KeyError(f'Soldier not found: {soldier_id}')
            speech_text, visual_card, opts = self.commander.build_permission_payload(
                soldier=soldier.to_dict(),
                action=action,
                impact=impact,
                options=options,
            )
            item = self.store.create_inbox_item(
                soldier_id=soldier.id,
                priority='P0',
                kind='permission',
                title=action,
                speech_text=speech_text,
                visual_card=visual_card,
                options=opts,
            )
            self.store.update_soldier(soldier.id, status='waiting_approval')

        voice_action = self.arbitrator.decide_action(priority='P0', kind='permission')
        await self._emit({'type': 'inbox_item_created', 'item': item.to_dict(), 'soldier': soldier.to_dict()})
        if voice_action != 'silent_queue':
            await self._announce({
                'type': 'voice_speak',
                'action': voice_action,
                'priority': 'P0',
                'item_id': item.id,
                'soldier_id': soldier.id,
                'soldier_name': soldier.name,
                'voice_id': soldier.voice_id,
                'voice_label': soldier.voice_label,
                'speech_text': item.speech_text,
            })
        return item

    async def request_approval_and_wait(
        self,
        *,
        soldier_id: str,
        action: str,
        impact: str,
        options: list[dict] | None = None,
    ) -> str:
        item = await self.submit_permission_request(
            soldier_id=soldier_id, action=action, impact=impact, options=options
        )
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self._approval_futures[item.id] = fut
        try:
            while not fut.done():
                current = self.store.get_inbox_item(item.id)
                if current.status == 'resolved':
                    return current.decision['option']
                # A standalone CLI can resolve an approval in this same database.
                await asyncio.wait({fut}, timeout=1)
            return fut.result()
        except asyncio.CancelledError:
            self.store.resolve_inbox_item(item.id, {}, status='cancelled')
            raise
        finally:
            self._approval_futures.pop(item.id, None)

    async def submit_stage_report(
        self,
        *,
        soldier_id: str,
        title: str,
        summary: str,
        findings: list[dict] | None = None,
        diff_summary: dict | None = None,
        priority: str = 'P1',
    ) -> InboxItem:
        async with self._lock:
            soldier = self.store.get_soldier(soldier_id)
            if soldier is None:
                raise KeyError(f'Soldier not found: {soldier_id}')
            speech_text, visual_card = self.commander.build_report_payload(
                soldier=soldier.to_dict(),
                title=title,
                summary=summary,
                findings=findings,
                diff_summary=diff_summary,
            )
            item = self.store.create_inbox_item(
                soldier_id=soldier.id,
                priority=priority,
                kind='error' if priority == 'P0' else 'report',
                title=title,
                speech_text=speech_text,
                visual_card=visual_card,
                options=[],
            )
            self.store.update_soldier(soldier.id, status='report_ready')

        voice_action = self.arbitrator.decide_action(priority=priority, kind=item.kind)
        await self._emit({'type': 'inbox_item_created', 'item': item.to_dict(), 'soldier': soldier.to_dict()})
        if voice_action != 'silent_queue':
            await self._announce({
                'type': 'voice_speak',
                'action': voice_action,
                'priority': priority,
                'item_id': item.id,
                'soldier_id': soldier.id,
                'soldier_name': soldier.name,
                'voice_id': soldier.voice_id,
                'voice_label': soldier.voice_label,
                'speech_text': item.speech_text,
            })
        return item

    async def _announce(self, event):
        if event['action'] == 'queue':
            self._speech_queue.append(event)
        else:
            await self._emit(event)

    async def set_voice_busy(self, busy, soldier_id=None, listener=None):
        if busy:
            self._busy_listeners.add(listener)
        else:
            self._busy_listeners.discard(listener)
        self.arbitrator.set_busy(bool(self._busy_listeners), soldier_id)
        while not self.arbitrator.busy and self._speech_queue:
            event = self._speech_queue.popleft()
            await self._emit({**event, 'action': 'speak_now'})

    async def resolve_inbox_item(self, item_id: str, *, option_key: str = 'A', note: str = '') -> InboxItem:
        item = self.store.get_inbox_item(item_id)
        if item is None:
            raise KeyError(f'Inbox item not found: {item_id}')
        if item.status == 'resolved':
            return item
        if item.status not in ('pending', 'deferred'):
            raise ValueError('这条审批已结束，请刷新会话')
        if item.kind == 'permission' and option_key not in {o['key'] for o in item.options}:
            raise ValueError('请选择此审批单中列出的选项')
        if item.kind == 'permission' and option_key == 'D' and any(
            o.get('key') == 'D' and '详情' in o.get('label', '') for o in item.options
        ):
            return item
        resolved = self.store.resolve_inbox_item(item_id, {'option': option_key, 'note': note}, status='resolved')
        fut = self._approval_futures.get(item_id)
        self.store.update_soldier(item.soldier_id, status='running' if fut else 'idle')
        if fut and not fut.done():
            fut.set_result(resolved.decision['option'])
        await self._emit({'type': 'inbox_item_resolved', 'item': resolved.to_dict()})
        return resolved

    async def defer_inbox_item(self, item_id: str) -> InboxItem:
        deferred = self.store.resolve_inbox_item(item_id, {'deferred': True}, status='deferred')
        await self._emit({'type': 'inbox_item_deferred', 'item': deferred.to_dict()})
        return deferred

    def draft_handoff(
        self,
        *,
        source_soldier_id: str,
        target_soldier_id: str,
        selected_items: list[str],
        leader_note: str = '',
        acceptance_criteria: str = '',
    ) -> HandoffPacket:
        if not self.store.get_soldier(source_soldier_id):
            raise KeyError(f'Source soldier not found: {source_soldier_id}')
        if not self.store.get_soldier(target_soldier_id):
            raise KeyError(f'Target soldier not found: {target_soldier_id}')
        return self.store.create_handoff(
            source_soldier_id=source_soldier_id,
            target_soldier_id=target_soldier_id,
            selected_items=selected_items,
            leader_note=leader_note,
            acceptance_criteria=acceptance_criteria,
        )

    async def dispatch_handoff(self, handoff_id: str, *, approved_by_human: bool) -> HandoffPacket:
        if not approved_by_human:
            raise PermissionError('Cross-session handoff requires explicit human approval')
        packet = self.store.get_handoff(handoff_id)
        if packet is None:
            raise KeyError(f'Handoff not found: {handoff_id}')
        src = self.store.get_soldier(packet.source_soldier_id)
        dst = self.store.get_soldier(packet.target_soldier_id)
        if dst is None:
            raise KeyError(f'Target soldier not found: {packet.target_soldier_id}')

        if not dst.active_in_scope:
            raise ValueError('目标士兵已离开当前指挥范围')
        summary_msg = self._handoff_message(packet, src.name if src else packet.source_soldier_id)
        active = dst.harness in self._adapters
        dispatched, claimed = self.store.deliver_handoff(packet.id, summary_msg, mailbox=not active)
        if not claimed:
            return dispatched
        if active:
            self._background(self._execute_handoff(dispatched, summary_msg))
        await self._emit({'type': 'handoff_dispatched', 'handoff': dispatched.to_dict(), 'target_soldier': dst.to_dict()})
        return dispatched

    @staticmethod
    def _handoff_message(packet, source_name):
        bullet_text = '\n'.join(f'- {x}' for x in packet.selected_items)
        return (
            f"来自 {source_name} 的已拍板交接包：\n"
            f"{bullet_text}\n"
            f"领导备注：{packet.leader_note or '按优先级处理'}\n"
            f"验收标准：{packet.acceptance_criteria or '修复完成后回报结果'}"
        )

    async def _execute_handoff(self, packet, message):
        if not self.store.advance_handoff(packet.id, 'approved_queued', 'dispatching'):
            return
        try:
            await self.dispatch_task(packet.target_soldier_id, message)
        except (Exception, asyncio.CancelledError):
            self.store.advance_handoff(packet.id, 'dispatching', 'dispatch_failed')
            raise
        self.store.advance_handoff(packet.id, 'dispatching', 'approved_dispatched')

    def resume_queued_handoffs(self):
        for packet in self.store.queued_handoffs():
            if self.store.get_soldier(packet.target_soldier_id).harness in self._adapters:
                src = self.store.get_soldier(packet.source_soldier_id)
                message = self._handoff_message(packet, src.name if src else packet.source_soldier_id)
                self._background(self._execute_handoff(packet, message))

    async def update_settings(self, patch: dict) -> dict:
        updated = self.store.update_settings(patch)
        self.arbitrator.set_mode(str(updated['arbitration_mode']))
        self.arbitrator.set_focus_mode(bool(updated['focus_mode']))
        self.commander.update_config(
            CommanderConfig(
                backend=str(updated['commander_backend']),
                model=str(updated['commander_model']),
                base_url=str(updated['commander_base_url']),
                cli_session_id=str(updated['commander_cli_session_id']),
            )
        )
        await self._emit({'type': 'settings_updated', 'settings': updated})
        return updated

    async def handle_voice_command(self, text: str, *, decision_id=None, soldier_id=None) -> dict:
        soldiers = [s.to_dict() for s in self.store.list_soldiers(active_only=True)]
        intent = self.commander.parse_intent(text, soldiers)

        if intent.action == 'change_permission':
            if not intent.target_soldier_id:
                return {'ok': False, 'intent': intent.action, 'speech_text': '没听清要修改哪位士兵的权限，请再说一次名字。'}
            updated = await self.set_permission_mode(intent.target_soldier_id, str(intent.params['mode']))
            return {
                'ok': True,
                'intent': intent.action,
                'soldier': updated.to_dict(),
                'speech_text': f"好的，已将{updated.name}的权限调整为 {updated.permission_mode}。",
            }

        if intent.action == 'resolve_decision':
            pending = [item for status in ('pending', 'deferred') for item in self.store.list_inbox(status=status)
                       if item.kind == 'permission']
            if not pending:
                return {'ok': False, 'intent': intent.action, 'speech_text': '当前收件箱已经清空，没有待拍板项。'}
            if decision_id is not None or soldier_id is not None:
                pending = [i for i in pending if i.id == decision_id and i.soldier_id == soldier_id]
            if len(pending) != 1:
                return {'ok': False, 'intent': intent.action, 'speech_text': '请先打开要处理的审批，再选择操作。'}
            top = pending[0]
            opt = str(intent.params.get('option', 'A'))
            resolved = await self.resolve_inbox_item(top.id, option_key=opt)
            if resolved.status != 'resolved':
                return {'ok': True, 'intent': intent.action, 'item': resolved.to_dict(),
                        'speech_text': f"{resolved.visual_card.get('action', '')}。{resolved.visual_card.get('impact', '')}"}
            return {
                'ok': True,
                'intent': intent.action,
                'item': resolved.to_dict(),
                'speech_text': f"收到，已按选项 {opt} 拍板处理「{top.title}」。",
            }

        if intent.action == 'switch_arbitration':
            mode = str(intent.params['mode'])
            updated = await self.update_settings({'arbitration_mode': mode})
            label = '严格排队模式' if mode == 'strict_queue' else '优先级插播模式'
            return {'ok': True, 'intent': intent.action, 'settings': updated, 'speech_text': f'已切换为{label}。'}

        if intent.action == 'switch_focus':
            focus = bool(intent.params['focus_mode'])
            updated = await self.update_settings({'focus_mode': focus})
            return {
                'ok': True,
                'intent': intent.action,
                'settings': updated,
                'speech_text': '已开启专注模式，仅播报提权和阻塞。' if focus else '已关闭专注模式，恢复正常汇报播报。',
            }

        if intent.action == 'approve_handoff':
            if not intent.source_soldier_id or not intent.target_soldier_id:
                return {'ok': False, 'intent': intent.action, 'speech_text': '请说明从哪位士兵转交给哪位士兵。'}
            # Pull latest report findings from source soldier if available
            reports = [i for i in self.store.list_inbox(status='pending') if i.soldier_id == intent.source_soldier_id]
            findings = reports[0].visual_card.get('findings', []) if reports else []
            indices = intent.params.get('indices') or list(range(len(findings)))
            selected = [
                str(findings[idx].get('title', findings[idx]))
                for idx in indices
                if 0 <= idx < len(findings)
            ] or [f'来自 {intent.source_soldier_id} 的指定事项']
            pkt = self.draft_handoff(
                source_soldier_id=intent.source_soldier_id,
                target_soldier_id=intent.target_soldier_id,
                selected_items=selected,
                leader_note=text,
            )
            dispatched = await self.dispatch_handoff(pkt.id, approved_by_human=True)
            if reports:
                await self.resolve_inbox_item(reports[0].id, option_key='handoff', note=f'转交至 {dispatched.target_soldier_id}')
            return {
                'ok': True,
                'intent': intent.action,
                'handoff': dispatched.to_dict(),
                'speech_text': f'已拍板生成交接包，将 {len(selected)} 条事项转发给目标士兵处理。',
            }

        if intent.action == 'dispatch_task' and intent.target_soldier_id:
            if self._adapters.get(self.store.get_soldier(intent.target_soldier_id).harness):
                self.start_background_dispatch(intent.target_soldier_id, str(intent.params.get('instruction', text)))
                res = {'status': 'started_background'}
            else:
                res = await self.dispatch_task(intent.target_soldier_id, str(intent.params.get('instruction', text)))
            s = self.store.get_soldier(intent.target_soldier_id)
            return {
                'ok': True,
                'intent': intent.action,
                'result': res,
                'speech_text': f"已把真实任务派发给{s.name if s else '目标士兵'}，运行完成或需要提权时会自动向您汇报。",
            }

        pending = [i.to_dict() for i in self.store.list_inbox(status='pending')]
        if self.commander.config.backend == 'antigravity_cli':
            _, sid = parse_external_session_id(self.commander.config.cli_session_id, default_harness='antigravity')
            target = next((s for s in soldiers if s['harness'] == 'antigravity' and s['external_session_id'] == sid), None)
            if target:
                await self.dispatch_task(target['id'], text)
                return {'ok': True, 'intent': 'discuss', 'commander_backend': 'antigravity_cli',
                        'speech_text': '讨论已投递至所选 Antigravity 会话，答复将通过收件箱返回。'}
        reply = await self.commander.discuss(
            text,
            soldiers=soldiers,
            pending_inbox=pending,
            providers=self.providers,
            voice_store=self.voice_store,
            app_settings=self.app_settings,
        )
        return {
            'ok': True,
            'intent': 'discuss',
            'commander_backend': self.commander.config.backend,
            'speech_text': reply,
        }
