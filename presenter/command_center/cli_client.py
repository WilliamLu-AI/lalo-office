"""Headless daemon & pure CLI interactive client for Lalo Command Center."""
from __future__ import annotations

import asyncio
from .hub import CommandHub
from .store import InboxItem


class CommandCliRunner:
    """Pure CLI mode translating the 04 Decision Inbox workflow into compact terminal cards."""

    def __init__(self, hub: CommandHub):
        self.hub = hub

    def render_inbox_card(self, item: InboxItem) -> str:
        soldier = self.hub.store.get_soldier(item.soldier_id)
        who = f'{soldier.name} ({soldier.harness} · {soldier.voice_label})' if soldier else item.soldier_id
        lines = [
            f'┌── [{item.priority}] {who} ──────────────────────────',
            f'│ {item.title}',
            f'│ 播报：{item.speech_text}',
        ]
        if item.options:
            lines.append('│ 候选项：')
            for opt in item.options:
                lines.append(f"│   [{opt.get('key')}] {opt.get('label')} — {opt.get('desc', '')}")
        findings = item.visual_card.get('findings') or []
        if findings:
            lines.append('│ 审查要点：')
            for idx, f in enumerate(findings, 1):
                lines.append(f"│   {idx}. {f.get('title', f)}")
        lines.append('└────────────────────────────────────────────────────')
        return '\n'.join(lines)

    async def execute(self, line: str) -> str:
        text = (line or '').strip()
        if not text:
            return ''

        if text.startswith('/enroll'):
            parts = text.split()
            harness = parts[1] if len(parts) > 1 else 'codex'
            role = parts[2] if len(parts) > 2 else '通用开发'
            name = ' '.join(parts[3:]) if len(parts) > 3 else ''
            s = await self.hub.enroll_soldier(harness=harness, role=role, name=name)
            return f'已录入士兵：{s.name} [{s.harness}] ({s.voice_label}, 权限={s.permission_mode})'

        if text.startswith('/perm'):
            parts = text.split()
            if len(parts) < 3:
                return '用法：/perm <士兵名或ID> <standard|readonly|bypass>'
            target = self.hub.store.find_soldier_by_name_or_id(parts[1])
            if not target:
                return f'未找到士兵：{parts[1]}'
            updated = await self.hub.set_permission_mode(target.id, parts[2])
            return f'已更新 {updated.name} 权限为 {updated.permission_mode}'

        if text.startswith('/mode'):
            parts = text.split()
            mode = parts[1] if len(parts) > 1 else 'priority_interrupt'
            if mode == 'focus':
                await self.hub.update_settings({'focus_mode': True})
                return '已开启专注模式（仅播报 P0 提权/阻塞）'
            await self.hub.update_settings({'arbitration_mode': mode, 'focus_mode': False})
            return f'仲裁模式已切换为：{mode}'

        if text.startswith('/commander'):
            parts = text.split()
            backend = parts[1] if len(parts) > 1 else 'api'
            extra = parts[2] if len(parts) > 2 else ''
            patch = {'commander_backend': backend}
            if backend.endswith('_cli'):
                patch['commander_cli_session_id'] = extra
            else:
                patch['commander_model'] = extra
            await self.hub.update_settings(patch)
            return f'统领者后端已切换为：{backend} ({extra or "default"})'

        if text.startswith('/select'):
            parts = text.split()
            key = (parts[1] if len(parts) > 1 else 'A').upper()
            pending = self.hub.store.list_inbox(status='pending') + self.hub.store.list_inbox(status='deferred')
            if not pending:
                return '当前收件箱已清空，无待拍板项。'
            item = await self.hub.resolve_inbox_item(pending[0].id, option_key=key)
            if item.status != 'resolved':
                return f"{item.visual_card.get('action', '')}\n{item.visual_card.get('impact', '')}"
            return f'已拍板 [{key}]：{item.title}'

        if text.startswith('/status'):
            soldiers = self.hub.store.list_soldiers(active_only=True)
            pending = self.hub.store.list_inbox(status='pending') + self.hub.store.list_inbox(status='deferred')
            rows = [f'活跃士兵 ({len(soldiers)}) · 待拍板 ({len(pending)})']
            for s in soldiers:
                rows.append(f'  - {s.name} [{s.harness}] {s.status} | 权限:{s.permission_mode} | {s.voice_label}')
            return '\n'.join(rows)

        if text.startswith('/inbox'):
            pending = self.hub.store.list_inbox(status='pending') + self.hub.store.list_inbox(status='deferred')
            if not pending:
                return '收件箱已清零。'
            return '\n\n'.join(self.render_inbox_card(item) for item in pending)

        if text.startswith('/handoff'):
            parts = text.split()
            if len(parts) < 3:
                return '用法：/handoff <来源士兵> <目标士兵> [备注]'
            src = self.hub.store.find_soldier_by_name_or_id(parts[1])
            dst = self.hub.store.find_soldier_by_name_or_id(parts[2])
            if not src or not dst:
                return '未找到指定的来源或目标士兵。'
            note = ' '.join(parts[3:]) if len(parts) > 3 else '经 CLI 拍板转发'
            pkt = self.hub.draft_handoff(
                source_soldier_id=src.id,
                target_soldier_id=dst.id,
                selected_items=[note],
                leader_note=note,
            )
            await self.hub.dispatch_handoff(pkt.id, approved_by_human=True)
            return f'已拍板生成交接包 {pkt.id}：{src.name} -> {dst.name}'

        # Fallback: natural-language voice/text command routed through CommanderBrain
        res = await self.hub.handle_voice_command(text)
        return str(res.get('speech_text', '已处理'))

    async def execute_once(self, line):
        output = await self.execute(line)
        tasks = list(self.hub._bg_tasks)
        if tasks:
            await asyncio.gather(*tasks)
        return output

    async def repl(self) -> None:
        print('Lalo CLI 指挥模式已启动（输入 /status, /inbox, /enroll, /perm, /mode, /select, /handoff, /commander 或直接对话；/quit 退出）')
        loop = asyncio.get_running_loop()
        while True:
            try:
                line = await loop.run_in_executor(None, input, 'lalo> ')
            except EOFError:
                break
            if line.strip() in ('/quit', '/exit'):
                break
            out = await self.execute(line)
            if out:
                print(out)
