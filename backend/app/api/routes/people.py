from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select, SQLModel
from typing import List, Optional
from pydantic import BaseModel

from app.db.session import get_session
from app.models import Person, Image, ImageRead, User
from app.core import security

router = APIRouter()


class PersonRead(SQLModel):
    id: int
    name: str
    cover_photo: Optional[str] = None
    photo_count: int = 0


class PersonUpdate(BaseModel):
    name: str


class MergeRequest(BaseModel):
    target_id: int
    source_ids: List[int]


@router.get("/", response_model=List[PersonRead])
def read_people(session: Session = Depends(get_session)):
    people = session.exec(select(Person).where(Person.is_deleted == False)).all()
    result = []
    updated_any = False
    for p in people:
        active_faces = [f for f in p.faces if not f.is_deleted]
        count = len(active_faces)
        if count == 0:
            p.is_deleted = True
            session.add(p)
            updated_any = True
            continue
        
        cover = None
        best_face = None
        # Prioritize single-face images
        for f in active_faces:
            if f.image and len(f.image.faces) == 1:
                best_face = f
                break
        if not best_face:
            for f in active_faces:
                if f.image:
                    best_face = f
                    break

        if best_face:
            cover = f"images/face/{best_face.id}"

        result.append(
            PersonRead(id=p.id, name=p.name, cover_photo=cover, photo_count=count)
        )
    if updated_any:
        session.commit()
    return result


@router.get("/{person_id}", response_model=PersonRead)
def read_person(person_id: int, session: Session = Depends(get_session)):
    p = session.get(Person, person_id)
    if not p or p.is_deleted:
        raise HTTPException(status_code=404, detail="Person not found")

    active_faces = [f for f in p.faces if not f.is_deleted]
    count = len(active_faces)
    if count == 0:
        p.is_deleted = True
        session.add(p)
        session.commit()
        raise HTTPException(status_code=404, detail="Person not found")

    cover = None
    best_face = None
    for f in active_faces:
        if f.image and len(f.image.faces) == 1:
            best_face = f
            break
    if not best_face:
        for f in active_faces:
            if f.image:
                best_face = f
                break

    if best_face:
        cover = f"images/face/{best_face.id}"

    return PersonRead(id=p.id, name=p.name, cover_photo=cover, photo_count=count)


@router.put("/{person_id}", response_model=Person)
def update_person(
    person_id: int, person_update: PersonUpdate, session: Session = Depends(get_session)
):
    db_person = session.get(Person, person_id)
    if not db_person or db_person.is_deleted:
        raise HTTPException(status_code=404, detail="Person not found")
    db_person.name = person_update.name
    session.add(db_person)
    session.commit()
    session.refresh(db_person)
    return db_person


@router.post("/merge")
def merge_people(
    request: MergeRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(security.get_current_user),
):
    target = session.get(Person, request.target_id)
    if not target or target.is_deleted:
        raise HTTPException(status_code=404, detail="Target person not found")

    for source_id in request.source_ids:
        if source_id == request.target_id:
            continue
        source = session.get(Person, source_id)
        if not source or source.is_deleted:
            continue

        # Reassign faces
        # Using list(source.faces) to avoid modification issues while iterating
        for face in list(source.faces):
            face.person_id = target.id
            session.add(face)

        source.is_deleted = True
        session.add(source)

    session.commit()
    return {
        "status": "success",
        "message": f"Merged {len(request.source_ids)} people into {target.name}",
    }


@router.get("/{person_id}/images", response_model=List[ImageRead])
def read_person_images(person_id: int, session: Session = Depends(get_session)):
    person = session.get(Person, person_id)
    if not person or person.is_deleted:
        raise HTTPException(status_code=404, detail="Person not found")

    result = []
    for face in person.faces:
        if face.image_id and not face.is_deleted:
            img = session.get(Image, face.image_id)
            if img and not img.is_deleted:
                data = img.dict()
                data["face_id"] = face.id
                read_img = ImageRead(**data)
                result.append(read_img)
                
    result.sort(key=lambda x: x.capture_date or x.timestamp, reverse=True)
    return result


class SuggestionResolveRequest(BaseModel):
    suggestion_type: str  # "name_person" or "verify_face"
    person_id: int
    face_id: Optional[int] = None
    accepted: bool
    new_name: Optional[str] = None


from app.models import Face

@router.get("/suggestions/next")
def get_suggestion(session: Session = Depends(get_session)):
    # 1. Look for unnamed clustered people (name starts with "Person ")
    people = session.exec(select(Person).where(Person.is_deleted == False)).all()
    unnamed_candidates = [p for p in people if p.name.startswith("Person ") and any(not f.is_deleted for f in p.faces)]
    
    if unnamed_candidates:
        import random
        p = random.choice(unnamed_candidates)
        active_faces = [f for f in p.faces if not f.is_deleted]
        cover = None
        if active_faces:
            cover = f"images/face/{active_faces[0].id}"
        return {
            "type": "name_person",
            "person_id": p.id,
            "current_name": p.name,
            "cover_photo": cover,
            "question": "Do you know who this is?"
        }
        
    # 2. If no unnamed people, try to verify face matches in named people (excluding "Unknown" and "Person ")
    named_people = [p for p in people if not p.name.startswith("Person ") and p.name != "Unknown" and len([f for f in p.faces if not f.is_deleted]) >= 2]
    if named_people:
        import random
        p = random.choice(named_people)
        active_faces = [f for f in p.faces if not f.is_deleted]
        if len(active_faces) >= 2:
            candidate_face = active_faces[-1]
            rep_face = active_faces[0]
            
            rep_cover = f"images/face/{rep_face.id}"
            cand_cover = f"images/face/{candidate_face.id}"
            
            return {
                "type": "verify_face",
                "person_id": p.id,
                "person_name": p.name,
                "representative_cover": rep_cover,
                "face_id": candidate_face.id,
                "face_cover": cand_cover,
                "question": f"Is this {p.name}?"
            }
            
    return {"type": "none"}


@router.post("/suggestions/resolve")
def resolve_suggestion(req: SuggestionResolveRequest, session: Session = Depends(get_session)):
    if req.suggestion_type == "name_person":
        p = session.get(Person, req.person_id)
        if not p or p.is_deleted:
            raise HTTPException(status_code=404, detail="Person not found")
        if req.accepted and req.new_name and req.new_name.strip():
            # Check if person with this name already exists
            existing = session.exec(select(Person).where(Person.name == req.new_name.strip(), Person.is_deleted == False)).first()
            if existing:
                for face in list(p.faces):
                    face.person_id = existing.id
                    session.add(face)
                p.is_deleted = True
                session.add(p)
                session.commit()
                return {"status": "success", "action": "merged", "target_id": existing.id}
            else:
                p.name = req.new_name.strip()
                session.add(p)
                session.commit()
                return {"status": "success", "action": "renamed"}
                
    elif req.suggestion_type == "verify_face":
        if req.accepted:
            return {"status": "success", "action": "confirmed"}
        else:
            face = session.get(Face, req.face_id)
            if not face or face.is_deleted:
                raise HTTPException(status_code=404, detail="Face not found")
            
            person_count = len(session.exec(select(Person)).all())
            new_person = Person(name=f"Person {person_count + 1}")
            session.add(new_person)
            session.commit()
            session.refresh(new_person)
            
            face.person_id = new_person.id
            session.add(face)
            session.commit()
            return {"status": "success", "action": "split", "new_person_id": new_person.id}
            
    return {"status": "error", "message": "Invalid suggestion type"}
