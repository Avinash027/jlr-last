import re
import codecs

print('Reverting text chunking in main translation handler...')
with codecs.open('backend/main.py', 'r', 'utf-8') as f:
    text = f.read()

target = r'            chunk_size = 4000\s+if len\(text\) <= chunk_size:\s+translated = translator\.translate\(text\)\s+else:\s+chunks = \[text\[i:i\+chunk_size\] for i in range\(0, len\(text\), chunk_size\)\]\s+translated_chunks = \[\]\s+for chunk in chunks:\s+translated_chunks\.append\(translator\.translate\(chunk\)\)\s+translated = \\
\\\.join\(translated_chunks\)'
text = re.sub(target, r'            translated = translator.translate(text)', text)

with codecs.open('backend/main.py', 'w', 'utf-8') as f:
    f.write(text)

print('Done.')

