from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ConsumptionCfopModel(Base):
    __tablename__ = "consumption_cfop"

    cfop: Mapped[str] = mapped_column(
        String(4),
        primary_key=True,
        comment="CFOP considerado de uso e consumo",
    )
