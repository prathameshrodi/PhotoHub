from typing import Optional, List, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship
from sqlalchemy import Column, LargeBinary
from pgvector.sqlalchemy import Vector

if TYPE_CHECKING:
    from .image import Image
    from .person import Person
    from .face_cluster import FaceCluster


class Face(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    encoding: str  # JSON string of list[float]

    image_id: Optional[int] = Field(default=None, foreign_key="image.id")
    is_deleted: bool = Field(default=False)
    image: Optional["Image"] = Relationship(back_populates="faces")

    person_id: Optional[int] = Field(default=None, foreign_key="person.id")
    person: Optional["Person"] = Relationship(back_populates="faces")

    cluster_id: Optional[int] = Field(default=None, foreign_key="face_cluster.id")
    face_embedding: Optional[List[float]] = Field(default=None, sa_column=Column(Vector(128)))
    thumbnail: Optional[bytes] = Field(default=None, sa_column=Column(LargeBinary))
