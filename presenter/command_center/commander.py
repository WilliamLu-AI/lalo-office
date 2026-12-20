"""L2 Pluggable Commander Agent supporting API, open-source models, and CLI sessions."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
import httpx
from .speech import sanitize_for_speech
from .store import VALID_COMMANDER_BACKENDS


@dataclass
class CommanderConfig:
    backend: str = 'api'  # api | opensource | codex_cli | claude_cli | antigravity_cli
    model: str = ''
    base_url: str = ''
    cli_session_id: str = ''

    def __post_init__(self) -> None:
        if self.backend not in VALID_COMMANDER_BACKENDS:
            raise ValueError(f'Unsupported commander backend: {self.backend}')

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ParsedIntent:
    action: str  # change_permission | resolve_decision | approve_handoff | switch_arbitration | dispatch_task | discuss
    raw_text: str
    target_soldier_id: str | None = None
    source_soldier_id: str | None = None
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


_CHINESE_NUMS = {'一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5}


def _match_soldier(text: str, soldiers: list[dict], exclude_id: str | None = None) -> dict | None:
    compact_text = text.replace(' ', '').replace('·', '').lower()
    best = None
    best_score = 0
    for s in soldiers:
        if exclude_id and s['id'] == exclude_id:
            continue
        name = str(s.get('name', ''))
        role = str(s.get('role', ''))
        harness = str(s.get('harness', ''))
        parts = [p.strip() for p in re.split(r'[·\s\-_/]+', name) if p.strip()]
        candidates = [name.replace(' ', '').replace('·', ''), role] + parts
        score = 0
        for cand in candidates:
            c = cand.lower()
            if len(c) >= 2 and c in compact_text:
                score = max(score, len(c) * 10)
        if harness and len(harness) >= 3 and harness.lower() in compact_text:
            score = max(score, len(harness))
        if score > best_score:
            best = s
            best_score = score
    return best


class CommanderBrain:
    """L2 Orchestrator brain: parses leader voice/text intent and builds dual-track payloads."""

    def __init__(self, config: CommanderConfig | None = None):
        self.config = config or CommanderConfig()

    def update_config(self, config: CommanderConfig) -> None:
        self.config = config

    def parse_intent(self, text: str, soldiers: list[dict]) -> ParsedIntent:
        raw = (text or '').strip()
        low = raw.lower()

        # 1. Arbitration / Focus mode switch
        if any(k in raw for k in ('严格排队', '排队模式')) or 'strict_queue' in low:
            return ParsedIntent(action='switch_arbitration', raw_text=raw, params={'mode': 'strict_queue'})
        if any(k in raw for k in ('优先级插播', '插播模式', '允许插话')) or 'priority_interrupt' in low:
            return ParsedIntent(action='switch_arbitration', raw_text=raw, params={'mode': 'priority_interrupt'})
        if '专注模式' in raw or 'focus' in low:
            enabled = not any(k in raw for k in ('关闭', '取消', '退出', 'off'))
            return ParsedIntent(action='switch_focus', raw_text=raw, params={'focus_mode': enabled})

        # 2. Dynamic permission change (e.g., "帮我把优化阿明的权限改成 bypass")
        if any(k in low for k in ('bypass', '只读', 'readonly', '标准权', '标准审批', '改权限', '权限改', '撤回')):
            mode = 'standard'
            if 'bypass' in low and not any(k in raw for k in ('撤回', '关闭', '取消')):
                mode = 'bypass'
            elif '只读' in raw or 'readonly' in low:
                mode = 'readonly'
            target = _match_soldier(raw, soldiers)
            if target is None and len(soldiers) == 1:
                target = soldiers[0]
            return ParsedIntent(
                action='change_permission',
                raw_text=raw,
                target_soldier_id=target['id'] if target else None,
                params={'mode': mode},
            )

        # 3. Cross-session handoff approval (e.g., "把老周前两条转给小澈改")
        if any(k in raw for k in ('转给', '转交', '交给', '发给')) and len(soldiers) >= 2:
            split_match = re.search(r'(转给|转交|交给|发给)', raw)
            left_part = raw[: split_match.start()] if split_match else raw
            right_part = raw[split_match.end() :] if split_match else raw
            src = _match_soldier(left_part, soldiers)
            dst = _match_soldier(right_part, soldiers, exclude_id=src['id'] if src else None)

            indices: list[int] = []
            m_first = re.search(r'前([一两二三四五\d]+)条', raw)
            if m_first:
                token = m_first.group(1)
                count = _CHINESE_NUMS.get(token, int(token) if token.isdigit() else 2)
                indices = list(range(count))
            else:
                nums = re.findall(r'第\s*([一两二三四五\d]+)', raw)
                for n in nums:
                    val = _CHINESE_NUMS.get(n, int(n) if n.isdigit() else 0)
                    if val > 0:
                        indices.append(val - 1)
            return ParsedIntent(
                action='approve_handoff',
                raw_text=raw,
                source_soldier_id=src['id'] if src else None,
                target_soldier_id=dst['id'] if dst else None,
                params={'indices': indices},
            )

        # 4. Permission / decision option selection (e.g., "选 A", "允许这一次", "拒绝")
        opt_match = re.search(r'(?:选|选择|执行|拍板)\s*([A-Da-d1-4])', raw)
        if opt_match:
            key = opt_match.group(1).upper()
            key_map = {'1': 'A', '2': 'B', '3': 'C', '4': 'D'}
            return ParsedIntent(
                action='resolve_decision',
                raw_text=raw,
                params={'option': key_map.get(key, key)},
            )
        if re.fullmatch(r'[A-Da-d]', raw):
            return ParsedIntent(action='resolve_decision', raw_text=raw, params={'option': raw.upper()})
        if any(k in raw for k in ('允许这一次', '允许本次', '同意执行', '确认执行')):
            return ParsedIntent(action='resolve_decision', raw_text=raw, params={'option': 'A'})
        if any(k in raw for k in ('同类放行', '本会话放行')):
            return ParsedIntent(action='resolve_decision', raw_text=raw, params={'option': 'B'})
        if any(k in raw for k in ('拒绝', '换方案', '不要执行')):
            return ParsedIntent(action='resolve_decision', raw_text=raw, params={'option': 'C'})

        # 5. Direct task dispatch to a named soldier (or sole active soldier when command verb used)
        target = _match_soldier(raw, soldiers)
        dispatch_verbs = ('让', '派', '给', '通知', '叫', '继续', '帮我', '执行', '检查', '问一下', '看看')
        if target is None and len(soldiers) == 1 and any(k in raw for k in dispatch_verbs):
            target = soldiers[0]
        if target and any(k in raw for k in dispatch_verbs):
            return ParsedIntent(
                action='dispatch_task',
                raw_text=raw,
                target_soldier_id=target['id'],
                params={'instruction': raw},
            )

        return ParsedIntent(
            action='discuss',
            raw_text=raw,
            target_soldier_id=target['id'] if target else None,
            params={'message': raw},
        )

    async def discuss(
        self,
        text: str,
        *,
        soldiers: list[dict],
        pending_inbox: list[dict],
        providers=None,
        voice_store=None,
        app_settings=None,
    ) -> str:
        """Real Commander LLM/open-source discussion reply grounded in current soldiers & inbox."""
        sys_prompt = (
            '你是 Lalo 指挥中枢的总管（统领 Agent）。用简洁口语中文与领导探讨下一步决策，不超过 120 字。'
            '不要编造未发生的执行结果。\n'
            f'当前活跃士兵：{[{k: s.get(k) for k in ("name", "harness", "role", "status", "permission_mode")} for s in soldiers]}\n'
            f'当前待拍板事项：{[i.get("title") for i in pending_inbox[:5]]}'
        )
        messages = [
            {'role': 'system', 'content': sys_prompt},
            {'role': 'user', 'content': text},
        ]

        if self.config.backend in ('codex_cli', 'claude_cli'):
            from ..claude import ClaudeContext
            from ..codex import CodexContext, resolve_binary
            from ..settings import Settings
            settings = app_settings or Settings()
            source = self.config.cli_session_id.strip()
            if not source:
                return '请先在统领设置中指定 CLI 会话 ID。'
            messages[0]['content'] += ' 请返回 JSON，speech 为答复，blockId 和 advanceTo 均为 null。'
            if self.config.backend == 'codex_cli':
                context = CodexContext(resolve_binary(settings.get('CODEX_BINARY') or 'codex'),
                                       proxy=settings.get('CODEX_PROXY'))
            else:
                context = ClaudeContext(settings.get('CLAUDE_COMMAND') or 'claude', source=source)
            try:
                if self.config.backend == 'codex_cli':
                    await context.start(source)
                answer = await context.answer(messages)
                return sanitize_for_speech(answer['speech'], max_chars=240)
            finally:
                await context.close()

        if self.config.backend == 'antigravity_cli':
            return '请登记所选 Antigravity 会话并连接 MCP 邮箱。'
        if self.config.backend == 'opensource' and not (self.config.base_url and self.config.model):
            return '请配置开源模型的服务地址和模型名。'

        # Open-source OpenAI-compatible local/self-hosted model
        if self.config.backend == 'opensource' and self.config.base_url and self.config.model:
            url = self.config.base_url.rstrip('/') + '/chat/completions'
            async with httpx.AsyncClient(timeout=45) as client:
                resp = await client.post(
                    url,
                    json={'model': self.config.model, 'messages': messages, 'stream': False, 'max_tokens': 300},
                )
                resp.raise_for_status()
                if resp.content:
                    data = resp.json()
                    content = data.get('choices', [{}])[0].get('message', {}).get('content', '').strip()
                    if content:
                        return sanitize_for_speech(content, max_chars=240)

            return '开源模型未返回文本。'

        # Real Lalo configured active LLM profile (voice_store -> e.g. DeepSeek)
        if providers is not None and voice_store is not None:
            runtime = None
            try:
                from ..model_adapters.voice import VoiceProviders
                from ..settings import Settings

                runtime = await VoiceProviders(providers, app_settings or Settings(), voice_store.resolve()).init()
                model = self.config.model or runtime.settings.get('OPENAI_MODEL')
                result = await runtime.completion(
                    'OPENAI',
                    {'model': model, 'messages': messages, 'stream': False, 'max_tokens': 300},
                )
                content = result.get('choices', [{}])[0].get('message', {}).get('content', '').strip()
                if content:
                    return sanitize_for_speech(content, max_chars=240)
            except Exception:
                pass
            finally:
                if runtime is not None:
                    await runtime.close()

        # Fallback to base Lalo .env LLM provider
        if providers is not None:
            try:
                model = self.config.model or providers.s.get('OPENAI_MODEL', 'qwen-flash')
                result = await providers.completion(
                    'OPENAI',
                    {'model': model, 'messages': messages, 'stream': False, 'max_tokens': 300},
                )
                content = result.get('choices', [{}])[0].get('message', {}).get('content', '').strip()
                if content:
                    return sanitize_for_speech(content, max_chars=240)
            except Exception:
                pass

        return f'已记录你的想法「{sanitize_for_speech(text, 80)}」。如需我直接行动，可指明士兵名字（如“让 codex 检查…”）或在右上角配置真实统领模型。'

    @staticmethod
    def build_permission_payload(
        *,
        soldier: dict,
        action: str,
        impact: str,
        options: list[dict] | None = None,
    ) -> tuple[str, dict, list[dict]]:
        opts = options or [
            {'key': 'A', 'label': '仅允许这一次执行', 'desc': '执行完当前动作后自动恢复标准审批', 'recommended': True},
            {'key': 'B', 'label': '本会话同类操作放行', 'desc': f"仅限 {soldier.get('branch_name') or '当前工作区'} 内自动放行", 'recommended': False},
            {'key': 'C', 'label': '拒绝并要求更换方案', 'desc': '禁止本次操作，要求士兵改用更安全方案', 'recommended': False},
            {'key': 'D', 'label': '展开查看完整命令详情', 'desc': '查看具体指令与文件影响范围后再拍板', 'recommended': False},
        ]
        keys = [o.get('key') if isinstance(o, dict) else None for o in opts]
        if any(not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,20}', k) for k in keys) or len(keys) != len(set(keys)):
            raise ValueError('审批选项需要唯一的字母、数字、下划线或短横线标识')
        clean_action = sanitize_for_speech(action, max_chars=90)
        clean_impact = sanitize_for_speech(impact, max_chars=110)
        speech_text = f"老板，{soldier['name']}需要您拍板授权：{clean_action}。{clean_impact}选项 A 允许本次、B 同类放行、C 拒绝，您选哪个？"
        if options:
            labels = '，'.join(f"{o['key']} {o.get('label', '')}" for o in opts)
            speech_text = f"{soldier['name']}请求审批：{clean_action}。{clean_impact}。{labels}"
        visual_card = {
            'card_type': 'permission_prompt',
            'soldier_id': soldier['id'],
            'soldier_name': soldier['name'],
            'harness': soldier['harness'],
            'branch': soldier.get('branch_name') or '本地工作区',
            'voice_label': soldier.get('voice_label', ''),
            'permission_mode': soldier.get('permission_mode', 'standard'),
            'action': action,
            'impact': impact,
            'options': opts,
        }
        return speech_text, visual_card, opts

    @staticmethod
    def build_report_payload(
        *,
        soldier: dict,
        title: str,
        summary: str,
        findings: list[dict] | None = None,
        diff_summary: dict | None = None,
    ) -> tuple[str, dict]:
        clean_summary = sanitize_for_speech(summary, max_chars=160)
        speech_text = f"老板，{soldier['name']}向您汇报：{sanitize_for_speech(title, 50)}。{clean_summary}"
        visual_card = {
            'card_type': 'stage_report',
            'soldier_id': soldier['id'],
            'soldier_name': soldier['name'],
            'harness': soldier['harness'],
            'branch': soldier.get('branch_name') or '本地工作区',
            'voice_label': soldier.get('voice_label', ''),
            'title': title,
            'summary': summary,
            'findings': findings or [],
            'diff_summary': diff_summary or {},
        }
        return speech_text, visual_card
