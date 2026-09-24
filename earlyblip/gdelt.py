"""GDELT GKG 2.1 files: one per 15 minutes, English-language web news with titles and tone."""
import html
import re
import time
import zipfile
from datetime import datetime, timezone

import httpx

from . import config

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

BASE = 'http://data.gdeltproject.org/gdeltv2/'
TITLE = re.compile(r'<PAGE_TITLE>(.*?)</PAGE_TITLE>', re.S)
# Keep themes that describe technology or the economy of it; the rest is noise for this product.
THEME_KEEP = re.compile(r'^(?:TECH_|WB_133_|WB_2\d{3}_|ECON_|CYBER|SOC_INNOVATION|EDUCATION|UNEMPLOYMENT|'
                        r'WB_678_DIGITAL|WB_694_|MANMADE_DISASTER|SECURITY_SERVICES|SURVEILLANCE|GENERAL_GOVERNMENT|'
                        r'LEGISLATION|REGULATION|INTELLECTUAL_PROPERTY|DEMOCRACY)')


class NotPublished(Exception):
    pass


def url_for(window_start):
    return f"{BASE}{window_start.astimezone(timezone.utc).strftime('%Y%m%d%H%M%S')}.gkg.csv.zip"


def download(client, window_start):
    url = url_for(window_start)
    for attempt in range(3):
        try:
            response = client.get(url)
        except httpx.TransportError:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
            continue
        if response.status_code == 404:
            raise NotPublished(url)
        if response.status_code >= 500 and attempt < 2:
            time.sleep(10 * (attempt + 1))
            continue
        response.raise_for_status()
        return response.content


def client():
    return httpx.Client(timeout=120, follow_redirects=True, headers={'User-Agent': config.USER_AGENT})


def _floats(value):
    parts = (value or '').split(',')
    out = []
    for i in range(7):
        try:
            out.append(float(parts[i]))
        except (IndexError, ValueError):
            out.append(None)
    return out


def parse(path):
    """Silver rows for articles whose title passes the AI/software prefilter. Returns (total, rows).

    GKG lines are ~15 KB. The title sits in the last field, so it is located and filtered on raw bytes
    first; only the few matching lines are decoded and split.
    """
    rows, total = [], 0
    with zipfile.ZipFile(path) as archive:
        with archive.open(archive.namelist()[0]) as raw:
            for line in raw:
                total += 1
                start = line.rfind(b'<PAGE_TITLE>')
                if start < 0:
                    continue
                end = line.find(b'</PAGE_TITLE>', start)
                title = html.unescape(line[start + 12:end].decode('utf-8', 'replace')).strip()
                if len(title) < 12 or not PRESS_PREFILTER.search(title):
                    continue
                f = line.decode('utf-8', 'replace').rstrip('\n').split('\t')
                if len(f) < 27 or f[2] != '1':        # 1 = web article with a URL
                    continue
                tone = _floats(f[15])
                themes = list(dict.fromkeys(t.split(',')[0] for t in f[7].split(';') if t))
                orgs = list(dict.fromkeys(o for o in f[13].split(';') if o))
                rows.append({
                    'record_id': f[0],
                    'published_at': datetime.strptime(f[1], '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc),
                    'domain': f[3] or None, 'url': f[4], 'title': title[:500],
                    'tone': tone[0], 'positive': tone[1], 'negative': tone[2], 'polarity': tone[3],
                    'word_count': int(tone[6]) if tone[6] is not None else None,
                    'themes': [t for t in themes if THEME_KEEP.match(t)][:40], 'organizations': orgs[:40],
                })
    return total, rows


INSERT = '''
INSERT INTO silver.gdelt_article (record_id, published_at, domain, url, title, tone, positive, negative, polarity,
                                  word_count, themes, organizations)
VALUES (%(record_id)s, %(published_at)s, %(domain)s, %(url)s, %(title)s, %(tone)s, %(positive)s, %(negative)s,
        %(polarity)s, %(word_count)s, %(themes)s, %(organizations)s)
ON CONFLICT DO NOTHING
'''


def load(conn, path):
    total, rows = parse(path)
    with conn.cursor() as cur:
        cur.executemany(INSERT, rows)
    return total, len(rows)
