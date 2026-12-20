"""Send through the owning Codex client's queue and follow the original turn."""
import asyncio
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from uuid import UUID

from .barracks import BarracksScanner, normalize_windows_path


@lru_cache(maxsize=16)
def supports_queue(binary):
    # On Windows shell wrappers cannot safely forward arbitrary message text.
    if os.name == 'nt' and Path(binary).suffix.lower() != '.exe':
        return False
    try:
        result = subprocess.run([binary, 'queue', '--help'], capture_output=True, timeout=5)
        return result.returncode == 0 and all(x in result.stdout for x in (b'--thread', b'--message'))
    except (OSError, subprocess.TimeoutExpired):
        return False


def queue_target(soldier, adapter):
    if not getattr(adapter, 'handshake', False) or soldier.harness != 'codex':
        return None
    try:
        thread = str(UUID(soldier.metadata.get('codex_thread_id') or soldier.external_session_id))
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        db = BarracksScanner(codex_home=home)._latest_codex_state_db()
        if db is None or not supports_queue(adapter.command[0]):
            return None
        with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as conn:
            row = conn.execute('SELECT rollout_path FROM threads WHERE id=? AND archived=0', (thread,)).fetchone()
        if row:
            path = Path(normalize_windows_path(row[0]))
            if path.name.endswith(thread + '.jsonl') and path.is_file():
                return adapter.command[0], thread, path
    except (TypeError, AttributeError, ValueError, OSError, sqlite3.Error):
        pass
    return None


def enqueue(binary, thread, text):
    # A single attempt. The CLI may have committed even if the caller times out.
    proc = subprocess.run([binary, 'queue', '--thread', thread, '--message=' + text],
                          capture_output=True, timeout=15)
    receipt = re.search(rb'Queued message ([0-9a-fA-F-]{36}) for thread ([0-9a-fA-F-]{36})',
                        proc.stdout + proc.stderr)
    if proc.returncode or not receipt or receipt[2].decode().lower() != thread:
        raise RuntimeError('Codex 未确认入队。原文已保留，请先查看原窗口。')
    return str(UUID(receipt[1].decode()))


def read_reply(path, offset, original, turn):
    """Ignore earlier history, tool output, commentary and other users' turns."""
    with Path(path).open('rb') as stream:
        stream.seek(offset)
        for _ in range(128):
            line = stream.readline()
            if not line.endswith(b'\n'):
                break
            offset = stream.tell()
            try:
                record = json.loads(line)
            except (UnicodeError, ValueError):
                continue
            p = record.get('payload') or {}
            if record.get('type') == 'response_item' and p.get('type') == 'message':
                metadata = p.get('internal_chat_message_metadata_passthrough') or {}
                if p.get('role') == 'user' and not turn:
                    body = ''.join(part.get('text', '') for part in p.get('content', [])
                                   if part.get('type') == 'input_text')
                    if body == original:
                        turn = metadata.get('turn_id') or ''
                elif (turn and metadata.get('turn_id') == turn and p.get('role') == 'assistant'
                      and p.get('phase') == 'final_answer'):
                    answer = ''.join(part.get('text', '') for part in p.get('content', [])
                                     if part.get('type') == 'output_text')
                    if answer:
                        return offset, turn, answer
            elif record.get('type') == 'event_msg' and turn and p.get('turn_id') == turn:
                if p.get('type') == 'task_complete' and p.get('last_agent_message'):
                    return offset, turn, p['last_agent_message']
                if p.get('type') in ('turn_aborted', 'task_complete'):
                    return offset, turn, ''
    return offset, turn, None


class NativeChatQueue:
    def __init__(self, hub):
        self.hub = hub
        self.tasks = {}
        self.sending = set()

    async def target(self, soldier):
        return await asyncio.to_thread(queue_target, soldier, self.hub._adapters.get(soldier.harness))

    def follow(self, entry):
        key = entry['soldier_id'], entry['message_id']
        if key in self.sending:
            return
        if key not in self.tasks:
            task = self.hub._background(self._follow(entry))
            self.tasks[key] = task
            task.add_done_callback(lambda _: self.tasks.pop(key, None))
        return self.tasks[key]

    async def _follow(self, entry):
        store = self.hub.store
        soldier, message = entry['soldier_id'], entry['message_id']
        path, offset, turn = entry['path'], entry['offset'], entry['turn_id']
        original = store.chat_delivery(soldier, message)['original']
        while time.time() < entry['created_at'] + 24 * 3600:
            try:
                pos, matched, answer = await asyncio.to_thread(read_reply, path, offset, original, turn)
            except OSError:
                await asyncio.sleep(5)
                continue
            if answer is not None:
                state = 'delivered' if answer else 'failed'
                answer = answer or '原窗口已结束本轮，没有返回回复。'
                store.finish_native(soldier, message, answer, state)
                await self.hub.notify_chat_updated(soldier)
                return
            if pos != offset or matched != turn:
                store.progress_native(soldier, message, pos, matched)
                if matched and not turn:
                    await self.hub.notify_chat_updated(soldier)
                offset, turn = pos, matched
            await asyncio.sleep(0.6)
        # Stop polling without resubmitting a message the desktop might still consume.
        store.finish_native(soldier, message, '回复跟踪已超时，请查看 Codex 原窗口。', 'reply_unconfirmed')
        await self.hub.notify_chat_updated(soldier)
