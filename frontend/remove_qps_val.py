import codecs

with codecs.open("e:\\JLR - Copy\\frontend\\creator.js", "r", encoding="utf-8") as f:
    lines = f.readlines()

new_lines = []
for line in lines:
    if "if (!creatorMeta.qps) { showError('Please select a QPS/Operator.'); return; }" in line:
        continue # skip it
    new_lines.append(line)

with codecs.open("e:\\JLR - Copy\\frontend\\creator.js", "w", encoding="utf-8") as f:
    f.writelines(new_lines)

print("QPS validation removed.")
