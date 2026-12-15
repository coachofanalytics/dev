import re


def find_tags_with_lines(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.readlines()

    print(f"\n--- Analysis for {filepath} ---")
    for i, line in enumerate(lines):
        line_num = i + 1
        matches = re.findall(r"{%\s*(if|elif|else|endif|block|endblock)", line)
        for match in matches:
            print(f"L{line_num}: {match}")


find_tags_with_lines("marketplace/templates/marketplace/business_detail.html")
find_tags_with_lines("templates/accounts/profile.html")
