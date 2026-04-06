from urllib.parse import quote

from app.core.config import settings


def mount_supplier_url(cnpj: str) -> str:
    return (
        settings.x3_base_url
        + f"/YVSPYT1?representation=YVSPYT1.$query&where=XQBPACRN eq '{cnpj}'"
    )


def mount_cnpj_fornecedor_url(cnpj_fornecedor: str, qtd_items: int = 50) -> str:
    return f"{settings.x3_base_url}/YVSPYT2?representation=YVSPYT2.$query&key=lt&where=XQBPACRN eq '{quote(cnpj_fornecedor)}'&count={qtd_items}"


def mount_pohnum_url(pohnum: str, qtd_items: int = 50) -> str:
    return f"{settings.x3_base_url}/YVSPYT5?representation=YVSPYT5.$query&key=lt&where=POHNUM eq '{quote(pohnum)}'&count={qtd_items}"
