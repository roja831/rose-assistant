import re

def parse_name_override(text: str):
    return re.sub(
        r'^(?:okay|ok|yes|sure|yep|yeah|fine|please)?\s*(?:save\s+(?:it\s+)?(?:as|is)|call\s+(?:it|him|her)|name\s+(?:it\s+)?(?:as|is)|name\s+it|use)?\s*',
        '',
        text.strip(),
        flags=re.IGNORECASE,
    ).strip().strip('\'"')

for t in ['save it is amma 3', 'save it as Anna', 'save it is Anna', 'okay save it as Mom', 'save as Anna', 'Anna']:
    print(t, '->', repr(parse_name_override(t)))
