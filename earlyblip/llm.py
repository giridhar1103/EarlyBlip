"""Private LLM adapter. Runs subscription-authenticated CLIs under the operator identity.

Source text is untrusted: every invocation disables tools, MCP servers, hooks, project context and
session persistence, and asks for schema-constrained JSON. Which provider answered is recorded in
ops.model_run for operators only; nothing public names a model.
"""
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

CLAUDE = '/root/.local/bin/claude'
CODEX = '/usr/local/bin/codex'
GEMINI = '/usr/local/bin/gemini'

# Tiers, not model names, are what the rest of the code asks for.
TIERS = {
    'fast': [('claude', 'haiku')],                                   # bulk labeling: one consistent teacher
    'reason': [('claude', 'sonnet'), ('codex', None), ('gemini', None)],  # answers and briefs
    'strong': [('claude', 'opus')],                                  # reference labels and judging
    'mid': [('claude', 'sonnet')],                                   # teacher candidate
}


class LLMError(RuntimeError):
    pass


def _env():
    return {k: v for k, v in os.environ.items() if k in ('HOME', 'PATH', 'LANG', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'CODEX_HOME')}


def _claude(prompt, schema, model, timeout):
    args = [CLAUDE, '-p', '--output-format', 'json', '--json-schema', json.dumps(schema),
            '--tools', '', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
            '--setting-sources', '', '--settings', '{"disableAllHooks":true}',
            '--disable-slash-commands', '--no-session-persistence']
    if model:
        args += ['--model', model]
    with tempfile.TemporaryDirectory(prefix='earlyblip-llm-') as work:
        result = subprocess.run(args, input=prompt, text=True, capture_output=True, cwd=work, env=_env(), timeout=timeout)
    if result.returncode:
        detail = result.stderr[-200:] or result.stdout[-300:]
        raise LLMError(f'claude exited {result.returncode}: {detail}')
    envelope = json.loads(result.stdout)
    if envelope.get('is_error'):
        raise LLMError('claude reported an error: ' + str(envelope.get('result'))[:200])
    data = envelope.get('structured_output')
    if data is None:
        data = _parse_json(envelope.get('result', ''))
    usage = envelope.get('usage', {})
    prompt_tokens = sum(usage.get(k) or 0 for k in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
    return data, {'input_tokens': prompt_tokens, 'output_tokens': usage.get('output_tokens'),
                  'cost_usd': envelope.get('total_cost_usd')}


def _codex(prompt, schema, timeout):
    with tempfile.TemporaryDirectory(prefix='earlyblip-llm-') as work:
        folder = Path(work)
        (folder / 'schema.json').write_text(json.dumps(_strict(schema)))
        output = folder / 'out.json'
        args = [CODEX, 'exec', '--ignore-user-config', '--skip-git-repo-check', '--ephemeral', '--sandbox', 'read-only',
                '--color', 'never', '--json', '-C', work, '--output-schema', str(folder / 'schema.json'), '-o', str(output),
                '-c', 'web_search="disabled"', '-c', 'project_doc_max_bytes=0', '-c', 'approval_policy="never"']
        for feature in ['shell_tool', 'unified_exec', 'apps', 'plugins', 'multi_agent', 'browser_use', 'computer_use',
                        'code_mode', 'code_mode_host', 'view_image', 'image_generation', 'skill_search', 'hooks']:
            args += ['--disable', feature]
        args.append('-')
        result = subprocess.run(args, input=prompt, text=True, capture_output=True, env=_env(), timeout=timeout)
        if result.returncode or not output.exists():
            raise LLMError(f'codex exited {result.returncode}')
        for line in result.stdout.splitlines():
            event = json.loads(line)
            if event.get('item', {}).get('type') in ('command_execution', 'mcp_tool_call', 'web_search', 'file_change'):
                raise LLMError('model attempted to use a tool')
        return json.loads(output.read_text()), {}


def _gemini(prompt, schema, timeout):
    with tempfile.TemporaryDirectory(prefix='earlyblip-llm-') as work:
        folder = Path(work)
        policy = folder / 'deny.toml'
        policy.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n')
        settings = folder / 'settings.json'
        settings.write_text(json.dumps({'tools': {'core': ['__no_tools__']}, 'mcp': {'allowed': ['__none__']},
                                        'hooksConfig': {'enabled': False}, 'context': {'fileName': '__no_context__'}}))
        env = {**_env(), 'GEMINI_CLI_SYSTEM_SETTINGS_PATH': str(settings)}
        args = [GEMINI, '-p', 'Return only the requested JSON.', '--output-format', 'json', '--admin-policy', str(policy),
                '--extensions', 'none', '--approval-mode', 'default']
        result = subprocess.run(args, input=prompt + '\nREQUIRED JSON SCHEMA:\n' + json.dumps(schema), text=True,
                                capture_output=True, cwd=work, env=env, timeout=timeout)
    if result.returncode:
        raise LLMError(f'gemini exited {result.returncode}')
    envelope = json.loads(result.stdout)
    if envelope.get('stats', {}).get('tools', {}).get('totalCalls', 0):
        raise LLMError('model attempted to use a tool')
    return _parse_json(envelope['response']), {}


def _parse_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0]
    return json.loads(text)


def _strict(schema):
    """Codex output schemas require every property to be required and no extras."""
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
            if provider == 'claude':
                data, usage = _claude(prompt, schema, model, timeout)
            elif provider == 'codex':
                data, usage = _codex(prompt, schema, timeout)
            else:
                data, usage = _gemini(prompt, schema, timeout)
            if validate:
                data = validate(data)
            seconds = time.monotonic() - started
            _record(tier, purpose, True, seconds, provider, model, depth, usage)
            return data, {'provider': provider, 'model': model, 'seconds': round(seconds, 1), **usage}
        except (LLMError, subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError) as exc:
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
