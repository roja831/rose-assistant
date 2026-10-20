import re

filepath = r"b:\Rose Final 2026\rose_backend\core\llm\llm_client.py"

with open(filepath, "r", encoding="utf-8") as f:
    content = f.read()

# We want to remove blocks starting with "    for api_key in GROQ_KEYS:" 
# up to the line containing "logger.warning(f\"[LLM] Groq ... exception: {e}\")"

pattern = r"(\s*)for api_key in GROQ_KEYS:.*?except Exception as e:.*?logger\.warning\([^)]+\)\n"

new_content = re.sub(pattern, "\n", content, flags=re.DOTALL)

with open(filepath, "w", encoding="utf-8") as f:
    f.write(new_content)

print("Updated llm_client.py")
