from typing import Optional, List
from sqlalchemy import Column
from sqlmodel import SQLModel, Field
from pgvector.sqlalchemy import Vector

class FaceCluster(SQLModel, table=True):
    __tablename__ = "face_cluster"

    id: Optional[int] = Field(default=None, primary_key=True)
    centroid: List[float] = Field(sa_column=Column(Vector(128)))
    representative_face_id: Optional[int] = Field(default=None)
    person_id: Optional[int] = Field(default=None, foreign_key="person.id")
