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
    operation_code: str | None = None
    operation_label: str | None = None
    stage: str | None = None
    origin_event: str | None = None
    http_status: int | None
    duration_ms: int | None
    success: bool
    http_success: bool = False
    functional_success: bool = False
    request_format: str = "text"
    response_format: str = "text"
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
    limit: int
    offset: int
    page: int
    page_size: int
    total_pages: int
