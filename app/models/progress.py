from pydantic import BaseModel, Field


class Progress(BaseModel):
    percent: int = Field(ge=0, le=100, description="How much of the conversion is done")
    message: str = Field(description="What it is doing, in Calibre's words. Empty at the start")
