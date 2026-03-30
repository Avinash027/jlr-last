import bcrypt
import os
from pymongo import MongoClient
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables
load_dotenv()

# MongoDB Configuration
MONGO_URL = os.getenv("MONGODB_URL", "mongodb://localhost:27017")
DB_NAME = "WES"

def hash_password(password: str) -> str:
    pwd_bytes = password.encode('utf-8')
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode('utf-8')

def seed_users():
    client = MongoClient(MONGO_URL)
    db = client[DB_NAME]
    users_col = db.users

    # Sample Logins
    test_users = [
        {
            "username": "cme",
            "full_name": "Chief Manufacturing Engineer",
            "password_hash": hash_password("12345"),
            "role": "CME",
            "created_at": datetime.utcnow(),
            "active": True
        },
        {
            "username": "prod",
            "full_name": "Production / QA Manager",
            "password_hash": hash_password("12345"),
            "role": "Production",
            "created_at": datetime.utcnow(),
            "active": True
        },
        {
            "username": "audit",
            "full_name": "JLR Auditor",
            "password_hash": hash_password("12345"),
            "role": "Auditor",
            "created_at": datetime.utcnow(),
            "active": True
        },
        {
            "username": "user",
            "full_name": "Station Operator",
            "password_hash": hash_password("12345"),
            "role": "User",
            "created_at": datetime.utcnow(),
            "active": True
        }
    ]

    print(f"Seeding users to database: {DB_NAME}")
    
    for u in test_users:
        if users_col.find_one({"username": u["username"]}):
            print(f"User {u['username']} already exists. Updating password...")
            users_col.update_one({"username": u["username"]}, {"$set": {"password_hash": u["password_hash"], "role": u["role"]}})
        else:
            users_col.insert_one(u)
            print(f"Created user: {u['username']} ({u['role']})")

    print("\n✅ Seeding Complete!")
    print("\nAvailable Logins (Password: 12345):")
    for u in test_users:
        print(f" - {u['role']}: {u['username']}")

if __name__ == "__main__":
    seed_users()
