import re
import unicodedata
from urllib.parse import quote

from app.core.config import settings


def sanitize_x3(text: str) -> str:
    text = text.upper()

    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))

    # remove caracteres especiais
    text = re.sub(r'["\'`]', '', text)

    # remove espaços duplicados
    text = re.sub(r"\s+", " ", text).strip()
    return text


def mount_bpsupplier_url(name: str) -> str:
    where = f"BPSNAM LIKE '{name}%'"
    return (
        settings.x3_base_url + "/BPSUPPLIER?representation=BPSUPPLIER.$query"
        "&where=" + quote(where, safe="$")
    )


def mount_product_url(name: str) -> str:
    safe_name = sanitize_x3(name)
    where = f"PLMITMREF LIKE '%{safe_name}%'"

    return (
        f"{settings.x3_base_url}/ITMMASTER"
        f"?representation=ITMMASTER.$query"
        f"&where={quote(where, safe='')}"
    )
