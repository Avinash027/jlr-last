from fastapi import HTTPException, Header, Depends
from typing import Optional
import secrets
from datetime import datetime, timedelta
import bcrypt
from database import get_users_collection, get_sessions_collection, serialize_doc

# In-memory session store (for simplicity, you can move to DB later)
sessions = {}

async def create_session(user_id: str, username: str, role: str) -> str:
    session_token = secrets.token_urlsafe(32)
    sessions_col = get_sessions_collection()

    await sessions_col.insert_one({
        "token": session_token,
        "user_id": user_id,
        "username": username,
        "role": role,
        "created_at": datetime.utcnow()
    })

    return session_token

async def get_current_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")

    token = authorization.replace("Bearer ", "")
    sessions_col = get_sessions_collection()
    session = await sessions_col.find_one({"token": token})

    if not session:
        raise HTTPException(status_code=401, detail="Invalid session")

    return serialize_doc(session)

async def require_role(required_role: str):
    async def role_checker(current_user: dict = Depends(get_current_user)):
        if current_user["role"] != required_role:
            raise HTTPException(status_code=403, detail=f"Access denied. Required role: {required_role}")
        return current_user
    return role_checker

async def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

async def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
