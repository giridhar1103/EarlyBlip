"""LLM adapter, built on LangChain chat models. Sends each prompt to the model provider set for its tier.

Source text is untrusted: no call is given any tools, and every call asks for schema-constrained JSON. Which
provider answered is recorded in ops.llm_call for operators only; nothing public names a model.
"""
import json
import os
import time
from functools import lru_cache


# Tiers, not model names, are what the rest of the code asks for. Later entries are fallbacks.
TIERS = {
    'fast': [('anthropic', 'claude-haiku-5-5')],                 # bulk labeling: one consistent teacher
    'reason': [('anthropic', 'claude-sonnet-5-6'), ('openai', 'gpt-6.2-sol'),
               ('google', 'gemini-3.8-flash')],                  # answers and briefs
    'strong': [('anthropic', 'claude-opus-5-6')],                # reference labels and judging
    'mid': [('anthropic', 'claude-sonnet-5-6')],                 # teacher candidate
}
KEYS = {'anthropic': 'ANTHROPIC_API_KEY', 'openai': 'OPENAI_API_KEY', 'google': 'GOOGLE_API_KEY'}
# Dollars per million tokens (input, output), for the cost column of ops.llm_call.
PRICES = {'claude-haiku-5-5': (0.10, 0.50), 'claude-sonnet-5-6': (2, 10), 'claude-opus-5-6': (4, 20)}
MAX_TOKENS = 16000
UNUSABLE = {'refusal', 'content_filter', 'safety', 'prohibited_content', 'max_tokens', 'length',
            'model_context_window_exceeded', 'schema_enforcement_failed'}


class LLMError(RuntimeError):
    pass


@lru_cache(maxsize=32)
def chat_model(provider, model, timeout):
    """Vendor packages take seconds to load, so only the one in use is imported, at its first call."""
    key = os.environ.get(KEYS[provider])
    if not key:
        raise LLMError(f'{KEYS[provider]} is not set')
    args = {'model': model, 'api_key': key, 'timeout': timeout, 'max_tokens': MAX_TOKENS, 'max_retries': 1}
    if provider == 'anthropic':
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(**args)
    if provider == 'openai':
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(**args)
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(**args)


def _ask(provider, model, prompt, schema, timeout):
    options = {'method': 'json_schema', 'include_raw': True}
    if provider == 'openai':
        options['strict'] = True
    llm = chat_model(provider, model, timeout).with_structured_output({'title': 'reply', **_strict(schema)}, **options)
    try:
        out = llm.invoke(prompt)
    except Exception as exc:  # each vendor SDK has its own error classes
        raise LLMError(f'{type(exc).__name__}: {str(exc)[:300]}') from exc
    reply = out['raw']
    stop = str(reply.response_metadata.get('stop_reason') or reply.response_metadata.get('finish_reason') or '').lower()
    if stop in UNUSABLE:
        raise LLMError(f'unusable reply: {stop}')
    data = out['parsed'] if out['parsed'] is not None else _parse_json(reply.text)
    usage = reply.usage_metadata or {}
    tokens = usage.get('input_tokens'), usage.get('output_tokens')
    price = PRICES.get(model)
    cost = sum((n or 0) * p for n, p in zip(tokens, price)) / 1e6 if price else None
    return data, {'input_tokens': tokens[0], 'output_tokens': tokens[1], 'cost_usd': cost}


def _parse_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0]
    return json.loads(text)


def _strict(schema):
    """Strict output schemas require every property to be required and no extras."""
    if isinstance(schema, dict):
        out = {k: _strict(v) for k, v in schema.items()}
        if out.get('type') == 'object' and 'properties' in out:
            out['required'] = list(out['properties'])
            out['additionalProperties'] = False
        return out
    if isinstance(schema, list):
        return [_strict(v) for v in schema]
    return schema


def _error_kind(text):
    t = text.lower()
    if 'limit' in t or '429' in t or 'rate' in t or 'overloaded' in t:
        return 'rate_limit'
    if 'timeout' in t or 'timed out' in t:
        return 'timeout'
    if 'validated' in t or 'valid' in t or 'json' in t or 'schema' in t:
        return 'invalid_output'
    return 'error'


def _record(tier, purpose, ok, seconds, provider, model, depth, usage=None, error=None):
    """Best-effort telemetry; a logging failure never fails the call."""
    try:
        from .db import connect
        usage = usage or {}
        with connect() as conn:
            conn.execute('''INSERT INTO ops.llm_call (tier, purpose, ok, seconds, input_tokens, output_tokens, cost_usd,
                            error_kind, fallback_depth, provider, model) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                         (tier, purpose, ok, round(seconds, 2), usage.get('input_tokens'), usage.get('output_tokens'),
                          usage.get('cost_usd'), _error_kind(error) if error else None, depth, provider, model))
    except Exception:
        pass


def complete(prompt, schema, tier='reason', validate=None, timeout=240, purpose='other'):
    """Return (data, meta). Tries each provider in the tier; validation failures count as failures."""
    errors = []
    for depth, (provider, model) in enumerate(TIERS[tier]):
        started = time.monotonic()
        try:
            data, usage = _ask(provider, model, prompt, schema, timeout)
            if validate:
                data = validate(data)
            seconds = time.monotonic() - started
            _record(tier, purpose, True, seconds, provider, model, depth, usage)
            return data, {'provider': provider, 'model': model, 'seconds': round(seconds, 1), **usage}
        except (LLMError, ValueError, KeyError, TypeError) as exc:
            message = f'{type(exc).__name__}: {str(exc)[:200]}'
            _record(tier, purpose, False, time.monotonic() - started, provider, model, depth, error=message)
            errors.append(f'{provider}: {message}')
    raise LLMError(' | '.join(errors))


def with_backoff(fn, log=print, attempts=4, first_wait=90):
    """Retry a batch through temporary rate limits instead of dropping it."""
    wait = first_wait
    for i in range(attempts):
        try:
            return fn()
        except LLMError as exc:
            if i == attempts - 1:
                raise
            log(f'batch failed ({str(exc)[:120]}); retrying in {wait}s')
            time.sleep(wait)
            wait *= 2
