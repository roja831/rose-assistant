import os

def main():
    lock_path = "B:\\Rose Final 2026\\rose_app\\pubspec.lock"
    if not os.path.exists(lock_path):
        print("Lock file not found!")
        return
        
    with open(lock_path, "r", encoding="utf-8") as f:
        content = f.read()
        
    print("Searching for noise_meter in pubspec.lock...")
    lines = content.splitlines()
    found = False
    for i, line in enumerate(lines):
        if "noise_meter:" in line:
            found = True
            print("Found noise_meter entry:")
            for j in range(i, min(i+10, len(lines))):
                print(lines[j])
            break
            
    if not found:
        print("noise_meter not found in pubspec.lock!")

if __name__ == "__main__":
    main()
