"""Output schema for model-written notes, and the guard that keeps only verbatim quotes."""
import re

SCHEMA = {'type': 'object', 'properties': {
    'headline': {'type': 'string'},
    'answer': {'type': 'string'},
    'points': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'text': {'type': 'string'},
        'cites': {'type': 'array', 'items': {'type': 'string'}},
        'quotes': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'id': {'type': 'string'}, 'quote': {'type': 'string'}}, 'required': ['id', 'quote']}}},
        'required': ['text', 'cites', 'quotes']}},
    'caveats': {'type': 'array', 'items': {'type': 'string'}},
}, 'required': ['headline', 'answer', 'points', 'caveats']}


def _norm(s):
    return re.sub(r'\s+', ' ', s).strip().lower()


def validator(evidence, stats):
    texts = {e['id']: _norm((e['title'] or '') + ' ' + e['text']) for e in evidence}
    stat_ids = {s['id'] for s in stats}

    def check(data):
        points = []
        for p in data['points']:
            quotes = [q for q in p.get('quotes', []) if q['id'] in texts and len(q['quote']) >= 8
                      and _norm(q['quote']) in texts[q['id']]]
            # A post citation stands only if its words are shown; stats citations stand on their own.
            cites = list(dict.fromkeys([c for c in p.get('cites', []) if c in stat_ids] + [q['id'] for q in quotes]))
            if not cites:
                continue
            points.append({'text': p['text'], 'cites': cites, 'quotes': quotes[:2]})
        if not points or not data['answer'].strip():
            raise ValueError('no validated points')
        raw_quotes = sum(len(p.get('quotes', [])) for p in data['points'])
        kept_quotes = sum(len(p['quotes']) for p in points)
        return {'headline': data['headline'][:140], 'answer': data['answer'][:1500], 'points': points[:8],
                'caveats': [c[:300] for c in data['caveats'][:3]],
                'validation': {'points_proposed': len(data['points']), 'points_kept': len(points),
                               'quotes_proposed': raw_quotes, 'quotes_verified': kept_quotes}}
    return check
