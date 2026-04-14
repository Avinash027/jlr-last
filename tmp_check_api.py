import os
import re

frontend_dir = "e:/JLR - Copy/frontend"
backend_main = "e:/JLR - Copy/update/backend/main.py"

# extract endpoints from frontend
endpoints = set()
for file in os.listdir(frontend_dir):
    if file.endswith('.js') and not file.startswith('react-dist'):
        with open(os.path.join(frontend_dir, file), 'r', encoding='utf-8') as f:
            content = f.read()
            # find fetch('/something')
            matches = re.findall(r"fetch\(['\"`](\/[^\?'\"`]*)", content)
            for m in matches:
                endpoints.add((file, m))
            
            # find window.location.href = '/something'
            # though usually it's login.html

print("Endpoints found in frontend:")
for file, endpoint in sorted(endpoints):
    print(f"[{file}] {endpoint}")

print("\n-------------------------------\n")
# read backend main
with open(backend_main, 'r', encoding='utf-8') as f:
    backend_content = f.read()

backend_routes = re.findall(r"@app\.(get|post|put|delete|patch)\(['\"](\/[^\?'\"]*)", backend_content)
all_backend_routes = set(r[1] for r in backend_routes)

print("Endpoints missing in backend/main.py but used in frontend:")
for file, endpoint in sorted(endpoints):
    # Some endpoints might have path parameters like /apqp/controls/${pfmeaId} -> /apqp/controls/{pfmea_id}
    # We will do a generic startswith or regex match
    # Strip any trailing variables like /apqp/controls/${..}
    base_endpoint = endpoint.split('$')[0].rstrip('/')
    
    # Check if any backend route starts with base_endpoint
    # e.g. base: /apqp/controls, backend route: /apqp/controls/{control_plan_id}
    matched = False
    for r in all_backend_routes:
        base_r = r.split('{')[0].rstrip('/')
        if base_endpoint and (base_r == base_endpoint or base_endpoint.startswith(base_r)):
            matched = True
            break
        elif not base_endpoint: # root /
            if base_r == '':
                matched = True
    
    if not matched:
        print(f"[{file}] => {endpoint}")
