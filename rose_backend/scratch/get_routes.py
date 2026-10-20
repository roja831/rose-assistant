import urllib.request
import json

def main():
    url = "http://localhost:8000/openapi.json"
    print("Fetching openapi.json from localhost:8000...")
    try:
        with urllib.request.urlopen(url) as response:
            data = json.loads(response.read().decode('utf-8'))
            paths = data.get("paths", {})
            print("Active routes on port 8000:")
            for p in sorted(paths.keys()):
                print(f"  {p}")
    except Exception as e:
        print(f"Error fetching routes: {e}")

if __name__ == "__main__":
    main()
