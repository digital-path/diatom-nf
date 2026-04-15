from typing import TypedDict


class SearchResultDict(TypedDict):
    name: str
    code: str
    precision: int | None
