from pydantic import BaseModel, Field


class ClicheMention(BaseModel):
    expression: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class ClicheExtraction(BaseModel):
    cliches: list[ClicheMention] = Field(default_factory=list)