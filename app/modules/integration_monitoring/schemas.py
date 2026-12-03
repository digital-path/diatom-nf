from datetime import datetime

from pydantic import BaseModel


class X3IntegrationSummarySchema(BaseModel):
    id: str
    tracking_id: int | None
    outbox_event_id: int | None
    order_number: str | None
    occurred_at: datetime
    method: str
    operation: str | None
    http_status: int | None
    duration_ms: int | None
    success: bool
    correlation_id: str


class X3IntegrationDetailSchema(X3IntegrationSummarySchema):
    url: str
    content_type: str | None
    request_payload: str | None
    response_payload: str | None
    exception: str | None


class X3IntegrationListSchema(BaseModel):
    data: list[X3IntegrationSummarySchema]
    total: int
