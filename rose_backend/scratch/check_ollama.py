import urllib.request
import json

def main():
    url = "http://localhost:11434/api/tags"
    print("Testing connection to Ollama at http://localhost:11434...")
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            data = json.loads(response.read().decode('utf-8'))
            print("Successfully connected to Ollama!")
            print("Available models:")
            for model in data.get("models", []):
                print(f"  - {model.get('name')}")
    except Exception as e:
        print(f"Error connecting to Ollama: {e}")

if __name__ == "__main__":
    main()
