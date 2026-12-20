"""Speech sanitizer (Heard-inspired noise stripping) and dual-mode voice arbitration."""
from __future__ import annotations

import re

_FENCED_CODE_RE = re.compile(r'```[\s\S]*?```', re.MULTILINE)
_INLINE_CODE_RE = re.compile(r'`([^`]+)`')
_WIN_PATH_RE = re.compile(r'[A-Za-z]:\\[^\s,，。；;]+')
_UNIX_PATH_RE = re.compile(r'(?<!\w)/(?:[\w.\-]+/){2,}[\w.\-]+')
_MD_HEADING_RE = re.compile(r'^\s*#{1,6}\s*', re.MULTILINE)
_MD_EMPHASIS_RE = re.compile(r'(\*\*|__|\*|~~)')
_WHITESPACE_RE = re.compile(r'\s+')


def sanitize_for_speech(text: str, max_chars: int = 240) -> str:
    """Strip code fences, long filesystem paths, and markdown syntax for spoken TTS."""
    if not text:
        return ''
    cleaned = _FENCED_CODE_RE.sub(' ', text)
    cleaned = _WIN_PATH_RE.sub('相关代码文件', cleaned)
    cleaned = _UNIX_PATH_RE.sub('相关代码文件', cleaned)
    cleaned = _INLINE_CODE_RE.sub(lambda m: '' if ('\\' in m.group(1) or '/' in m.group(1)) else m.group(1), cleaned)
    cleaned = _MD_HEADING_RE.sub('', cleaned)
    cleaned = _MD_EMPHASIS_RE.sub('', cleaned)
    cleaned = _WHITESPACE_RE.sub(' ', cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1].rstrip() + '…'
    return cleaned


class VoiceArbitrator:
    """Dual-mode voice arbitration: priority_interrupt vs strict_queue, plus focus_mode."""

    def __init__(self, mode: str = 'priority_interrupt', focus_mode: bool = False):
        self.mode = mode
        self.focus_mode = focus_mode
        self.busy = False
        self.active_speaker_soldier_id: str | None = None

    def set_mode(self, mode: str) -> None:
        if mode not in ('priority_interrupt', 'strict_queue'):
            raise ValueError(f'Unsupported arbitration mode: {mode}')
        self.mode = mode

    def set_focus_mode(self, enabled: bool) -> None:
        self.focus_mode = bool(enabled)

    def set_busy(self, busy: bool, speaker_soldier_id: str | None = None) -> None:
        self.busy = bool(busy)
        self.active_speaker_soldier_id = speaker_soldier_id if busy else None

    def decide_action(self, *, priority: str, kind: str) -> str:
        """Return one of: speak_now | interrupt_now | queue | silent_queue."""
        is_urgent = priority == 'P0' or kind in ('permission', 'error')

        if self.focus_mode and not is_urgent:
            return 'silent_queue'

        if not self.busy:
            return 'speak_now'

        if self.mode == 'strict_queue':
            return 'queue'

        # priority_interrupt mode
        if is_urgent:
            return 'interrupt_now'
        return 'queue'
