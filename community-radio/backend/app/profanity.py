"""Reviewed vocabulary from the supplied reference, not an open-ended classifier."""
import json
import re
import unicodedata
from pathlib import Path

DATA = json.loads((Path(__file__).parents[1]/'fixtures/profanity.json').read_text())
# Normalize width/jamo and zero-width obfuscation. Allow bounded separators only.
def normalize(text):
    return unicodedata.normalize('NFKC', re.sub(r'[\u200b-\u200f\ufeff]', '', text))

def compile_rule(rule):
    term=normalize(rule['term']).replace(' ','')
    middle=r'[\s.*_\-·]{0,3}'.join(re.escape(c) for c in term)
    if rule.get('boundary'): middle=r'(?<![가-힣A-Za-z])'+middle+r'(?![가-힣A-Za-z])'
    return re.compile(middle,re.I)
RULES=[(r,compile_rule(r)) for r in DATA['rules']]

def matches(text):
    text=normalize(text)
    return [r for r,pattern in RULES if pattern.search(text)]

def soften(text,limit):
    text=normalize(text)
    for rule,pattern in sorted(RULES,key=lambda item:len(item[0]['term']),reverse=True):
        if rule['action']=='soften' and rule['level']>limit:
            text=pattern.sub(rule['replacement'],text)
    return text

# 라디오로 소리 내어 읽을 본문에서 바꿔 읽는 감탄사. 문장 첫머리에 혼자 쓰이는 말이라 "이런"으로 바꿔도 문장이 깨지지 않는다.
# (처음 설계도 젠장·빌어먹을·씨발을 "이런"으로 바꿨다. policy.WORDS)
SPOKEN_INTERJECTIONS = {
    term: '이런'
    for term in ('젠장', '옌장', '제길', '제기랄', '빌어먹을', '염병', '옘병', '우라질',
                 '씨발', '씨팔', '시벌', '시팔', '시발', '쒸발', '씨바', '씨빨')
}

def soften_for_speech(text,limit):
    """Speech-safe profanity handling.

    Replace only independent sentence-opening interjections. A matching word
    inside a quotation, compound expression or the middle of a sentence can
    change meaning if replaced; exclude such posts instead of guessing.
    """
    text=normalize(text)
    for rule,pattern in sorted(RULES,key=lambda item:len(item[0]['term']),reverse=True):
        if rule['action']!='soften' or rule['level']<=limit:
            continue
        occurrences=list(pattern.finditer(text))
        if not occurrences:
            continue
        spoken=SPOKEN_INTERJECTIONS.get(rule['term'])
        if spoken is None:
            return None
        # Check every occurrence against its original context, before replacing.
        for match in occurrences:
            before=text[:match.start()].rstrip(' \t')
            after=text[match.end():].lstrip(' \t')
            sentence_start=not before or before.endswith(('.', '!', '?', '…', '\n'))
            interjection_end=not after or after[0] in ',.!?…~'
            if not (sentence_start and interjection_end):
                return None
        text=pattern.sub(spoken,text)
    return text
