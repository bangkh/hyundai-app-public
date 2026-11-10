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
