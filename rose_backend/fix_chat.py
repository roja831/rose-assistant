import os

file_path = r'b:\Rose Final 2026\rose_backend\api\chat.py'
with open(file_path, 'r', encoding='utf-8') as f:
    content = f.read()

# I want to replace everything from:
#     # ── Kick off all heavy work as parallel background tasks ──────────────
# down to:
#         if search_block:

# Let's find the indices.
# Actually wait, the file is currently corrupted from my replace_file_content.
# I'll just restore the original chat.py from a backup if it exists, or just fix it.

import re

# Let's write a targeted regex to find the entire block that needs to be fixed.
# I'll just read the file, split by lines, and rewrite the whole block cleanly.
with open(file_path, 'r', encoding='utf-8') as f:
    lines = f.readlines()

new_lines = []
in_block = False
skip_until = None

for line in lines:
    if "    # ── Kick off all he    # ── 1) Canonical Understanding" in line:
        # Start of my mangled code
        new_lines.append("    # ── 1) Canonical Understanding (Unified Brain) ──────────────\n")
        continue
        
    if line.strip() == "_memory_block(system_prompt, mem_block)":
        new_lines.append("    system_prompt = _replace_memory_block(system_prompt, mem_block)\n")
        continue
        
    if "from core.nlu.semantic_interpreter import interpret_intent" in line:
        skip_until = "    search_block = \"\""
        continue
        
    if skip_until and skip_until in line:
        skip_until = None
        new_lines.append(line)
        continue
        
    if skip_until:
        continue
        
    new_lines.append(line)

with open(file_path, 'w', encoding='utf-8') as f:
    f.writelines(new_lines)
print("Done fixing chat.py")
