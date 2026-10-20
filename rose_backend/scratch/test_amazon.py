import urllib.request, ssl, re
url = 'https://www.amazon.in/dp/B0BWJDPF3B'
req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
try:
    with urllib.request.urlopen(req, timeout=10) as r:
        html = r.read().decode('utf-8', 'ignore')
        matches = re.finditer(r'<img[^>]+(?:data-src|data-a-image-source|src)=[\"\'](https?://[^\"\']+?\.(?:jpg|jpeg|png|webp))', html, re.I)
        for m in matches:
            print(m.group(1))
except Exception as e:
    print('Failed:', e)
