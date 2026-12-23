from __future__ import annotations
from passlib.context import CryptContext
from itsdangerous import URLSafeSerializer, BadSignature
from fastapi import Request

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
SECRET_KEY = __import__("os").environ.get("FESTIVAL_SECRET", "dev-secret-change-in-prod-2026")
serializer = URLSafeSerializer(SECRET_KEY, salt="festival-session")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)

def create_session(user_id: int, role: str) -> str:
    return serializer.dumps({"uid": user_id, "role": role})

def read_session(request: Request):
    cookie = request.cookies.get("fest_session")
    if not cookie:
        return None
    try:
        return serializer.loads(cookie)
    except BadSignature:
        return None
