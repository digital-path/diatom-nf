from app.core.config import settings


def mount_pthnum_url(key: str) -> str:
    return (
        settings.x3_base_url
        + f"/YVSPYT7?representation=YVSPYT7.$query&where=PTHNUM eq '{key}'"
    )