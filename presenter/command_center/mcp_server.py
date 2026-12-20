"""Local Lalo MCP Server (Heard-inspired lightweight reporting & async inbox protocol)."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .hub import CommandHub

MCP_TOOLS = [
    {
        'name': 'lalo_report',
        'description': 'Report task milestone, review findings, or completion status to Lalo Decision Inbox and trigger proactive voice briefing.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'soldier_id': {'type': 'string'},
                'status': {'type': 'string', 'enum': ['working', 'done', 'failed']},
                'title': {'type': 'string'},
                'summary': {'type': 'string'},
                'findings': {'type': 'array', 'items': {'type': 'object'}},
                'diff_summary': {'type': 'object'},
            },
            'required': ['soldier_id', 'title', 'summary'],
        },
    },
    {
        'name': 'lalo_ask_decision',
        'description': 'Escalate a permission or architectural decision to the leader with audiovisual A/B/C/D options.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'soldier_id': {'type': 'string'},
                'action': {'type': 'string'},
                'impact': {'type': 'string'},
                'options': {'type': 'array', 'items': {'type': 'object'}},
            },
            'required': ['soldier_id', 'action'],
        },
    },
    {
        'name': 'lalo_get_decision',
        'description': 'Read the current status and final answer for an escalated decision.',
        'inputSchema': {'type': 'object', 'properties': {'soldier_id': {'type': 'string'}, 'item_id': {'type': 'string'}},
                        'required': ['soldier_id', 'item_id']},
    },
    {
        'name': 'lalo_inbox',
        'description': 'Fetch pending instructions and human-approved HandoffPackets queued for this soldier.',
        'inputSchema': {
            'type': 'object',
            'properties': {'soldier_id': {'type': 'string'}},
            'required': ['soldier_id'],
        },
    },
    {
        'name': 'lalo_inbox_ack',
        'description': 'Acknowledge receipt of inbox messages so they are not redelivered.',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'soldier_id': {'type': 'string'},
                'message_ids': {'type': 'array', 'items': {'type': 'string'}},
            },
            'required': ['soldier_id', 'message_ids'],
        },
    },
]


class LocalLaloMcpServer:
    """Lightweight JSON-RPC 2.0 MCP Server mounted on HTTP (/api/command/mcp) or stdio."""

    def __init__(self, hub: CommandHub):
        self.hub = hub

    async def handle_jsonrpc(self, request: dict) -> dict:
        req_id = request.get('id')
        method = request.get('method', '')
        params = request.get('params') or {}

        if method == 'initialize':
            return {
                'jsonrpc': '2.0',
                'id': req_id,
                'result': {
                    'protocolVersion': '2025-03-26',
                    'serverInfo': {'name': 'lalo-command-mcp', 'version': '0.1.0'},
                    'capabilities': {'tools': {}},
                },
            }

        if method == 'tools/list':
            return {'jsonrpc': '2.0', 'id': req_id, 'result': {'tools': MCP_TOOLS}}

        if method == 'tools/call':
            name = params.get('name', '')
            args = params.get('arguments') or {}
            try:
                structured = await self._call_tool(name, args)
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'result': {
                        'isError': False,
                        'content': [{'type': 'text', 'text': str(structured.get('message', 'ok'))}],
                        'structuredContent': structured,
                    },
                }
            except Exception as exc:
                return {
                    'jsonrpc': '2.0',
                    'id': req_id,
                    'result': {
                        'isError': True,
                        'content': [{'type': 'text', 'text': str(exc)}],
                    },
                }

        return {
            'jsonrpc': '2.0',
            'id': req_id,
            'error': {'code': -32601, 'message': f'Unknown MCP method: {method}'},
        }

    async def _call_tool(self, name: str, args: dict) -> dict:
        soldier_id = str(args.get('soldier_id', '')).strip()
        if not soldier_id:
            raise ValueError('soldier_id is required')

        if name == 'lalo_report':
            status = str(args.get('status') or 'done')
            title = str(args.get('title') or '阶段汇报')
            summary = str(args.get('summary') or '')
            findings = args.get('findings') or []
            diff_summary = args.get('diff_summary') or {}
            if status == 'working':
                self.hub.store.update_soldier(soldier_id, status='running')
                return {'ok': True, 'message': 'status updated to running'}
            item = await self.hub.submit_stage_report(
                soldier_id=soldier_id,
                title=title,
                summary=summary,
                findings=findings,
                diff_summary=diff_summary,
                priority='P0' if status == 'failed' else 'P1',
            )
            return {'ok': True, 'message': f'report queued ({item.id})', 'item': item.to_dict()}

        if name == 'lalo_ask_decision':
            item = await self.hub.submit_permission_request(
                soldier_id=soldier_id,
                action=str(args.get('action') or '请求人工决策'),
                impact=str(args.get('impact') or '等待领导拍板'),
                options=args.get('options'),
            )
            return {'ok': True, 'message': f'decision escalated ({item.id})', 'item': item.to_dict()}

        if name == 'lalo_get_decision':
            item = self.hub.store.get_inbox_item(str(args.get('item_id', '')))
            if not item or item.soldier_id != soldier_id or item.kind != 'permission':
                raise ValueError('Decision not found')
            return {'ok': True, 'status': item.status, 'decision': item.decision, 'message': item.status}

        if name == 'lalo_inbox':
            messages = self.hub.store.pop_agent_inbox(soldier_id, mark_delivered=True)
            return {'ok': True, 'message': f'{len(messages)} message(s)', 'messages': messages}

        if name == 'lalo_inbox_ack':
            ids = list(args.get('message_ids') or [])
            acked = self.hub.store.ack_agent_inbox(soldier_id, ids)
            return {'ok': True, 'message': f'acked {acked}', 'acked': acked}

        raise ValueError(f'Unknown tool: {name}')
