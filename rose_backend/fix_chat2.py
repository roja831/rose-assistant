import os
file_path = r'b:\Rose Final 2026\rose_backend\api\chat.py'
with open(file_path, 'r', encoding='utf-8') as f:
    lines = f.readlines()
    
# Remove lines 1631 through 1644 (0-indexed 1630 to 1643)
del lines[1630:1644]

with open(file_path, 'w', encoding='utf-8') as f:
    f.writelines(lines)
