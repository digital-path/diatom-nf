from app.core.config import settings


def sanitize_x3(text: str) -> str:
    return text.replace('"', "").strip()


def mount_pohnum_url(pohnum: str, api_version: str = "2") -> str:
    return (
        settings.x3_base_url
        + f"/YVSPYT{api_version}?representation=YVSPYT{api_version}.$query&where=POHNUM eq '{pohnum}'"
    )


def mount_pthnum_url(key: str) -> str:
    return (
        settings.x3_base_url
        + f"/YVSPYT4?representation=YVSPYT4.$query&where=CHAVENFE eq '{key}'"
    )
