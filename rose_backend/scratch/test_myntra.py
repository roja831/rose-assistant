import urllib.request, ssl, re
url = 'https://www.myntra.com/casual-shoes/puma/puma-women-black-solid-sneakers/19103746/buy'
relaxed = ssl.create_default_context()
relaxed.check_hostname = False
relaxed.verify_mode = ssl.CERT_NONE
req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
try:
    with urllib.request.urlopen(req, timeout=10, context=relaxed) as r:
        html = r.read().decode('utf-8', 'ignore')
        matches = re.finditer(r'<img[^>]+(?:data-src|data-a-image-source|src)=[\"\'](https?://[^\"\']+?\.(?:jpg|jpeg|png|webp))', html, re.I)
        for m in matches:
            print(m.group(1))
except Exception as e:
    print('Failed:', e)
