import os

target_file = r"e:\JLR - Copy\frontend\creator.html"
with open(target_file, "r", encoding="utf-8", errors="ignore") as f:
    text = f.read()

# Fix casing for onGspasSelectChange
new_text = text.replace('onchange="ongspasSelectChange()"', 'onchange="onGspasSelectChange()"')

if text != new_text:
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(new_text)
    print("Fixed casing in creator.html")
else:
    print("No changes needed or pattern not found in creator.html")
