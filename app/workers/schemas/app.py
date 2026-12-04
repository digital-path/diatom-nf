import re
import unicodedata
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, computed_field


def normalize_name(name: str) -> str:
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = name.lower()
    name = re.sub(r"\b(ltda|s\.a\.|sa|me|epp)\b", "", name)
    name = re.sub(r"[^a-z0-9 ]", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def normalize_ind_db(text: str) -> str:
    return (
        unicodedata.normalize("NFKD", text)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
        .strip()
    )


class ProductBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str
    code: str
    quantity: int | Decimal

    @computed_field
    @property
    def normalized_name(self) -> str:
        return normalize_ind_db(self.name)


class ProductRow(ProductBase):
    """Schema de produto para lidar com o dataframe.

    Arguments:
        ProductBase -- Schema de produto
    """

    code: str | None = None
    item_id: int | None = None
    unidade: str | None = None
    ncm: str | None = None

    model_config = ConfigDict(coerce_numbers_to_str=True)


class ProductCreate(ProductBase):
    id: int | None = None


class ProductResultDB(ProductBase):
    id: int
