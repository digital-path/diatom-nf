from pydantic import Field, RedisDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    _x3_base_url: str = "http://186.233.223.22:3120/"
    x3_base_url: str = _x3_base_url + "api1/x3/erp/DIAHOMX"
    x3_base_send_url: str = (
        _x3_base_url
        + "soap-generic/syracuse/collaboration/syracuse/CAdxWebServiceXmlCC"
    )
    user_x3: str = Field(alias="USERX3")
    password_x3: str = Field(alias="PASSWORDX3")
    DATABASE_URI: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/app"
    )
    redis_dsn: RedisDsn = Field("redis://localhost:6379/0")
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )


settings = Config()
