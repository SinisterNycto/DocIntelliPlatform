import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from svix.webhooks import Webhook, WebhookVerificationError

from app.core.config import settings
from app.core.database import get_db
from app.services.projects import request_org_deletion, request_user_deletion

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/clerk", include_in_schema=False)
async def clerk_webhook(
    request: Request,
    svix_id: str = Header(None, alias="svix-id"),
    svix_timestamp: str = Header(None, alias="svix-timestamp"),
    svix_signature: str = Header(None, alias="svix-signature"),
    db=Depends(get_db),
):
    if not settings.CLERK_WEBHOOK_SECRET:
        logger.error("CLERK_WEBHOOK_SECRET is not set")
        raise HTTPException(status_code=500, detail="Server configuration error")

    if not svix_id or not svix_timestamp or not svix_signature:
        raise HTTPException(status_code=400, detail="Missing Svix headers")

    payload = await request.body()

    try:
        Webhook(settings.CLERK_WEBHOOK_SECRET).verify(
            payload,
            {
                "svix-id": svix_id,
                "svix-timestamp": svix_timestamp,
                "svix-signature": svix_signature,
            },
        )
    except WebhookVerificationError as e:
        logger.warning(f"Webhook verification failed: {e}")
        raise HTTPException(status_code=400, detail="Invalid webhook signature") from e

    # svix >= 2 returns None from verify(); parse the body we just verified.
    event = json.loads(payload)

    event_type = event.get("type")
    data = event.get("data") or {}
    if event_type == "user.deleted":
        user_id = data.get("id")
        if user_id:
            await request_user_deletion(db, user_id)
    elif event_type == "organization.deleted":
        await request_org_deletion(db, data.get("id"))

    return {"success": True}
