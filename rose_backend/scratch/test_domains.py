import urllib.request, urllib.parse, re
h={'User-Agent': 'Mozilla/5.0'}

def test_site(domain, query):
    q = urllib.parse.quote(f'{query} site:{domain}')
    html = urllib.request.urlopen(urllib.request.Request(f'https://html.duckduckgo.com/html/?q={q}', headers=h)).read().decode('utf-8', 'ignore')
    matches = set(re.findall(rf'{domain}[^\"<]+', html))
    print(f'{domain}:', list(matches)[:10])

test_site('jiomart.com', 'washing powder')
test_site('indiamart.com', 'washing powder')
test_site('blinkit.com', 'washing powder')
test_site('zeptonow.com', 'washing powder')
test_site('instamart.swiggy.com', 'washing powder')
test_site('bigbasket.com', 'washing powder')
