"""Local barracks scanner discovering existing Claude Code, Codex, and Antigravity sessions."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import sqlite3

UUID_RE = re.compile(
    r'([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})'
)
CODEX_URI_RE = re.compile(r'^codex://threads/([^/\s]+)/?$', re.IGNORECASE)


def normalize_windows_path(raw: str) -> str:
    txt = str(raw or '').strip()
    if txt.startswith('\\\\?\\') or txt.startswith('//?/'):
        return txt[4:]
    return txt


def parse_external_session_id(raw: str, default_harness: str = '') -> tuple[str, str]:
    """Normalize URIs like `codex://threads/<uuid>` or `rollout-...-<uuid>` into `(harness, session_id)`."""
    txt = str(raw or '').strip()
    if not txt:
        return default_harness, ''
    m_uri = CODEX_URI_RE.match(txt)
    if m_uri:
        return 'codex', m_uri.group(1)
    if txt.lower().startswith('rollout-'):
        m_uuid = UUID_RE.search(txt)
        if m_uuid:
            return (default_harness or 'codex'), m_uuid.group(1)
    return default_harness, txt


def _clean_title(raw: str, max_len: int = 64) -> str:
    txt = ' '.join(str(raw or '').splitlines()[0:1]).strip() if raw else ''
    txt = re.sub(r'\s+', ' ', txt)
    if len(txt) > max_len:
        return txt[: max_len - 1] + '…'
    return txt


@dataclass
class BarracksCandidate:
    external_session_id: str
    harness: str
    label: str
    path: str
    updated_at: float
    enrolled: bool = False
    title: str = ''
    repo_path: str = ''

    def to_dict(self) -> dict:
        return asdict(self)


class BarracksScanner:
    def __init__(
        self,
        *,
        claude_root: Path | None = None,
        codex_root: Path | None = None,
        codex_home: Path | None = None,
        antigravity_root: Path | None = None,
        limit_per_harness: int = 30,
    ):
        home = Path.home()
        self.claude_root = claude_root if claude_root is not None else (home / '.claude' / 'projects')
        self.codex_root = codex_root if codex_root is not None else (home / '.codex' / 'sessions')
        if codex_home is not None:
            self.codex_home = codex_home
        elif codex_root is not None:
            self.codex_home = codex_root.parent
        else:
            self.codex_home = home / '.codex'
        self.antigravity_root = (
            antigravity_root if antigravity_root is not None else (home / '.gemini' / 'antigravity' / 'brain')
        )
        self.limit_per_harness = limit_per_harness

    def scan(
        self,
        enrolled_external_ids: set[str] | None = None,
        *,
        harness: str = '',
        query: str = '',
    ) -> list[BarracksCandidate]:
        enrolled = enrolled_external_ids or set()
        norm_harness = harness.strip().lower()
        raw_q = query.strip()
        uri_harness, parsed_q = parse_external_session_id(raw_q, default_harness=norm_harness)
        if not norm_harness and raw_q.lower().startswith('codex://'):
            norm_harness = uri_harness
        q = (parsed_q or raw_q).lower()

        found: list[BarracksCandidate] = []
        if not norm_harness or norm_harness == 'claude':
            found.extend(self._scan_jsonl_root(self.claude_root, 'claude', enrolled, query=q))
        if not norm_harness or norm_harness == 'codex':
            found.extend(self._scan_codex(enrolled, query=q))
        if not norm_harness or norm_harness == 'antigravity':
            found.extend(self._scan_antigravity_root(self.antigravity_root, enrolled, query=q))
        found.sort(key=lambda item: item.updated_at, reverse=True)
        return found

    def _latest_codex_state_db(self) -> Path | None:
        if not self.codex_home or not self.codex_home.exists():
            return None
        candidates: list[tuple[int, Path]] = []
        try:
            for p in self.codex_home.glob('state_*.sqlite'):
                if not p.is_file():
                    continue
                suffix = p.stem.removeprefix('state_')
                num = int(suffix) if suffix.isdigit() else -1
                candidates.append((num, p))
        except OSError:
            return None
        if not candidates:
            return None
        candidates.sort(key=lambda pair: (pair[0], pair[1].stat().st_mtime), reverse=True)
        return candidates[0][1]

    def _load_codex_session_index(self) -> dict[str, str]:
        index_path = self.codex_home / 'session_index.jsonl' if self.codex_home else None
        if not index_path or not index_path.is_file():
            return {}
        names: dict[str, str] = {}
        try:
            with index_path.open('r', encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    tid = str(obj.get('id') or '').strip()
                    tname = str(obj.get('thread_name') or '').strip()
                    if tid and tname:
                        names[tid] = tname
        except OSError:
            return {}
        return names

    def _scan_codex(self, enrolled: set[str], *, query: str = '') -> list[BarracksCandidate]:
        db_path = self._latest_codex_state_db()
        if db_path is not None:
            sqlite_res = self._scan_codex_sqlite(db_path, enrolled, query=query)
            if sqlite_res is not None:
                return sqlite_res
        return self._scan_codex_rollout_files(enrolled, query=query)

    def _scan_codex_sqlite(
        self, db_path: Path, enrolled: set[str], *, query: str = ''
    ) -> list[BarracksCandidate] | None:
        session_names = self._load_codex_session_index()
        uri = f'file:{db_path.resolve().as_posix()}?mode=ro'
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            sql = (
                'SELECT id, rollout_path, updated_at, cwd, title, first_user_message '
                'FROM threads WHERE archived = 0 ORDER BY updated_at DESC'
            )
            params: tuple = ()
            if not query:
                sql += ' LIMIT ?'
                params = (self.limit_per_harness,)
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.Error:
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

        out: list[BarracksCandidate] = []
        max_items = 50 if query else self.limit_per_harness
        for r in rows:
            tid = str(r['id'] or '').strip()
            if not tid:
                continue
            clean_cwd = normalize_windows_path(r['cwd'] or '')
            clean_rollout = normalize_windows_path(r['rollout_path'] or '')
            indexed_name = session_names.get(tid, '')
            display_title = _clean_title(indexed_name or r['title'] or r['first_user_message'] or '')
            label = f'{display_title} ({tid[:8]})' if display_title else f'Codex · {tid[:12]}'

            if query:
                haystack = f'{tid} {display_title} {r["title"] or ""} {clean_cwd} {label}'.lower()
                if query not in haystack:
                    continue

            out.append(
                BarracksCandidate(
                    external_session_id=tid,
                    harness='codex',
                    label=label,
                    path=clean_rollout,
                    updated_at=float(r['updated_at'] or 0.0),
                    enrolled=tid in enrolled,
                    title=display_title,
                    repo_path=clean_cwd,
                )
            )
            if len(out) >= max_items:
                break
        return out

    def _scan_codex_rollout_files(self, enrolled: set[str], *, query: str = '') -> list[BarracksCandidate]:
        root = self.codex_root
        if not root or not root.exists():
            return []
        session_names = self._load_codex_session_index()
        files: list[Path] = []
        try:
            for p in root.rglob('*.jsonl'):
                if p.is_file():
                    files.append(p)
        except OSError:
            return []
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        out: list[BarracksCandidate] = []
        max_items = 50 if query else self.limit_per_harness
        for p in files:
            _, sid = parse_external_session_id(p.stem, default_harness='codex')
            display_title = _clean_title(session_names.get(sid, ''))
            short_id = sid[:8] if len(sid) > 12 else sid
            label = f'{display_title} ({short_id})' if display_title else f'{p.parent.name} / {short_id}'
            if query:
                haystack = f'{sid} {p.stem} {display_title} {label}'.lower()
                if query not in haystack:
                    continue
            out.append(
                BarracksCandidate(
                    external_session_id=sid,
                    harness='codex',
                    label=label,
                    path=str(p),
                    updated_at=p.stat().st_mtime,
                    enrolled=sid in enrolled,
                    title=display_title,
                )
            )
            if len(out) >= max_items:
                break
        return out

    def _scan_jsonl_root(
        self, root: Path, harness: str, enrolled: set[str], *, query: str = ''
    ) -> list[BarracksCandidate]:
        if not root or not root.exists():
            return []
        files: list[Path] = []
        try:
            for p in root.rglob('*.jsonl'):
                if p.is_file():
                    files.append(p)
        except OSError:
            return []
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        out: list[BarracksCandidate] = []
        max_items = 50 if query else self.limit_per_harness
        for p in files:
            sid = p.stem
            parent_label = p.parent.name
            label = f'{parent_label} / {sid[:18]}'
            if query:
                haystack = f'{sid} {parent_label} {p}'.lower()
                if query not in haystack:
                    continue
            out.append(
                BarracksCandidate(
                    external_session_id=sid,
                    harness=harness,
                    label=label,
                    path=str(p),
                    updated_at=p.stat().st_mtime,
                    enrolled=sid in enrolled,
                    title=parent_label,
                )
            )
            if len(out) >= max_items:
                break
        return out

    def _scan_antigravity_root(
        self, root: Path, enrolled: set[str], *, query: str = ''
    ) -> list[BarracksCandidate]:
        if not root or not root.exists():
            return []
        dirs: list[Path] = []
        try:
            for p in root.iterdir():
                if p.is_dir() and not p.name.startswith('.'):
                    dirs.append(p)
        except OSError:
            return []
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        out: list[BarracksCandidate] = []
        max_items = 50 if query else self.limit_per_harness
        for d in dirs:
            sid = d.name
            title = ''
            task_md = d / 'task.md'
            if task_md.is_file():
                try:
                    first_line = task_md.read_text(encoding='utf-8', errors='replace').splitlines()[0:1]
                    if first_line:
                        title = _clean_title(first_line[0].lstrip('# ').strip(), max_len=56)
                except OSError:
                    title = ''
            label = f'{title} ({sid[:8]})' if title else f'Antigravity · {sid[:16]}'
            if query:
                haystack = f'{sid} {title} {label}'.lower()
                if query not in haystack:
                    continue
            out.append(
                BarracksCandidate(
                    external_session_id=sid,
                    harness='antigravity',
                    label=label,
                    path=str(d),
                    updated_at=d.stat().st_mtime,
                    enrolled=sid in enrolled,
                    title=title,
                )
            )
            if len(out) >= max_items:
                break
        return out
