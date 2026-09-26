import pytest

from earlyblip.quotes import validator
from experiments.sentiment.labels import validate_batch

EVIDENCE = [{'id': 'E1', 'title': None, 'text': 'I cancelled Cursor after the pricing change and moved to Claude Code.'}]
STATS = [{'id': 'S1', 'label': 'mentions', 'value': 12}]


def test_note_keeps_only_verbatim_quotes_and_known_ids():
    out = validator(EVIDENCE, STATS)({'headline': 'h', 'answer': 'a', 'caveats': [], 'points': [
        {'text': 'quoted', 'cites': ['E1'], 'quotes': [{'id': 'E1', 'quote': 'cancelled   Cursor after the pricing change'}]},
        {'text': 'invented quote', 'cites': ['E1'], 'quotes': [{'id': 'E1', 'quote': 'Cursor is the best editor ever'}]},
        {'text': 'figure only', 'cites': ['S1'], 'quotes': []},
        {'text': 'unknown ids', 'cites': ['E9', 'S7'], 'quotes': []},
    ]})
    assert [p['text'] for p in out['points']] == ['quoted', 'figure only']
    assert out['validation'] == {'points_proposed': 4, 'points_kept': 2, 'quotes_proposed': 2, 'quotes_verified': 1}


def test_note_with_nothing_verifiable_is_rejected():
    with pytest.raises(ValueError):
        validator(EVIDENCE, STATS)({'headline': 'h', 'answer': 'a', 'caveats': [],
                                    'points': [{'text': 't', 'cites': ['E1'], 'quotes': []}]})


def test_sentiment_labels_drop_unsupported_switches_and_unknown_ids():
    docs = [{'doc_id': 'hn:1', 'text': EVIDENCE[0]['text']}, {'doc_id': 'hn:2', 'text': 'Neutral remark about compilers.'}]
    out = validate_batch(docs)({'labels': [
        {'id': 'hn:1', 'stance': 'negative', 'aspects': ['cost', 'cost', 'made_up'], 'first_hand': True,
         'switches': [{'from': 'Cursor', 'to': 'Claude Code', 'quote': 'moved to Claude Code'},
                      {'from': 'Copilot', 'to': 'Cursor', 'quote': 'left Copilot'}]},
        {'id': 'hn:2', 'stance': 'neutral', 'aspects': [], 'first_hand': False, 'switches': []},
        {'id': 'hn:99', 'stance': 'positive', 'aspects': [], 'first_hand': False, 'switches': []},
    ]})
    assert set(out) == {'hn:1', 'hn:2'}
    assert out['hn:1']['aspects'] == ['cost'] and len(out['hn:1']['switches']) == 1
