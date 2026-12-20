"""Display language for the game. Keep protocol values and player data intact."""
import html
import json
import os
import re
from contextvars import ContextVar
from pathlib import Path

LANGUAGES = {
    'zh': ('zh-CN', 'Chinese'), 'en': ('en-US', 'English'),
    'ja': ('ja-JP', 'Japanese'), 'ko': ('ko-KR', 'Korean'),
    'es': ('es-ES', 'Spanish'), 'fr': ('fr-FR', 'French'),
}
MESSAGES = json.loads(Path(__file__).with_name('messages.json').read_text('utf-8-sig'))
language = ContextVar('office_language', default='zh')


def select(headers):
    preference = os.getenv('LALO_GAME_LANG') or headers.get('accept-language', '')
    code = re.split('[-_,;]', preference.strip().lower())[0]
    language.set(code if code in LANGUAGES else 'zh')


def locale():
    return LANGUAGES[language.get()][0]


def translate(key, *args):
    value = MESSAGES.get(key, {}).get(language.get(), key)
    return value.format(*args) if args else value


def prompt(text):
    if language.get() == 'zh':
        return text
    name = LANGUAGES[language.get()][1]
    return (text.replace('的中文聊天', f'的{name}聊天')
            .replace('用中文简短汇报', f'用{name}简短汇报')
            .replace('用中文简答', f'用{name}简答')
            .replace('写中文演示文档', f'写{name}演示文档') +
            f'\nUse {name} for all speech and player-facing text. Keep names, identifiers, '
            'tool arguments and quoted task instructions intact.')


def page(source):
    """Translate only static HTML, before any player data or scripts are inserted."""
    if language.get() == 'zh':
        return source
    source = source.replace('Codex 来汇报',translate('Codex 来汇报'))
    source = source.replace('lang="zh-CN"', f'lang="{locale()}"')
    # Match static text and accessibility labels, never executable script bodies.
    markup, separator, script = source.partition('<script')
    def localize(match):
        prefix, label = match.groups()
        return prefix + html.escape(translate(label))
    markup = re.sub(r'(aria-label="|title="|>)([^"<>]*[一-鿿][^"<>]*)', localize, markup)
    return markup + separator + script


def config():
    messages = {k: row[language.get()] for k, row in MESSAGES.items()} if language.get() != 'zh' else {}
    if not messages:
        return ''
    return '<script>window.officeMessages=' + json.dumps(messages).replace('<', r'\u003c') + '</script>'
