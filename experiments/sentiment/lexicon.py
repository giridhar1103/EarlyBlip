"""Tracked entities and scope rules for AI in software engineering.

Matching is deliberately explicit: every entity has patterns a reviewer can read. Ambiguous
names (Cursor, Zed, Warp, Amp) are matched case-sensitively or only in product phrasing.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Entity:
    key: str
    name: str
    kind: str          # tool | model | concept
    patterns: tuple    # (regex, case_sensitive)


def _e(key, name, kind, *patterns):
    return Entity(key, name, kind, tuple(p if isinstance(p, tuple) else (p, False) for p in patterns))


ENTITIES = [
    # AI coding tools
    _e('claude_code', 'Claude Code', 'tool', r'\bclaude[ -]code\b'),
    _e('cursor', 'Cursor', 'tool', (r'\bCursor(?![- ](?:position|key|movement|blink))\b', True), r'\bcursor\.(?:com|sh|ai)\b', r'\bcursor (?:ide|editor|agent|composer|tab)\b'),
    _e('copilot', 'GitHub Copilot', 'tool', r'\b(?:github )?copilot\b'),
    _e('codex', 'Codex', 'tool', r'\bcodex(?:[- ]cli)?\b'),
    _e('gemini_cli', 'Gemini CLI', 'tool', r'\bgemini[- ]cli\b'),
    _e('windsurf', 'Windsurf', 'tool', r'\bwindsurf\b', r'\bcodeium\b'),
    _e('aider', 'Aider', 'tool', (r'\bAider\b', True), r'\baider\.chat\b', r'\baider-chat\b'),
    _e('cline', 'Cline', 'tool', (r'\bCline\b', True)),
    _e('roo_code', 'Roo Code', 'tool', r'\broo[ -]?code\b', r'\broocode\b'),
    _e('kilo_code', 'Kilo Code', 'tool', r'\bkilo[ -]?code\b'),
    _e('opencode', 'OpenCode', 'tool', r'\bopencode\b'),
    _e('amp', 'Amp', 'tool', r'\bampcode\b', r'\bamp code\b', r'\bsourcegraph amp\b', (r'\bAmp\b(?= (?:agent|CLI|by Sourcegraph))', True)),
    _e('zed', 'Zed', 'tool', (r'\bZed\b(?! Shaw)', True), r'\bzed\.dev\b', r'\bzed editor\b'),
    _e('kiro', 'Kiro', 'tool', (r'\bKiro\b', True)),
    _e('antigravity', 'Antigravity', 'tool', (r'\bAntigravity\b', True), r'\bgoogle antigravity\b'),
    _e('jules', 'Jules', 'tool', r'\bgoogle jules\b', (r'\bJules\b(?= (?:agent|by Google))', True)),
    _e('devin', 'Devin', 'tool', (r'\bDevin\b', True), r'\bcognition labs\b'),
    _e('replit', 'Replit', 'tool', r'\breplit\b'),
    _e('lovable', 'Lovable', 'tool', (r'\bLovable\b', True), r'\blovable\.dev\b'),
    _e('bolt', 'Bolt.new', 'tool', r'\bbolt\.new\b'),
    _e('v0', 'v0', 'tool', r'\bv0\.dev\b', r'\bv0 by vercel\b', r'\bvercel\'?s v0\b'),
    _e('junie', 'JetBrains Junie', 'tool', r'\bjunie\b', r'\bjetbrains ai\b'),
    _e('continue', 'Continue', 'tool', r'\bcontinue\.dev\b'),
    _e('goose', 'Goose', 'tool', r'\bblock\'?s goose\b', (r'\bgoose\b(?= (?:agent|CLI))', True)),
    _e('warp', 'Warp', 'tool', (r'\bWarp\b(?= (?:terminal|agent|AI|2\.0))', True), r'\bwarp\.dev\b'),
    _e('tabnine', 'Tabnine', 'tool', r'\btabnine\b'),
    _e('ollama', 'Ollama', 'tool', r'\bollama\b'),
    _e('llama_cpp', 'llama.cpp', 'tool', r'\bllama\.cpp\b'),
    # Model families and labs
    _e('claude', 'Claude', 'model', r'\bclaude\b(?![ -]code)', r'\banthropic\b', r'\b(?:opus|sonnet|haiku) [45]'),
    _e('gpt', 'GPT / OpenAI', 'model', r'\bgpt-?[3-9o]', r'\bchatgpt\b', r'\bopenai\b'),
    _e('gemini', 'Gemini', 'model', r'\bgemini\b(?![- ]cli)'),
    _e('deepseek', 'DeepSeek', 'model', r'\bdeepseek\b'),
    _e('qwen', 'Qwen', 'model', r'\bqwen\d?\b'),
    _e('llama', 'Llama', 'model', (r'\bLlama[ -]?\d', True), r'\bmeta llama\b'),
    _e('mistral', 'Mistral', 'model', r'\bmistral\b', r'\bdevstral\b', r'\bcodestral\b'),
    _e('grok', 'Grok', 'model', r'\bgrok[ -]?\d?\b', r'\bxai\b'),
    _e('kimi', 'Kimi', 'model', r'\bkimi\b', r'\bmoonshot ai\b'),
    _e('glm', 'GLM', 'model', r'\bglm-?\d', r'\bzhipu\b', r'\bz\.ai\b'),
    # Practices and concepts
    _e('vibe_coding', 'Vibe coding', 'concept', r'\bvibe[- ]?cod(?:e|ed|ing|er|ers)\b'),
    _e('agents', 'Coding agents', 'concept', r'\bagentic\b', r'\b(?:coding|ai|llm|autonomous) agents?\b', r'\bsub-?agents?\b'),
    _e('mcp', 'MCP', 'concept', r'\bmodel context protocol\b', (r'\bMCP\b', True), r'\bmcp servers?\b'),
    _e('context_engineering', 'Context engineering', 'concept', r'\bcontext engineering\b', r'\bcontext windows?\b', r'\bcontext rot\b'),
    _e('prompt_injection', 'Prompt injection', 'concept', r'\bprompt injections?\b', r'\bjailbreak'),
    _e('rag', 'RAG', 'concept', (r'\bRAG\b', True), r'\bretrieval[- ]augmented\b'),
    _e('ai_code_review', 'AI code review', 'concept', r'\b(?:ai|llm|automated) (?:code )?reviews?\b', r'\bcoderabbit\b', r'\bgreptile\b'),
    _e('spec_driven', 'Spec-driven development', 'concept', r'\bspec[- ]driven\b'),
    _e('agents_md', 'AGENTS.md / CLAUDE.md', 'concept', r'\bagents\.md\b', r'\bclaude\.md\b'),
    _e('ai_slop', 'AI slop', 'concept', r'\bslop\b'),
    _e('hallucination', 'Hallucinations', 'concept', r'\bhallucinat'),
    _e('local_llm', 'Local models', 'concept', r'\blocal (?:llms?|models?)\b', r'\bself-hosted (?:llms?|models?)\b', r'\bopen[- ]weights?\b'),
    _e('ai_jobs', 'AI and developer jobs', 'concept', r'\bjunior (?:devs?|developers?|engineers?)\b.{0,80}\b(?:ai|llm)', r'\b(?:ai|llm)\b.{0,80}\b(?:layoffs?|replac\w+ (?:devs?|developers?|engineers?|programmers?))'),
    _e('evals', 'Evals and benchmarks', 'concept', r'\bevals?\b', r'\bswe-?bench\b', r'\bterminal-?bench\b'),
]
BY_KEY = {e.key: e for e in ENTITIES}

_COMPILED = [(e.key, [re.compile(p, 0 if cs else re.I) for p, cs in e.patterns]) for e in ENTITIES]

# Scope rules. AI terms establish "ai"; AI plus a software-engineering term or a coding tool is "core".
AI_TERMS = re.compile(r'\b(?:AI|A\.I\.|LLMs?|GenAI|gen-ai|artificial intelligence|large language models?|'
                      r'chatbots?|machine learning|neural net\w*|transformers?|tokens?|inference|'
                      r'agentic|agents?|prompts?|embeddings?|fine-?tun\w+|foundation models?|frontier models?)\b')
AI_TERMS_I = re.compile(r'\b(?:llms?|genai|artificial intelligence|large language models?|chatbots?|'
                        r'agentic|ai agents?|prompt(?:s|ing)?|fine-?tun\w+|frontier models?)\b', re.I)
SWE_TERMS = re.compile(r'\b(?:cod(?:e|es|ing|er|ers|ebase|ebases)|program(?:s|ming|mers?)|software|developers?|devs|'
                       r'engineers?|engineering|repos?|repositor(?:y|ies)|github|gitlab|pull requests?|PRs?|commits?|'
                       r'refactor\w*|debug\w*|compilers?|IDEs?|editors?|vs ?code|vim|emacs|terminal|CLI|'
                       r'tests?|testing|unit tests?|deploy\w*|devops|APIs?|SDKs?|frameworks?|libraries|'
                       r'python|javascript|typescript|rust|golang|java|c\+\+|kotlin|swift|sql|react|'
                       r'open[- ]source|stack overflow|tech debt|code review|pair program\w*)\b', re.I)


def entities(text):
    """Return sorted entity keys mentioned in text."""
    if not text:
        return []
    return [key for key, patterns in _COMPILED if any(p.search(text) for p in patterns)]


def is_ai(text):
    return bool(text) and (bool(AI_TERMS.search(text)) or bool(AI_TERMS_I.search(text)))


def scope(text, ents=None):
    """'core' for AI in software engineering, 'ai' for general AI, None otherwise."""
    ents = entities(text) if ents is None else ents
    kinds = {BY_KEY[k].kind for k in ents}
    if 'tool' in kinds:
        return 'core'
    ai = is_ai(text) or bool(kinds)
    if not ai:
        return None
    if SWE_TERMS.search(text or '') or 'concept' in kinds and ents != ['ai_slop']:
        return 'core'
    return 'ai'


# Press prefilter for GDELT titles, applied before anything is stored in silver: technology news broadly
# (software, AI, chips, cloud, security, platforms, big tech, open source, science-adjacent tech).
PRESS_PREFILTER = re.compile(
    r'\b(?:AI|A\.I\.|LLMs?|GenAI|artificial intelligence|machine learning|chatgpt|openai|anthropic|claude|gemini|copilot|'
    r'cursor|codex|deepseek|mistral|llama|qwen|grok|xai|agentic|ai agents?|vibe[- ]?coding|chatbots?|large language|'
    r'tech|technology|technologies|software|apps?|startups?|developers?|programmers?|programming|coding|github|gitlab|'
    r'open[- ]source|linux|windows|macos|android|ios|iphone|ipad|pixel|browser|chrome|firefox|safari|'
    r'google|alphabet|microsoft|apple|amazon|aws|azure|meta|facebook|instagram|whatsapp|nvidia|intel|amd|tsmc|samsung|'
    r'qualcomm|arm holdings|broadcom|ibm|oracle|salesforce|cloudflare|x\.com|twitter|tiktok|bytedance|huawei|'
    r'chips?|semiconductors?|gpus?|cpus?|data ?cent(?:er|re)s?|cloud|servers?|supercomputers?|quantum|'
    r'cyber\w*|hack(?:ed|ers?|ing)?|breach(?:es|ed)?|ransomware|malware|vulnerabilit(?:y|ies)|zero-day|exploit|outages?|'
    r'encryption|passwords?|privacy|surveillance|spyware|'
    r'robots?|robotics|drones?|satellites?|spacex|starlink|self-driving|autonomous|'
    r'crypto(?:currency)?|bitcoin|ethereum|blockchain|stablecoins?|'
    r'5g|6g|broadband|internet|smartphones?|laptops?|silicon|algorithms?|databases?|apis?|saas|devops|kubernetes)\b', re.I)
