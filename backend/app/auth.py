import hashlib
import hmac
import os
import time

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .config import settings
from .db import Workspace, get_db


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000).hex()


def verify_password(pw: str, stored: str) -> bool:
    salt, digest = stored.split("$")
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex(), digest)


def token_for(ws: Workspace) -> str:
    return jwt.encode({"sub": str(ws.id), "exp": int(time.time()) + 7 * 86400}, settings.jwt_secret, algorithm="HS256")


def current_workspace(authorization: str = Header(default=""), db: Session = Depends(get_db)) -> Workspace:
    try:
        wid = int(jwt.decode(authorization.removeprefix("Bearer "), settings.jwt_secret, algorithms=["HS256"])["sub"])
    except Exception:
        raise HTTPException(401, "Please log in again.")
    ws = db.get(Workspace, wid)
    if not ws:
        # e.g. the free-tier SQLite database was reset by a redeploy while this token was still valid
        raise HTTPException(401, "Your session has expired or this workspace no longer exists. Please log in again.")
    return ws
