from pydantic import BaseModel


class SearchHit(BaseModel):
    url: str
    title: str
    snippet: str
    provider: str


class FetchResult(BaseModel):
    url: str
    status: str
    title: str = ""
    markdown: str = ""
    error: str | None = None
