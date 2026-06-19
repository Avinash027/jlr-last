import requests

# Login
r = requests.post("http://localhost:8005/login", json={"username": "ADMIN", "password": "ADMIN123"})
print("Login:", r.status_code)
if not r.ok:
    print("Login failed:", r.text)
    exit(1)

token = r.json()["token"]
headers = {"Authorization": f"Bearer {token}"}

# Check approval queue
r2 = requests.get("http://localhost:8005/erp/approval-queue", headers=headers)
print("Approval queue:", r2.status_code)
if r2.ok:
    data = r2.json()
    print(f"Items: {len(data)}")
    for item in data[:3]:  # Show first 3
        print(f"  {item['entity_type']}: {item['entity_id']} - {item['status']}")
        if item['status'] == 'pending':
            item_id = item['_id']
            print(f"    Trying to approve item {item_id}...")
            r3 = requests.post(f"http://localhost:8005/erp/approval-queue/{item_id}/approve",
                             json={"comments": "Test approval", "effective_date": None},
                             headers=headers)
            print(f"    Approval result: {r3.status_code}")
            if not r3.ok:
                print(f"    Error: {r3.text}")
            break  # Only try one
else:
    print("Error:", r2.text)