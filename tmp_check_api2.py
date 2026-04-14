import os
import re

frontend_dir = "e:/JLR - Copy/frontend"
backend_main = "e:/JLR - Copy/update/backend/main.py"

endpoints = set()
for file in os.listdir(frontend_dir):
    if file.endswith('.js') and not file.startswith('react-dist'):
        with open(os.path.join(frontend_dir, file), 'r', encoding='utf-8') as f:
            content = f.read()
            matches = re.findall(r"fetch\(['\"](\/[^\?'\"]*)", content)
            matches_backtick = re.findall(r"fetch\(`(\/[^\?`]*)", content)
            for m in matches + matches_backtick:
                endpoints.add((file, m))

with open(backend_main, 'r', encoding='utf-8') as f:
    backend_content = f.read()

backend_routes = re.findall(r"@app\.(get|post|put|delete|patch)\(['\"](\/[^\?'\"]*)", backend_content)
all_backend_routes = set(r[1] for r in backend_routes)

with open('api_check_output_utf8.txt', 'w', encoding='utf-8') as out_f:
    out_f.write("Endpoints found in frontend:\n")
    for file, endpoint in sorted(endpoints):
        out_f.write(f"[{file}] {endpoint}\n")

    out_f.write("\n-------------------------------\n\n")
    out_f.write("Endpoints missing in backend/main.py but used in frontend:\n")
    
    for file, endpoint in sorted(endpoints):
        base_endpoint = endpoint.split('$')[0].rstrip('/')
        matched = False
        for r in all_backend_routes:
            base_r = r.split('{')[0].rstrip('/')
            if base_endpoint and (base_r == base_endpoint or base_endpoint.startswith(base_r)):
                matched = True
                break
            elif not base_endpoint and base_r == '':
                matched = True
        
        if not matched:
            out_f.write(f"[{file}] => {endpoint}\n")
