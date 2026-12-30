import langchain_anthropic
import langchain_google_genai
import langchain_openai
import pytest
from model_server import ModelServer

from earlyblip import llm

SCHEMA = {'type': 'object', 'properties': {'terms': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['terms']}

VENDORS = {'anthropic': (langchain_anthropic, 'ChatAnthropic'), 'openai': (langchain_openai, 'ChatOpenAI'),
           'google': (langchain_google_genai, 'ChatGoogleGenerativeAI')}


@pytest.fixture()
def api(monkeypatch):
    """Point every vendor at one stand-in server and collect the call log."""
    calls = []
    monkeypatch.setattr(llm, '_record', lambda *args, **kw: calls.append((args, kw)))
    llm.chat_model.cache_clear()
    for key in llm.KEYS.values():
        monkeypatch.setenv(key, 'k')

    def point(provider, server):
        package, cls = VENDORS[provider]
        real = getattr(package, cls)
        monkeypatch.setattr(package, cls, lambda **kw: real(**{**kw, 'base_url': server.url, 'max_retries': 0}))
    yield point, calls
    llm.chat_model.cache_clear()


@pytest.mark.parametrize('provider', ['anthropic', 'openai', 'google'])
def test_every_provider_returns_checked_json(api, monkeypatch, provider):
    monkeypatch.setitem(llm.TIERS, 'reason', [(provider, 'test-model')])
    with ModelServer({'terms': ['bun']}) as server:
        api[0](provider, server)
        data, meta = llm.complete('prompt', SCHEMA)
    assert data == {'terms': ['bun']}
    assert (meta['provider'], meta['input_tokens'], meta['output_tokens']) == (provider, 100, 20)
    assert 'tools' not in server.requests[0][2]


def test_fallback_answers_when_the_first_provider_declines(api):
    with ModelServer({'terms': []}, stop='refusal') as first, ModelServer({'terms': ['zig']}) as second:
        api[0]('anthropic', first)
        api[0]('openai', second)
        data, meta = llm.complete('prompt', SCHEMA, tier='reason')
    assert data == {'terms': ['zig']} and meta['provider'] == 'openai'
    assert [args[2] for args, _ in api[1]] == [False, True]


def test_cost_uses_list_prices(api):
    with ModelServer({'terms': []}) as server:
        api[0]('anthropic', server)
        _, meta = llm.complete('prompt', SCHEMA, tier='fast')
    assert meta['cost_usd'] == pytest.approx((100 * 0.10 + 20 * 0.50) / 1e6)


def test_missing_key_is_named(api, monkeypatch):
    monkeypatch.delenv('ANTHROPIC_API_KEY')
    with pytest.raises(llm.LLMError, match='ANTHROPIC_API_KEY is not set'):
        llm.complete('prompt', SCHEMA, tier='fast')
