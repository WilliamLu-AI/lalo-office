"""Local SQLite persistence for Lalo Command Center (zero external DB dependencies)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import sqlite3
import time
import uuid

VOICE_POOL: list[dict[str, object]] = [
    {'id': 'voice_a', 'label': '音色 A · 沉稳男声', 'pitch': 0.92, 'rate': 1.02, 'color': '#181615'},
    {'id': 'voice_b', 'label': '音色 B · 清亮女声', 'pitch': 1.16, 'rate': 1.05, 'color': '#15803D'},
    {'id': 'voice_c', 'label': '音色 C · 干练中音', 'pitch': 1.02, 'rate': 1.08, 'color': '#E13B2D'},
    {'id': 'voice_d', 'label': '音色 D · 温和知性', 'pitch': 1.08, 'rate': 0.98, 'color': '#2563EB'},
    {'id': 'voice_e', 'label': '音色 E · 朗润低音', 'pitch': 0.86, 'rate': 1.00, 'color': '#7C3AED'},
]

ROLE_NAME_TEMPLATES: list[tuple[str, str]] = [
    ('优化', '优化 · 阿明'),
    ('性能', '优化 · 阿明'),
    ('新功能', '新功能 · 小澈'),
    ('开发', '开发 · 小澈'),
    ('审查', '审查 · 老周'),
    ('review', '审查 · 老周'),
    ('测试', '测试 · 小岚'),
    ('后端', '后端 · 阿泽'),
    ('前端', '前端 · 沐阳'),
]

FALLBACK_NAMES = ['阿明', '小澈', '老周', '小岚', '阿泽', '沐阳', '知行', '清言']

VALID_HARNESSES = {'codex', 'claude', 'antigravity', 'opensource'}
VALID_PERMISSIONS = {'standard', 'readonly', 'bypass'}
VALID_ARBITRATION = {'priority_interrupt', 'strict_queue'}
VALID_COMMANDER_BACKENDS = {'api', 'opensource', 'codex_cli', 'claude_cli', 'antigravity_cli'}

DEFAULT_SETTINGS: dict[str, object] = {
    'arbitration_mode': 'priority_interrupt',
    'focus_mode': False,
    'commander_backend': 'api',
    'commander_model': '',
    'commander_base_url': '',
    'commander_cli_session_id': '',
    'tts_backend': 'lalo',
    'asr_backend': 'lalo',
    'auto_worktree': True,
}


@dataclass
class Soldier:
    id: str
    external_session_id: str
    harness: str
    name: str
    role: str
    voice_id: str
    voice_label: str
    permission_mode: str = 'standard'
    repo_path: str = ''
    worktree_path: str = ''
    branch_name: str = ''
    status: str = 'idle'
    active_in_scope: bool = True
    metadata: dict = field(default_factory=dict)
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class InboxItem:
    id: str
    soldier_id: str
    priority: str
    kind: str
    title: str
    speech_text: str
    visual_card: dict = field(default_factory=dict)
    options: list[dict] = field(default_factory=list)
    status: str = 'pending'
    decision: dict = field(default_factory=dict)
    created_at: float = 0.0
    resolved_at: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HandoffPacket:
    id: str
    source_soldier_id: str
    target_soldier_id: str
    selected_items: list[str]
    leader_note: str = ''
    acceptance_criteria: str = ''
    status: str = 'draft'
    approved_by_human: bool = False
    created_at: float = 0.0
    dispatched_at: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class CommandStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS soldiers (
                    id TEXT PRIMARY KEY,
                    external_session_id TEXT NOT NULL,
                    harness TEXT NOT NULL,
                    name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    voice_id TEXT NOT NULL,
                    voice_label TEXT NOT NULL,
                    permission_mode TEXT NOT NULL DEFAULT 'standard',
                    repo_path TEXT NOT NULL DEFAULT '',
                    worktree_path TEXT NOT NULL DEFAULT '',
                    branch_name TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'idle',
                    active_in_scope INTEGER NOT NULL DEFAULT 1,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS inbox_items (
                    id TEXT PRIMARY KEY,
                    soldier_id TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    speech_text TEXT NOT NULL,
                    visual_card_json TEXT NOT NULL DEFAULT '{}',
                    options_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending',
                    decision_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    resolved_at REAL
                );
                CREATE TABLE IF NOT EXISTS handoff_packets (
                    id TEXT PRIMARY KEY,
                    source_soldier_id TEXT NOT NULL,
                    target_soldier_id TEXT NOT NULL,
                    selected_items_json TEXT NOT NULL DEFAULT '[]',
                    leader_note TEXT NOT NULL DEFAULT '',
                    acceptance_criteria TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'draft',
                    approved_by_human INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    dispatched_at REAL
                );
                CREATE TABLE IF NOT EXISTS agent_inbox (
                    id TEXT PRIMARY KEY,
                    soldier_id TEXT NOT NULL,
                    message TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'queued',
                    created_at REAL NOT NULL,
                    acked_at REAL
                );
                CREATE TABLE IF NOT EXISTS chat_deliveries (
                    soldier_id TEXT NOT NULL, message_id TEXT NOT NULL,
                    original TEXT NOT NULL, delivery TEXT NOT NULL, created_at REAL NOT NULL,
                    PRIMARY KEY(soldier_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS native_queue_receipts (
                    soldier_id TEXT NOT NULL, message_id TEXT NOT NULL, thread TEXT NOT NULL,
                    original TEXT NOT NULL, path TEXT NOT NULL, offset INTEGER NOT NULL,
                    turn_id TEXT NOT NULL DEFAULT '', receipt TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(soldier_id, message_id)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS native_pending_input
                    ON native_queue_receipts(thread, original) WHERE turn_id='';
                CREATE TABLE IF NOT EXISTS chat_replies (
                    soldier_id TEXT NOT NULL, message_id TEXT NOT NULL, reply TEXT NOT NULL,
                    PRIMARY KEY(soldier_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS chat_voice_inputs (
                    soldier_id TEXT NOT NULL, message_id TEXT NOT NULL, duration REAL,
                    PRIMARY KEY(soldier_id, message_id)
                );
                CREATE TABLE IF NOT EXISTS kv_settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                """
            )

            conn.execute("INSERT OR IGNORE INTO kv_settings VALUES ('last_seen_at', ?)", (json.dumps(time.time()),))
            if 'replied_at' not in {r[1] for r in conn.execute('PRAGMA table_info(chat_replies)')}:
                conn.execute('ALTER TABLE chat_replies ADD COLUMN replied_at REAL')

    def claim_chat_message(self, soldier_id, message_id, text, *, voice=False, duration=None):
        with self._connect() as conn:
            result = conn.execute("INSERT OR IGNORE INTO chat_deliveries VALUES (?, ?, ?, 'unconfirmed', ?)",
                                  (soldier_id, message_id, text, time.time()))
            if result.rowcount and voice:
                conn.execute('INSERT INTO chat_voice_inputs VALUES (?,?,?)', (soldier_id, message_id, duration))
            return result.rowcount == 1

    def chat_delivery(self, soldier_id, message_id):
        with self._connect() as conn:
            return dict(conn.execute("SELECT message_id, original, delivery FROM chat_deliveries "
                                     "WHERE soldier_id=? AND message_id=?", (soldier_id, message_id)).fetchone())

    def set_chat_delivery(self, soldier_id, message_id, delivery):
        with self._connect() as conn:
            conn.execute("UPDATE chat_deliveries SET delivery=? WHERE soldier_id=? AND message_id=?",
                         (delivery, soldier_id, message_id))

    def reserve_native(self, soldier, message, thread, original, path):
        with self._connect() as conn:
            return conn.execute("INSERT OR IGNORE INTO native_queue_receipts "
                                "(soldier_id,message_id,thread,original,path,offset) VALUES (?,?,?,?,?,?)",
                                (soldier, message, thread, original, str(path), path.stat().st_size)).rowcount == 1

    def native_pending(self, soldier):
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT q.*, d.created_at FROM native_queue_receipts q JOIN chat_deliveries d USING(soldier_id,message_id) WHERE soldier_id=?", (soldier,))]

    def acknowledge_native(self, soldier, message, receipt):
        with self._connect() as conn:
            conn.execute("UPDATE native_queue_receipts SET receipt=? WHERE soldier_id=? AND message_id=?",
                         (receipt, soldier, message))
            conn.execute("UPDATE chat_deliveries SET delivery='native_queued' WHERE soldier_id=? AND message_id=?",
                         (soldier, message))

    def progress_native(self, soldier, message, offset, turn):
        with self._connect() as conn:
            conn.execute("UPDATE native_queue_receipts SET offset=?,turn_id=? WHERE soldier_id=? AND message_id=?",
                         (offset, turn, soldier, message))
            if turn:
                conn.execute("UPDATE chat_deliveries SET delivery='delivered' WHERE soldier_id=? AND message_id=?",
                             (soldier, message))

    def finish_native(self, soldier, message, answer, delivery):
        with self._connect() as conn:
            conn.execute("DELETE FROM native_queue_receipts WHERE soldier_id=? AND message_id=?", (soldier, message))
            conn.execute("INSERT OR REPLACE INTO chat_replies VALUES (?,?,?,?)", (soldier, message, answer, time.time()))
            conn.execute("UPDATE chat_deliveries SET delivery=? WHERE soldier_id=? AND message_id=?",
                         (delivery, soldier, message))

    def save_chat_reply(self, soldier_id, message_id, reply, delivery='delivered'):
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO chat_replies VALUES (?, ?, ?, ?)", (soldier_id, message_id, reply, time.time()))
            conn.execute("UPDATE chat_deliveries SET delivery=? WHERE soldier_id=? AND message_id=?",
                         (delivery, soldier_id, message_id))

    def mark_seen(self, ts=None):
        ts = time.time() if ts is None else ts
        with self._connect() as conn:
            conn.execute("UPDATE kv_settings SET value_json=? WHERE key='last_seen_at' "
                         "AND CAST(value_json AS REAL) < ?", (json.dumps(ts), ts))

    def catch_up_snapshot(self, since_ts=None, scope='since_last_seen', soldier_id=None):
        now = time.time()
        seen = self.get_settings()['last_seen_at']
        since = seen if since_ts is None else since_ts
        if scope == 'all':
            since = 0
        decisions, failed, completed, running = [], [], [], []
        with self._connect() as conn:
            conn.execute('BEGIN')
            agents = {row['id']: row for row in conn.execute(
                'SELECT id,name,status FROM soldiers WHERE active_in_scope=1 AND (? IS NULL OR id=?)',
                (soldier_id, soldier_id))}
            if soldier_id and soldier_id not in agents:
                raise ValueError('分身已移出指挥范围')
            for agent in agents.values():
                if agent['status'] == 'running':
                    running.append({'soldier_id': agent['id'], 'name': agent['name'], 'title': '运行中'})
            for row in conn.execute(
                "SELECT id,soldier_id,title,kind,created_at,visual_card_json FROM inbox_items "
                "WHERE (kind='permission' AND status='pending') OR "
                "(kind IN ('report','error') AND created_at>? AND created_at<=?) ORDER BY created_at DESC",
                (since, now)):
                sid = row['soldier_id']
                if sid not in agents:
                    continue
                card = json.loads(row['visual_card_json'])
                group = {'permission': decisions, 'error': failed, 'report': completed}[row['kind']]
                group.append({'item_id': row['id'], 'soldier_id': sid, 'name': agents[sid]['name'],
                              'title': row['title'], 'has_diff': bool(card.get('diff_summary')), 'detail': str(card.get('summary') or card.get('impact') or '')[:240],
                              'created_at': row['created_at']})
            report_times = {(item['soldier_id'], item['detail']): item['created_at']
                            for item in completed + failed}
            for row in conn.execute(
                "SELECT soldier_id,message_id,delivery,substr(reply,1,240) AS summary, "
                "coalesce(replied_at,created_at) AS stamp FROM chat_deliveries JOIN chat_replies "
                "USING(soldier_id,message_id) WHERE delivery IN ('delivered','failed','unconfirmed') "
                "AND coalesce(replied_at,created_at)>? AND coalesce(replied_at,created_at)<=? ORDER BY stamp DESC",
                (since, now)):
                sid = row['soldier_id']
                if sid not in agents:
                    continue
                group = completed if row['delivery'] == 'delivered' else failed
                # A single Codex turn may produce both a report with a diff and a direct reply.
                reported = report_times.get((sid, row['summary']))
                if reported and abs(reported - row['stamp']) < 5:
                    continue
                group.append({'message_id': row['message_id'], 'soldier_id': sid, 'name': agents[sid]['name'],
                              'title': row['summary'], 'created_at': row['stamp']})
        for group in (completed, failed):
            group.sort(key=lambda item: item['created_at'], reverse=True)
        new_decisions = sum(item['created_at'] > since for item in decisions)
        return dict(since_ts=since, generated_at=now, away_seconds=max(0, int(now - since)),
                    pending_decisions=decisions, failed_updates=failed, completed_updates=completed,
                    running_soldiers=running, new_decisions=new_decisions,
                    has_updates=bool(new_decisions or failed or completed))

    def companion_history(self):
        with self._connect() as conn:
            rows = conn.execute(
                'SELECT d.soldier_id, d.message_id, d.original, d.delivery, d.created_at, r.reply, r.replied_at, '
                "CASE WHEN v.message_id IS NOT NULL THEN 'voice' ELSE 'text' END input_mode, v.duration "
                'FROM chat_deliveries d JOIN soldiers s ON s.id=d.soldier_id '
                'LEFT JOIN chat_voice_inputs v ON v.soldier_id=d.soldier_id AND v.message_id=d.message_id '
                'LEFT JOIN chat_replies r ON r.soldier_id=d.soldier_id AND r.message_id=d.message_id '
                'WHERE s.active_in_scope=1 ORDER BY d.created_at DESC LIMIT 100'
            ).fetchall()
            reports = conn.execute(
                'SELECT i.* FROM inbox_items i JOIN soldiers s ON s.id=i.soldier_id '
                'WHERE s.active_in_scope=1 ORDER BY i.created_at DESC LIMIT 100'
            ).fetchall()
            return {'messages': [dict(row) for row in reversed(rows)],
                    'reports': [self._row_to_inbox(row).to_dict() for row in reports]}

    def recent_chat_deliveries(self, soldier_id):
        with self._connect() as conn:
            rows = conn.execute("SELECT d.message_id, original, delivery, r.reply FROM chat_deliveries d "
                                "LEFT JOIN chat_replies r USING (soldier_id, message_id) WHERE d.soldier_id=? "
                                "ORDER BY created_at DESC LIMIT 80", (soldier_id,)).fetchall()
            return [{k: row[k] for k in row.keys() if row[k] is not None} for row in reversed(rows)]

    def _row_to_soldier(self, row: sqlite3.Row) -> Soldier:
        return Soldier(
            id=row['id'],
            external_session_id=row['external_session_id'],
            harness=row['harness'],
            name=row['name'],
            role=row['role'],
            voice_id=row['voice_id'],
            voice_label=row['voice_label'],
            permission_mode=row['permission_mode'],
            repo_path=row['repo_path'],
            worktree_path=row['worktree_path'],
            branch_name=row['branch_name'],
            status=row['status'],
            active_in_scope=bool(row['active_in_scope']),
            metadata=json.loads(row['metadata_json'] or '{}'),
            created_at=row['created_at'],
            updated_at=row['updated_at'],
        )

    def _row_to_inbox(self, row: sqlite3.Row) -> InboxItem:
        return InboxItem(
            id=row['id'],
            soldier_id=row['soldier_id'],
            priority=row['priority'],
            kind=row['kind'],
            title=row['title'],
            speech_text=row['speech_text'],
            visual_card=json.loads(row['visual_card_json'] or '{}'),
            options=json.loads(row['options_json'] or '[]'),
            status=row['status'],
            decision=json.loads(row['decision_json'] or '{}'),
            created_at=row['created_at'],
            resolved_at=row['resolved_at'],
        )

    def _row_to_handoff(self, row: sqlite3.Row) -> HandoffPacket:
        return HandoffPacket(
            id=row['id'],
            source_soldier_id=row['source_soldier_id'],
            target_soldier_id=row['target_soldier_id'],
            selected_items=json.loads(row['selected_items_json'] or '[]'),
            leader_note=row['leader_note'],
            acceptance_criteria=row['acceptance_criteria'],
            status=row['status'],
            approved_by_human=bool(row['approved_by_human']),
            created_at=row['created_at'],
            dispatched_at=row['dispatched_at'],
        )

    def _pick_auto_name(self, role: str, existing_names: set[str]) -> str:
        low = role.lower()
        base = ''
        for keyword, candidate in ROLE_NAME_TEMPLATES:
            if keyword in role or keyword in low:
                base = candidate
                break
        if not base:
            short_role = (role.strip() or '任务')[:6]
            for fn in FALLBACK_NAMES:
                candidate = f'{short_role} · {fn}'
                if candidate not in existing_names:
                    return candidate
            base = f'{short_role} · 士兵'
        if base not in existing_names:
            return base
        idx = 2
        while f'{base} {idx}' in existing_names:
            idx += 1
        return f'{base} {idx}'

    def _pick_voice(self, used_voice_ids: set[str], preferred_voice_id: str | None = None) -> tuple[str, str]:
        if preferred_voice_id:
            for v in VOICE_POOL:
                if v['id'] == preferred_voice_id:
                    return str(v['id']), str(v['label'])
        for v in VOICE_POOL:
            if v['id'] not in used_voice_ids:
                return str(v['id']), str(v['label'])
        chosen = VOICE_POOL[len(used_voice_ids) % len(VOICE_POOL)]
        return str(chosen['id']), str(chosen['label'])

    def enroll_soldier(
        self,
        *,
        harness: str,
        role: str,
        name: str = '',
        external_session_id: str = '',
        permission_mode: str = 'standard',
        repo_path: str = '',
        worktree_path: str = '',
        branch_name: str = '',
        voice_id: str | None = None,
        metadata: dict | None = None,
    ) -> Soldier:
        h = harness.strip().lower()
        if h not in VALID_HARNESSES:
            raise ValueError(f'Unsupported harness: {harness}')
        pm = permission_mode.strip().lower()
        if pm not in VALID_PERMISSIONS:
            raise ValueError(f'Unsupported permission_mode: {permission_mode}')

        existing = self.list_soldiers(active_only=False)
        existing_names = {s.name for s in existing}
        used_voices = {s.voice_id for s in existing if s.active_in_scope}

        final_name = name.strip() if name and name.strip() else self._pick_auto_name(role, existing_names)
        v_id, v_label = self._pick_voice(used_voices, voice_id)
        now = time.time()
        sid = f'sol_{uuid.uuid4().hex[:10]}'
        ext_id = external_session_id.strip() or f'{h}-{uuid.uuid4().hex[:8]}'

        soldier = Soldier(
            id=sid,
            external_session_id=ext_id,
            harness=h,
            name=final_name,
            role=role.strip() or '通用开发',
            voice_id=v_id,
            voice_label=v_label,
            permission_mode=pm,
            repo_path=repo_path,
            worktree_path=worktree_path,
            branch_name=branch_name,
            status='idle',
            active_in_scope=True,
            metadata=metadata or {},
            created_at=now,
            updated_at=now,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO soldiers (
                    id, external_session_id, harness, name, role, voice_id, voice_label,
                    permission_mode, repo_path, worktree_path, branch_name, status,
                    active_in_scope, metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    soldier.id, soldier.external_session_id, soldier.harness, soldier.name,
                    soldier.role, soldier.voice_id, soldier.voice_label, soldier.permission_mode,
                    soldier.repo_path, soldier.worktree_path, soldier.branch_name, soldier.status,
                    1, json.dumps(soldier.metadata, ensure_ascii=False), now, now,
                ),
            )
        return soldier

    def list_soldiers(self, active_only: bool = True) -> list[Soldier]:
        sql = 'SELECT * FROM soldiers'
        if active_only:
            sql += ' WHERE active_in_scope = 1'
        sql += ' ORDER BY created_at ASC'
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._row_to_soldier(r) for r in rows]

    def get_soldier(self, soldier_id: str) -> Soldier | None:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM soldiers WHERE id = ?', (soldier_id,)).fetchone()
        return self._row_to_soldier(row) if row else None

    def find_soldier_by_name_or_id(self, query: str) -> Soldier | None:
        q = query.strip().lower()
        if not q:
            return None
        soldiers = self.list_soldiers(active_only=False)
        for s in soldiers:
            if s.id.lower() == q or s.name.lower() == q:
                return s
        for s in soldiers:
            compact_name = s.name.replace(' ', '').replace('·', '').lower()
            compact_q = q.replace(' ', '').replace('·', '')
            if compact_q in compact_name or compact_q in s.role.lower():
                return s
        return None

    def update_soldier(self, soldier_id: str, **fields) -> Soldier:
        soldier = self.get_soldier(soldier_id)
        if soldier is None:
            raise KeyError(f'Soldier not found: {soldier_id}')

        allowed = {
            'name', 'role', 'voice_id', 'voice_label', 'permission_mode',
            'repo_path', 'worktree_path', 'branch_name', 'status', 'active_in_scope', 'metadata',
        }
        updates = {}
        for k, v in fields.items():
            if k not in allowed or v is None:
                continue
            if k == 'permission_mode' and v not in VALID_PERMISSIONS:
                raise ValueError(f'Invalid permission_mode: {v}')
            if k == 'voice_id':
                vid, vlabel = self._pick_voice(set(), str(v))
                updates['voice_id'] = vid
                updates['voice_label'] = vlabel
                continue
            if k == 'active_in_scope':
                updates['active_in_scope'] = 1 if v else 0
                continue
            if k == 'metadata':
                updates['metadata_json'] = json.dumps(v, ensure_ascii=False)
                continue
            updates[k] = v

        if not updates:
            return soldier

        updates['updated_at'] = time.time()
        set_clause = ', '.join(f'{k} = ?' for k in updates)
        params = list(updates.values()) + [soldier_id]
        with self._connect() as conn:
            conn.execute(f'UPDATE soldiers SET {set_clause} WHERE id = ?', params)
        updated = self.get_soldier(soldier_id)
        assert updated is not None
        return updated

    def set_active_scope(self, soldier_id: str, active: bool) -> Soldier:
        return self.update_soldier(soldier_id, active_in_scope=active)

    def create_inbox_item(
        self,
        *,
        soldier_id: str,
        priority: str,
        kind: str,
        title: str,
        speech_text: str,
        visual_card: dict | None = None,
        options: list[dict] | None = None,
    ) -> InboxItem:
        now = time.time()
        item = InboxItem(
            id=f'inb_{uuid.uuid4().hex[:10]}',
            soldier_id=soldier_id,
            priority=priority,
            kind=kind,
            title=title,
            speech_text=speech_text,
            visual_card=visual_card or {},
            options=options or [],
            status='pending',
            decision={},
            created_at=now,
            resolved_at=None,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO inbox_items (
                    id, soldier_id, priority, kind, title, speech_text,
                    visual_card_json, options_json, status, decision_json, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.id, item.soldier_id, item.priority, item.kind, item.title, item.speech_text,
                    json.dumps(item.visual_card, ensure_ascii=False),
                    json.dumps(item.options, ensure_ascii=False),
                    item.status, '{}', now, None,
                ),
            )
        return item

    def list_inbox(self, status: str | None = 'pending') -> list[InboxItem]:
        sql = 'SELECT * FROM inbox_items'
        params: list[object] = []
        if status is not None:
            sql += ' WHERE status = ?'
            params.append(status)
        sql += " ORDER BY CASE priority WHEN 'P0' THEN 0 WHEN 'P1' THEN 1 ELSE 2 END, created_at ASC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_inbox(r) for r in rows]

    def get_inbox_item(self, item_id: str) -> InboxItem | None:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM inbox_items WHERE id = ?', (item_id,)).fetchone()
        return self._row_to_inbox(row) if row else None

    def resolve_inbox_item(self, item_id: str, decision: dict, status: str = 'resolved') -> InboxItem:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                'UPDATE inbox_items SET status = ?, decision_json = ?, resolved_at = ? WHERE id = ? AND status IN ("pending","deferred")',
                (status, json.dumps(decision, ensure_ascii=False), now, item_id),
            )
        item = self.get_inbox_item(item_id)
        if item is None:
            raise KeyError(f'Inbox item not found: {item_id}')
        return item

    def create_handoff(
        self,
        *,
        source_soldier_id: str,
        target_soldier_id: str,
        selected_items: list[str],
        leader_note: str = '',
        acceptance_criteria: str = '',
    ) -> HandoffPacket:
        now = time.time()
        packet = HandoffPacket(
            id=f'hnd_{uuid.uuid4().hex[:10]}',
            source_soldier_id=source_soldier_id,
            target_soldier_id=target_soldier_id,
            selected_items=list(selected_items),
            leader_note=leader_note,
            acceptance_criteria=acceptance_criteria,
            status='draft',
            approved_by_human=False,
            created_at=now,
            dispatched_at=None,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO handoff_packets (
                    id, source_soldier_id, target_soldier_id, selected_items_json,
                    leader_note, acceptance_criteria, status, approved_by_human, created_at, dispatched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    packet.id, packet.source_soldier_id, packet.target_soldier_id,
                    json.dumps(packet.selected_items, ensure_ascii=False),
                    packet.leader_note, packet.acceptance_criteria, packet.status, 0, now, None,
                ),
            )
        return packet

    def get_handoff(self, handoff_id: str) -> HandoffPacket | None:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM handoff_packets WHERE id = ?', (handoff_id,)).fetchone()
        return self._row_to_handoff(row) if row else None

    def list_handoffs(self) -> list[HandoffPacket]:
        with self._connect() as conn:
            rows = conn.execute('SELECT * FROM handoff_packets ORDER BY created_at DESC LIMIT 50').fetchall()
        return [self._row_to_handoff(r) for r in rows]

    def deliver_handoff(self, handoff_id: str, message: str, *, mailbox: bool) -> tuple[HandoffPacket, bool]:
        now = time.time()
        with self._connect() as conn:
            status = 'approved_dispatched' if mailbox else 'approved_queued'
            updated = conn.execute(
                "UPDATE handoff_packets SET status=?, approved_by_human=1, dispatched_at=? "
                "WHERE id=? AND status='draft'", (status, now, handoff_id),
            )
            row = conn.execute('SELECT * FROM handoff_packets WHERE id=?', (handoff_id,)).fetchone()
            if row is None:
                raise KeyError(f'Handoff not found: {handoff_id}')
            packet = self._row_to_handoff(row)
            if updated.rowcount and mailbox:
                payload = json.dumps({'type': 'handoff', 'handoff': packet.to_dict()}, ensure_ascii=False)
                conn.execute(
                    "INSERT INTO agent_inbox (id,soldier_id,message,payload_json,status,created_at) "
                    "VALUES (?,?,?,?,'queued',?)",
                    (f'msg_{uuid.uuid4().hex}', packet.target_soldier_id, message, payload, now),
                )
            return packet, bool(updated.rowcount)

    def advance_handoff(self, handoff_id: str, previous: str, status: str) -> bool:
        with self._connect() as conn:
            return bool(conn.execute("UPDATE handoff_packets SET status=? WHERE id=? AND status=?",
                                     (status, handoff_id, previous)).rowcount)

    def queued_handoffs(self) -> list[HandoffPacket]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM handoff_packets WHERE status='approved_queued' ORDER BY created_at").fetchall()
            return [self._row_to_handoff(row) for row in rows]

    def push_agent_inbox(self, soldier_id: str, message: str, payload: dict | None = None) -> dict:
        mid = f'msg_{uuid.uuid4().hex[:10]}'
        now = time.time()
        data = payload or {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_inbox (id, soldier_id, message, payload_json, status, created_at, acked_at)
                VALUES (?, ?, ?, ?, 'queued', ?, NULL)
                """,
                (mid, soldier_id, message, json.dumps(data, ensure_ascii=False), now),
            )
        return {'id': mid, 'soldier_id': soldier_id, 'message': message, 'payload': data, 'status': 'queued', 'created_at': now}

    def pop_agent_inbox(self, soldier_id: str, mark_delivered: bool = True) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_inbox WHERE soldier_id = ? AND status IN ('queued', 'delivered') ORDER BY created_at ASC",
                (soldier_id,),
            ).fetchall()
            if mark_delivered and rows:
                ids = [r['id'] for r in rows]
                placeholders = ','.join('?' for _ in ids)
                conn.execute(f"UPDATE agent_inbox SET status = 'delivered' WHERE id IN ({placeholders})", ids)
        return [
            {
                'id': r['id'],
                'soldier_id': r['soldier_id'],
                'message': r['message'],
                'payload': json.loads(r['payload_json'] or '{}'),
                'status': 'delivered' if mark_delivered else r['status'],
                'created_at': r['created_at'],
            }
            for r in rows
        ]

    def ack_agent_inbox(self, soldier_id: str, message_ids: list[str]) -> int:
        if not message_ids:
            return 0
        now = time.time()
        placeholders = ','.join('?' for _ in message_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE agent_inbox SET status = 'acked', acked_at = ? WHERE soldier_id = ? AND id IN ({placeholders})",
                [now, soldier_id, *message_ids],
            )
            return cur.rowcount

    def get_settings(self) -> dict[str, object]:
        result = dict(DEFAULT_SETTINGS)
        with self._connect() as conn:
            rows = conn.execute('SELECT key, value_json FROM kv_settings').fetchall()
        for r in rows:
            result[r['key']] = json.loads(r['value_json'])
        return result

    def update_settings(self, patch: dict[str, object]) -> dict[str, object]:
        current = self.get_settings()
        if 'arbitration_mode' in patch and patch['arbitration_mode'] not in VALID_ARBITRATION:
            raise ValueError(f"Invalid arbitration_mode: {patch['arbitration_mode']}")
        if 'commander_backend' in patch and patch['commander_backend'] not in VALID_COMMANDER_BACKENDS:
            raise ValueError(f"Invalid commander_backend: {patch['commander_backend']}")
        with self._connect() as conn:
            for k, v in patch.items():
                if k in DEFAULT_SETTINGS:
                    current[k] = v
                    conn.execute(
                        'INSERT INTO kv_settings (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json',
                        (k, json.dumps(v, ensure_ascii=False)),
                    )
        return current
