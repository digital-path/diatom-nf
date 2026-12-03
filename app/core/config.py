from decimal import Decimal

from pydantic import Field, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    _x3_base_url: str = "http://186.233.223.22:3120/"
    x3_base_url: str = _x3_base_url + "api1/x3/erp/DIAHOMX"
    x3_base_send_url: str = (
        _x3_base_url
        + "soap-generic/syracuse/collaboration/syracuse/CAdxWebServiceXmlCC"
    )
    DATABASE_URI: str
    REDIS_DSN: RedisDsn
    user_x3: str = Field(alias="USERX3")
    password_x3: str = Field(alias="PASSWORDX3")
    xml_match_confidence_threshold: Decimal = Field(default=Decimal("0.90"), ge=0, le=1)
    xml_match_min_margin: Decimal = Field(default=Decimal("0.10"), ge=0, le=1)
    purchase_order_page_size: int = Field(default=25, ge=1, le=50)
    purchase_order_max_page_size: int = Field(default=50, ge=1, le=50)
    x3_monitor_access_token: str | None = None
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


settings = Config()
