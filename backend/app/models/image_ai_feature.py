from typing import Optional, List
from sqlalchemy import Column
from sqlmodel import SQLModel, Field
from pgvector.sqlalchemy import Vector

class ImageAIFeature(SQLModel, table=True):
    __tablename__ = "image_ai_feature"

    image_id: int = Field(primary_key=True, foreign_key="image.id")
    clip_embedding: Optional[List[float]] = Field(default=None, sa_column=Column(Vector(512)))
    ocr_text: Optional[str] = Field(default=None)
    
    clip_processed: bool = Field(default=False)
    ocr_processed: bool = Field(default=False)
