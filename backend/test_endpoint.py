import requests

# Login
r = requests.post("http://localhost:8005/login", json={"username": "ADMIN", "password": "ADMIN123"})
print("Login:", r.status_code, r.json().get("token", "")[:20] if r.ok else r.text)
token = r.json()["token"]

# Test endpoint
headers = {"Authorization": f"Bearer {token}"}
r2 = requests.get("http://localhost:8005/admin/stations-for-assign", headers=headers)
print("Stations:", r2.status_code)
if r2.ok:
    data = r2.json()
    print(f"Got {len(data.get('stations', data))} stations")
    if isinstance(data, dict) and 'stations' in data:
        print("First:", data['stations'][0] if data['stations'] else "empty")
    elif isinstance(data, list):
        print("First:", data[0] if data else "empty")
else:
    print("Error body:", r2.text[:500])
