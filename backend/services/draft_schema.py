"""What Gemini must return for the body of a draft."""
from pydantic import BaseModel


class DraftParagraph(BaseModel):
    text: str
    cites: list[str]


class DraftBody(BaseModel):
    paragraphs: list[DraftParagraph]