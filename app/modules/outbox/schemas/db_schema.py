from datetime import datetime, timedelta

from pydantic import BaseModel, Field, model_validator

from app.shared.util import default_utc_now


class OutBoxPayload(BaseModel):
    quotation_id: int
    quotation_number: str | None = None
    created_at: datetime = Field(default_factory=default_utc_now)
    deadline: datetime = Field(
        default_factory=lambda: default_utc_now() + timedelta(days=3)
    )

    # opcionais
    supplier_id: int | None = None
    file_path: str | None = None
    ref: str | None = None
    purchase_order: str | None = None
    operacao_fiscal: str | None = None
    requested_by: str | None = None
    request_reason: str | None = None
    previous_event_id: int | None = None


class OutboxEventCreate(BaseModel):
    aggregate_type: str = Field(..., max_length=50)
    aggregate_id: int
    tracking_id: int
    event_type: str = Field(..., max_length=50)

    # 🔑 Chave de agrupamento do processo lógico
    group_key: str | None = Field(default=None, max_length=255)

    payload: OutBoxPayload

    locked_by: str | None = None
    locked_at: datetime | None = None
    enqued_by: str  # Nome da função que enfileira o evento

    model_config = {
        "extra": "forbid",
        "from_attributes": True,
    }

    @model_validator(mode="after")
    def build_group_key(self):
        if not self.group_key:
            self.group_key = (
                f"{self.aggregate_type}:{self.aggregate_id}:{self.event_type}"
            )
        return self


class OutboxEventRead(BaseModel):
    id: int
    aggregate_type: str
    aggregate_id: int
    event_type: str
    payload: OutBoxPayload

    error_message: str | None
    processed_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class OutboxEventUpdate(BaseModel):
    processed: bool | None = None
    error_message: str | None = None
    processed_at: datetime | None = None

    model_config = {"extra": "forbid"}
