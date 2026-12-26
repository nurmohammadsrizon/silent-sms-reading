import os
from datetime import datetime, timezone
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, status
from pydantic import BaseModel, Field, ConfigDict
from pymongo import MongoClient, DESCENDING
from pymongo.errors import DuplicateKeyError

load_dotenv()
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
MONGODB_DATABASE = os.getenv("MONGODB_DATABASE", "blaze_notification_bridge")
API_TOKEN = os.getenv("BLAZE_API_TOKEN")
if not API_TOKEN:
    raise RuntimeError("BLAZE_API_TOKEN must be set in the environment")

client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
db = client[MONGODB_DATABASE]
notifications = db["notifications"]
notifications.create_index([("device_id", 1), ("event_id", 1)], unique=True)
notifications.create_index([("received_at", DESCENDING)])

app = FastAPI(title="Blaze Notification Bridge API", version="1.0.0")


class NotificationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    event_id: str = Field(min_length=8, max_length=80)
    device_id: str = Field(min_length=1, max_length=120)
    package_name: str = Field(min_length=1, max_length=255)
    app_name: Optional[str] = Field(default=None, max_length=255)
    title: Optional[str] = Field(default=None, max_length=2000)
    message: Optional[str] = Field(default=None, max_length=10000)
    posted_at: int = Field(ge=0)


def require_token(authorization: Optional[str]):
    if authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API token")


@app.get("/health")
def health():
    try:
        client.admin.command("ping")
        return {"status": "ok", "database": "connected"}
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.post("/api/v1/notifications")
def create_notification(payload: NotificationIn, authorization: Optional[str] = Header(default=None)):
    require_token(authorization)
    document = payload.model_dump()
    document["received_at"] = datetime.now(timezone.utc)
    try:
        result = notifications.insert_one(document)
        return {"success": True, "id": str(result.inserted_id), "duplicate": False}
    except DuplicateKeyError:
        return {"success": True, "duplicate": True, "event_id": payload.event_id}


@app.get("/api/v1/notifications")
def list_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    skip: int = Query(default=0, ge=0),
    device_id: Optional[str] = Query(default=None, max_length=120),
    authorization: Optional[str] = Header(default=None),
):
    require_token(authorization)
    query = {"device_id": device_id} if device_id else {}
    cursor = notifications.find(query, {"_id": 0}).sort("received_at", DESCENDING).skip(skip).limit(limit)
    items = list(cursor)
    for item in items:
        if isinstance(item.get("received_at"), datetime):
            item["received_at"] = item["received_at"].isoformat()
    return {"count": len(items), "limit": limit, "skip": skip, "items": items}
