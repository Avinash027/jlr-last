import re

with open("e:\\JLR - Copy\\frontend\\creator.js", "r", encoding="utf-8") as f:
    text = f.read()

# Replace duplicate declarations after onQPSSelectChange
target1 = "let transcriptTranslations = {};"
target2 = "let creatorMeta = {};   // WES details from the form"

# we know they appear around line 18, so we leave the FIRST occurrence, remove the second
if text.count(target1) > 1:
    idx = text.find(target1)
    text = text[:idx + len(target1)] + text[idx + len(target1):].replace(target1, "")

if text.count(target2) > 1:
    idx = text.find(target2)
    text = text[:idx + len(target2)] + text[idx + len(target2):].replace(target2, "")

with open("e:\\JLR - Copy\\frontend\\creator.js", "w", encoding="utf-8") as f:
    f.write(text)

print("Duplicates removed.")
