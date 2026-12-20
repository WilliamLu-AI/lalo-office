"""Optional decision connections; secrets share the local encrypted credential store."""
import copy
import re
import uuid
from types import SimpleNamespace
from urllib.parse import urlsplit

JEV_ENDPOINT = 'https://api.typesafe.ai/v1/systemone'
MODELS = {'jev': 'jev-1.14.0', 'aliyun': 'decision-model-preview', 'off': ''}


def connection(settings):
    provider = settings.get('DECISION_PROVIDER') or 'jev'
    if provider not in MODELS:
        raise ValueError('Unsupported decision provider')
    key = settings.get('DECISION_API_KEY') or settings.get('TYPESAFE_API_KEY' if provider == 'jev' else 'DASHSCOPE_API_KEY')
    endpoint = settings.get('DECISION_ENDPOINT') or (JEV_ENDPOINT if provider == 'jev' else '')
    model = settings.get('DECISION_MODEL') or (settings.get('JEV_MODEL') if provider == 'jev' else '') or MODELS[provider]
    return dict(provider=provider, endpoint=endpoint, model=model, apiKey=key)


def validate(value):
    provider = value.get('provider')
    if provider not in MODELS:
        raise ValueError('请选择受支持的决策服务')
    if provider == 'off':
        return
    model, endpoint = value.get('model'), value.get('endpoint')
    if not isinstance(model, str) or not model.strip() or len(model) > 150:
        raise ValueError('请填写决策模型 ID')
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        raise ValueError('请填写完整的决策服务地址')
    parsed = urlsplit(endpoint)
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.port or (provider == 'aliyun' and parsed.path != '/compatible-mode/v1/systemone')):
        raise ValueError('决策服务地址必须为官方 HTTPS System One 地址')
    if provider == 'jev' and endpoint != JEV_ENDPOINT:
        raise ValueError('JEV 使用固定官方地址')
    if provider == 'aliyun' and not re.fullmatch(r'[a-zA-Z0-9_-]+\.(cn-beijing|ap-southeast-1)\.maas\.aliyuncs\.com', parsed.hostname or ''):
        raise ValueError('请填写北京或新加坡业务空间的完整 System One 地址')


def settings_for(settings, value):
    if value is None:
        return settings
    values = dict(settings.values)
    values.update(DECISION_PROVIDER=value['provider'], DECISION_ENDPOINT=value['endpoint'],
                  DECISION_MODEL=value['model'], DECISION_API_KEY=value['apiKey'],
                  TYPESAFE_API_KEY='', DASHSCOPE_API_KEY='', JEV_ENABLED='true')
    return SimpleNamespace(values=values, get=lambda key, default='': values.get(key) or default)


class DecisionConfig:
    def __init__(self, store):
        self.store = store

    def default(self):
        try:
            value = connection(self.store.settings)
        except ValueError:
            value = dict(provider='off', endpoint='', model='', apiKey='')
        if (self.store.settings.get('JEV_ENABLED') or '').lower() in ('0', 'false', 'off'):
            value = dict(provider='off', endpoint='', model='', apiKey='')
        value.pop('apiKey')
        key = 'DECISION_API_KEY' if self.store.settings.get('DECISION_API_KEY') else ('TYPESAFE_API_KEY' if value['provider'] == 'jev' else 'DASHSCOPE_API_KEY')
        return {**value, 'revision': 0, 'secretRef': 'env:' + key}

    def resolve(self):
        value = copy.deepcopy(self.store.get().get('decision') or self.default())
        value['apiKey'] = self.store.secret(value.pop('secretRef', ''))
        return value

    def public(self):
        value = self.resolve()
        value['hasKey'] = bool(value.pop('apiKey'))
        return value

    def save(self, incoming):
        validate(incoming)
        with self.store.connect() as db:
            import json
            db.execute('BEGIN IMMEDIATE')
            state = json.loads(db.execute('SELECT data FROM configuration WHERE id=1').fetchone()[0])
            previous = state.get('decision') or self.default()
            if incoming.get('revision') != previous['revision']:
                raise ValueError('决策配置已更新，请刷新页面后重试')
            key = incoming.get('apiKey')
            changed = any(incoming.get(k) != previous.get(k) for k in ('provider', 'endpoint'))
            if key is None and changed and incoming['provider'] != 'off':
                raise ValueError('更换服务或地址后请重新填写密钥')
            if key is not None and (not isinstance(key, str) or len(key) > 8192):
                raise ValueError('密钥格式不正确')
            ref = previous.get('secretRef', '')
            if key is not None:
                ref = uuid.uuid4().hex
                db.execute('INSERT INTO secrets VALUES (?, ?)', (ref, self.store.cipher.encrypt(key.encode())))
            state['decision'] = {k: incoming[k] for k in ('provider', 'endpoint', 'model')}
            state['decision'].update(revision=previous['revision'] + 1, secretRef=ref)
            db.execute('UPDATE configuration SET data=? WHERE id=1', (json.dumps(state),))
        return self.public()
