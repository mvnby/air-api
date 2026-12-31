from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from services.google_merchant_feed import stream_xml

router = APIRouter(tags=["api"])


@router.get(
    "/v1/feeds/google-merchant.xml",
    operation_id="get_google_merchant_feed",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/xml": {"schema": {"type": "string"}}}}},
)
async def get_google_merchant_feed(session: AsyncSession = Depends(get_session)):
    """Public MVN.by equipment RSS. No tenant selection, credentials or diagnostics."""
    return StreamingResponse(
        stream_xml(session),
        media_type="application/xml; charset=utf-8",
        headers={"Cache-Control": "public, max-age=300"},
    )
