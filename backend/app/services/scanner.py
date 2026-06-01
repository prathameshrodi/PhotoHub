import os
import json
import logging
import numpy as np
import io
import base64
import multiprocessing
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional
from celery import shared_task

from sqlmodel import Session, select
from app.models import Image, Person, Face, ImageAIFeature, FaceCluster
from app.db.session import engine
from app.services import metadata
from app.core import config
import os

from PIL import Image as PILImage
from pillow_heif import register_heif_opener

register_heif_opener()

# Setup Scanner Logger
logger = logging.getLogger("scanner")
logger.setLevel(logging.INFO)
scanner_handler = logging.FileHandler(
    os.path.join(config.settings.LOG_DIR, "scanner.log")
)
scanner_handler.setFormatter(
    logging.Formatter("%(asctime)s - SCANNER - %(levelname)s - %(message)s")
)
logger.addHandler(scanner_handler)

DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Global availabilities for WORKER Check
try:
    import face_recognition
    FACE_REC_AVAILABLE = True
except ImportError:
    FACE_REC_AVAILABLE = False
    logger.warning("face_recognition not installed. Skipping face detection.")
except Exception as e:
    import traceback
    traceback.print_exc()
    logger.error(f"{e}")

try:
    import reverse_geocoder as rg
    RG_AVAILABLE = True
except ImportError:
    RG_AVAILABLE = False
    logger.warning("reverse_geocoder not installed. Location names will be missing.")

# Initialize thread-unsafe or high-overhead models once globally
if RG_AVAILABLE:
    try:
        rg.search((37.7749, -122.4194), mode=1)
    except Exception:
        pass

if FACE_REC_AVAILABLE:
    try:
        _dummy = np.zeros((10, 10, 3), dtype=np.uint8)
        face_recognition.face_locations(_dummy, model="hog")
    except Exception:
        pass

ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".JPG", ".JPEG", ".PNG", ".heic", ".HEIC", ".heif"
}
TOLERANCE = 0.6
PREFIX = "data:image/jpeg;base64,"

def generate_thumbnail(file_path: str, max_size=(300, 300)) -> Optional[bytes]:
    try:
        with PILImage.open(file_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail(max_size)
            buffered = io.BytesIO()
            img.save(buffered, format="JPEG", quality=70)
            return buffered.getvalue()
    except Exception as e:
        # Worker logger might not flush to main log easily, print is safer for debug if needed
        return None

def generate_placeholder(file_path: str) -> Optional[str]:
    try:
        with PILImage.open(file_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail((16, 16))
            buffered = io.BytesIO()
            img.save(buffered, format="JPEG", quality=40)
            import base64
            base64_data = base64.b64encode(buffered.getvalue()).decode("utf-8")
            return f"data:image/jpeg;base64,{base64_data}"
    except Exception:
        return None

def resolve_location(lat, lon):
    if not RG_AVAILABLE or lat is None or lon is None:
        return None
    try:
        # Suppress RG print output if possible, it can be noisy
        results = rg.search((lat, lon), mode=1) # mode=1 single threaded usually safer inside processes? or mode=2
        if results:
            return f"{results[0]['name']}, {results[0]['cc']}"
    except Exception:
        pass
    return None

def get_face_encodings(file_path: str) -> List[List[float]]:
    if not FACE_REC_AVAILABLE:
        return []
    try:
        # Safely open with PIL to check dimensions and downscale large photos
        with PILImage.open(file_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            
            # Limit maximum dimension to 1600px
            max_dim = 1600
            if img.width > max_dim or img.height > max_dim:
                img.thumbnail((max_dim, max_dim))
            
            # Convert to numpy array directly
            image_data = np.array(img)

        face_locations = face_recognition.face_locations(image_data, model="hog")
        encodings = face_recognition.face_encodings(image_data, face_locations)
        return [enc.tolist() for enc in encodings]
    except Exception as e:
        logger.error(f"Error extracting face encodings for {file_path}: {e}")
        return []

# --- WORKER FUNCTIONS (Must be top level) ---

# --- WORKER FUNCTIONS (Must be top level) ---

@shared_task(name="process_thumbnail_task")
def process_thumbnail_task(batch_size: int = 200):
    with Session(engine) as session:
        # Get a batch of images that haven't been processed for thumbnails or are missing placeholders
        images = session.exec(
            select(Image)
            .where((Image.thumbnail_processed == False) | (Image.placeholder == None))
            .order_by(Image.id)
            .limit(batch_size)
        ).all()

        if not images:
            return

        for index, image in enumerate(images):
            try:
                # If thumbnail is missing, generate it
                if not image.thumbnail:
                    thumbnail_data = generate_thumbnail(image.path)
                    if thumbnail_data:
                        image.thumbnail = thumbnail_data
                
                # If base64 placeholder is missing, generate it
                if not image.placeholder:
                    placeholder_data = generate_placeholder(image.path)
                    if placeholder_data:
                        image.placeholder = placeholder_data

                image.thumbnail_processed = True
                check_all_processed(session, image)
                session.add(image)
                logger.info(f"Thumbnail/placeholder processed for image ID {image.id}")
            except Exception as e:
                logger.error(f"Error processing thumbnail/placeholder for {image.id}: {e}")
                session.rollback()
        
        session.commit()

@shared_task(name="process_location_task")
def process_location_task(batch_size: int = 200):
    with Session(engine) as session:
        # Get a batch of images that haven't been processed for location
        images = session.exec(
            select(Image)
            .where(Image.location_processed == False)
            .order_by(Image.id)
            .limit(batch_size)
        ).all()

        if not images:
            return

        for index, image in enumerate(images):
            try:
                if image.latitude is not None and image.longitude is not None:
                    location_name = resolve_location(image.latitude, image.longitude)
                    if location_name:
                        image.location = location_name
                image.location_processed = True
                check_all_processed(session, image)
                session.add(image)
                logger.info(f"Location resolved for image ID {image.id}")
            except Exception as e:
                logger.error(f"Error processing location for {image.id}: {e}")
                session.rollback()
        
        session.commit()

def get_face_locations_and_encodings(file_path: str):
    if not FACE_REC_AVAILABLE:
        return [], []
    try:
        with PILImage.open(file_path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            max_dim = 1600
            if img.width > max_dim or img.height > max_dim:
                img.thumbnail((max_dim, max_dim))
            image_data = np.array(img)
        face_locations = face_recognition.face_locations(image_data, model="hog")
        encodings = face_recognition.face_encodings(image_data, face_locations)
        return face_locations, [enc.tolist() for enc in encodings]
    except Exception as e:
        logger.error(f"Error extracting face encodings/locations for {file_path}: {e}")
        return [], []


@shared_task(name="process_faces_task")
def process_faces_task(batch_size: int = 100):
    with Session(engine) as session:
        images = session.exec(
            select(Image)
            .where(Image.faces_processed == False)
            .order_by(Image.id)
            .limit(batch_size)
        ).all()

        if not images:
            return

        for index, image in enumerate(images):
            try:
                locations, encodings = get_face_locations_and_encodings(image.path)
                if encodings:
                    register_faces_for_image_v2(session, image, locations, encodings)
                image.faces_processed = True
                check_all_processed(session, image)
                session.add(image)
                logger.info(f"Faces processed for image ID {image.id}")
            except Exception as e:
                logger.error(f"Error processing faces for {image.id}: {e}")
                session.rollback()

        session.commit()

def check_all_processed(session, image: Image):
    if image.thumbnail_processed and image.location_processed and image.faces_processed:
        image.is_processed = True


@shared_task(name="scan_all_configured_directories_task")
def scan_all_configured_directories():
    logger.info("Starting scheduled scan of all configured directories...")
    photos_dir = os.environ.get("PHOTOS_DIR") or os.environ.get("PHOTOS_DIR_ENV")
    if not photos_dir:
        logger.error("PHOTOS_DIR not set. Scheduled scan aborted.")
        return

    # Handle multiple paths
    paths = [p.strip() for p in photos_dir.split(";") if p.strip()]
    if not paths:
        logger.error("No valid paths in PHOTOS_DIR.")
        return

    for path in paths:
        if os.path.exists(path):
            # Not calling .delay() here because we want the beat worker
            # to trigger the scan and wait for it?
            # Actually, standard practice is to delay individual scans if there are many.
            scan_directory.delay(path)
        else:
            logger.warning(f"Scan path not found: {path}")

    logger.info("Scheduled scan complete.")

@shared_task(name="scan_directory_task")
def scan_directory(root_dir: str):
    logger.info(f"Scanning {root_dir}...")

    found_files = []
    # 1. Collect paths
    for root, dirs, files in os.walk(root_dir):
        for file in files:
            if file.startswith("._"):
                continue
            if os.path.splitext(file)[1].lower() in ALLOWED_EXTENSIONS:
                found_files.append(os.path.join(root, file))

    if not found_files:
        logger.info("No images found in directory.")
        return

    # 2. Check existing to avoid processing again
    with Session(engine) as session:
        # We only need to check if the path exists
        # Optimization: use a set of existing paths
        existing_paths = set(session.exec(select(Image.path)).all())

    new_files = [f for f in found_files if f not in existing_paths]

    if not new_files:
        logger.info("No new images to process.")
        return

    logger.info(f"Found {len(new_files)} new images. Registering...")

    # 3. Quick Registration
    total_registered = 0
    with Session(engine) as session:
        for index, file_path in enumerate(new_files):
            try:
                # 1. Extract Minimal Metadata (mostly dates)
                meta = metadata.extract_metadata(file_path)

                img = Image(
                    path=file_path,
                    filename=os.path.basename(file_path),
                    capture_date=meta.get("capture_date"),
                    latitude=meta.get("latitude"),
                    longitude=meta.get("longitude"),
                    format=meta.get("format"),
                    thumbnail_processed=False,
                    location_processed=False,
                    faces_processed=False,
                    is_processed=False,
                    is_deleted=False
                )
                session.add(img)
                total_registered += 1

                # Commit every 50 to keep it somewhat batchy but responsive
                if total_registered % 500 == 0:
                    session.commit()
                    logger.info(f"Registered {total_registered}/{len(new_files)} images...")
            except Exception as e:
                logger.error(f"Error registering {file_path}: {e}")
                session.rollback()

        session.commit() # Final commit
    logger.info(f"Scan complete. Registered {total_registered} new images for background processing.")

# Removed save_batch as logic is now handled by individual tasks

def register_faces_for_image_v2(session: Session, db_image: Image, locations, encodings: List[List[float]]):
    people = session.exec(select(Person)).all()
    
    img = None
    try:
        from PIL import Image as PILImage
        img = PILImage.open(db_image.path)
        if img.mode != "RGB":
            img = img.convert("RGB")
    except Exception as e:
        logger.error(f"Failed to open image {db_image.path} for face cropping: {e}")

    for idx, encoding_list in enumerate(encodings):
        encoding = np.array(encoding_list)
        match_found = False
        
        crop_bytes = None
        if img:
            try:
                top, right, bottom, left = locations[idx]
                width, height = img.size
                h = bottom - top
                w = right - left
                pad_h = int(h * 0.4)
                pad_w = int(w * 0.4)
                crop_top = max(0, top - pad_h)
                crop_bottom = min(height, bottom + pad_h)
                crop_left = max(0, left - pad_w)
                crop_right = min(width, right + pad_w)
                
                cropped = img.crop((crop_left, crop_top, crop_right, crop_bottom))
                cropped.thumbnail((200, 200))
                import io
                buffered = io.BytesIO()
                cropped.save(buffered, format="JPEG", quality=85)
                crop_bytes = buffered.getvalue()
            except Exception as e:
                logger.error(f"Failed to crop face idx {idx} from {db_image.path}: {e}")

        for person in people:
            if person.faces:
                try:
                    known_encoding = np.array(json.loads(person.faces[0].encoding))
                    match = face_recognition.compare_faces([known_encoding], encoding, tolerance=TOLERANCE)
                    if match[0]:
                        create_face_v2(session, db_image, person, encoding, crop_bytes)
                        match_found = True
                        break
                except:
                    continue

        if not match_found:
            new_person = Person(name=f"Person {len(people) + 1}")
            session.add(new_person)
            session.commit()
            session.refresh(new_person)
            create_face_v2(session, db_image, new_person, encoding, crop_bytes)
            people.append(new_person)


def create_face_v2(session: Session, db_image: Image, person: Person, encoding: np.ndarray, crop_bytes: Optional[bytes]):
    db_face = Face(
        image_id=db_image.id,
        person_id=person.id,
        encoding=json.dumps(encoding.tolist()),
        face_embedding=encoding.tolist(),
        thumbnail=crop_bytes
    )
    session.add(db_face)
    session.commit()
    if not person.faces:
         person.faces = [db_face]

# --- BACKGROUND SCANNER REMOVED IN FAVOR OF CELERY BEAT ---

# Lazy loading helpers for ML models to keep FastAPI startup extremely light
_clip_model = None
_ocr_reader = None

def get_clip_model():
    global _clip_model
    if _clip_model is None:
        import torch
        from sentence_transformers import SentenceTransformer
        device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info(f"Loading CLIP model on {device}...")
        _clip_model = SentenceTransformer('clip-ViT-B-32', device=device)
    return _clip_model

def get_ocr_reader():
    global _ocr_reader
    if _ocr_reader is None:
        import torch
        import easyocr
        gpu = torch.cuda.is_available()
        logger.info(f"Loading EasyOCR reader (GPU={gpu})...")
        _ocr_reader = easyocr.Reader(['en'], gpu=gpu)
    return _ocr_reader

@shared_task(name="process_clip_task")
def process_clip_task(batch_size: int = 50):
    with Session(engine) as session:
        # Find images that need CLIP embedding
        stmt = (
            select(Image)
            .join(ImageAIFeature, Image.id == ImageAIFeature.image_id, isouter=True)
            .where((ImageAIFeature.image_id == None) | (ImageAIFeature.clip_processed == False))
            .where(Image.is_deleted == False)
            .limit(batch_size)
        )
        images = session.exec(stmt).all()
        if not images:
            return

        model = get_clip_model()

        for image in images:
            try:
                feature = session.get(ImageAIFeature, image.id)
                if not feature:
                    feature = ImageAIFeature(image_id=image.id)
                    session.add(feature)

                if os.path.exists(image.path):
                    with PILImage.open(image.path) as img:
                        if img.mode != "RGB":
                            img = img.convert("RGB")
                        embedding = model.encode(img, normalize_embeddings=True)
                        feature.clip_embedding = embedding.tolist()
                        feature.clip_processed = True
                        session.add(feature)
                        logger.info(f"CLIP embedding generated for image ID {image.id}")
                else:
                    logger.warning(f"Image path does not exist for CLIP: {image.path}")
            except Exception as e:
                logger.error(f"Error processing CLIP for image ID {image.id}: {e}")
                session.rollback()

        session.commit()

@shared_task(name="process_ocr_task")
def process_ocr_task(batch_size: int = 50):
    with Session(engine) as session:
        # Find images that need OCR processing
        stmt = (
            select(Image)
            .join(ImageAIFeature, Image.id == ImageAIFeature.image_id, isouter=True)
            .where((ImageAIFeature.image_id == None) | (ImageAIFeature.ocr_processed == False))
            .where(Image.is_deleted == False)
            .limit(batch_size)
        )
        images = session.exec(stmt).all()
        if not images:
            return

        reader = get_ocr_reader()

        for image in images:
            try:
                feature = session.get(ImageAIFeature, image.id)
                if not feature:
                    feature = ImageAIFeature(image_id=image.id)
                    session.add(feature)

                if os.path.exists(image.path):
                    with PILImage.open(image.path) as img:
                        if img.mode != "RGB":
                            img = img.convert("RGB")
                        img_np = np.array(img)
                    results = reader.readtext(img_np, detail=0)
                    feature.ocr_text = " ".join(results) if results else ""
                    feature.ocr_processed = True
                    session.add(feature)
                    logger.info(f"OCR text processed for image ID {image.id}")
                else:
                    logger.warning(f"Image path does not exist for OCR: {image.path}")
            except Exception as e:
                logger.error(f"Error processing OCR for image ID {image.id}: {e}")
                session.rollback()

        session.commit()

@shared_task(name="cluster_faces_task")
def cluster_faces_task():
    from sklearn.cluster import DBSCAN
    from collections import defaultdict

    with Session(engine) as session:
        faces = session.exec(select(Face).where(Face.is_deleted == False)).all()
        if not faces:
            logger.info("No faces found to cluster.")
            return

        # Backfill face_embedding if missing
        updated_any = False
        for face in faces:
            if face.face_embedding is None and face.encoding:
                try:
                    enc_list = json.loads(face.encoding)
                    if len(enc_list) == 128:
                        face.face_embedding = enc_list
                        session.add(face)
                        updated_any = True
                except Exception as e:
                    logger.error(f"Error parsing encoding for face {face.id}: {e}")
        
        if updated_any:
            session.commit()
            faces = session.exec(select(Face).where(Face.is_deleted == False)).all()

        embeddings = []
        valid_faces = []
        for face in faces:
            if face.face_embedding is not None and len(face.face_embedding) == 128:
                embeddings.append(face.face_embedding)
                valid_faces.append(face)

        if len(embeddings) < 2:
            logger.info("Not enough faces to run clustering.")
            return

        X = np.array(embeddings)
        # Use Euclidean metric, threshold eps=0.55 (corresponds roughly to TOLERANCE=0.6 of dlib)
        db = DBSCAN(eps=0.55, min_samples=2, metric="euclidean").fit(X)
        labels = db.labels_

        groups = defaultdict(list)
        for idx, label in enumerate(labels):
            groups[label].append(valid_faces[idx])

        for label, group_faces in groups.items():
            if label == -1:
                # Noise: reset cluster_id
                for face in group_faces:
                    if face.cluster_id is not None:
                        face.cluster_id = None
                        session.add(face)
                continue

            # Centroid
            group_embeddings = [face.face_embedding for face in group_faces]
            centroid = np.mean(group_embeddings, axis=0).tolist()

            # Find matching existing cluster_id
            existing_cluster_counts = defaultdict(int)
            for face in group_faces:
                if face.cluster_id is not None:
                    existing_cluster_counts[face.cluster_id] += 1

            target_cluster_id = None
            if existing_cluster_counts:
                target_cluster_id = max(existing_cluster_counts, key=existing_cluster_counts.get)

            if target_cluster_id is not None:
                cluster = session.get(FaceCluster, target_cluster_id)
                if cluster:
                    cluster.centroid = centroid
                    cluster.representative_face_id = group_faces[0].id
                    session.add(cluster)
                else:
                    target_cluster_id = None

            if target_cluster_id is None:
                # Create a new Person for this group
                person_count = len(session.exec(select(Person)).all())
                person = Person(name=f"Person {person_count + 1}")
                session.add(person)
                session.commit()
                session.refresh(person)

                cluster = FaceCluster(
                    centroid=centroid,
                    representative_face_id=group_faces[0].id,
                    person_id=person.id
                )
                session.add(cluster)
                session.commit()
                session.refresh(cluster)
                target_cluster_id = cluster.id

            for face in group_faces:
                cluster = session.get(FaceCluster, target_cluster_id)
                if cluster and cluster.person_id:
                    face.person_id = cluster.person_id
                face.cluster_id = target_cluster_id
                session.add(face)

        session.commit()
        logger.info("Face clustering updated successfully via DBSCAN.")

@shared_task(name="encode_query_task")
def encode_query_task(query_text: str) -> List[float]:
    model = get_clip_model()
    embedding = model.encode(query_text, normalize_embeddings=True)
    return embedding.tolist()


@shared_task(name="crop_face_task")
def crop_face_task(face_id: int) -> Optional[str]:
    from app.db.session import get_session
    from app.models import Face, Image
    from PIL import Image as PILImage
    import face_recognition
    import numpy as np
    import json
    import io
    import os
    import base64
    
    session = next(get_session())
    face = session.get(Face, face_id)
    if not face or face.is_deleted:
        return None
        
    image = session.get(Image, face.image_id)
    if not image or image.is_deleted or not os.path.exists(image.path or ""):
        return None
        
    try:
        with PILImage.open(image.path) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            
            width, height = img.size
            image_np = np.array(img)
            
            face_locations = face_recognition.face_locations(image_np)
            if not face_locations:
                box_size = min(width, height, 300)
                left = (width - box_size) // 2
                top = (height - box_size) // 2
                cropped = img.crop((left, top, left + box_size, top + box_size))
            else:
                db_encoding = np.array(json.loads(face.encoding))
                face_encodings = face_recognition.face_encodings(image_np, face_locations)
                
                distances = face_recognition.face_distance(face_encodings, db_encoding)
                best_match_idx = np.argmin(distances)
                
                top, right, bottom, left = face_locations[best_match_idx]
                
                h = bottom - top
                w = right - left
                pad_h = int(h * 0.4)
                pad_w = int(w * 0.4)
                
                crop_top = max(0, top - pad_h)
                crop_bottom = min(height, bottom + pad_h)
                crop_left = max(0, left - pad_w)
                crop_right = min(width, right + pad_w)
                
                cropped = img.crop((crop_left, crop_top, crop_right, crop_bottom))
            
            cropped.thumbnail((200, 200))
            buffered = io.BytesIO()
            cropped.save(buffered, format="JPEG", quality=85)
            crop_bytes = buffered.getvalue()
            
            return base64.b64encode(crop_bytes).decode('utf-8')
    except Exception as e:
        logger.error(f"Error in crop_face_task for face {face_id}: {e}")
        return None


@shared_task(name="backfill_face_thumbnails_task")
def backfill_face_thumbnails_task():
    logger.info("Starting face thumbnail backfill task...")
    with Session(engine) as session:
        faces = session.exec(
            select(Face).where(Face.thumbnail == None, Face.is_deleted == False)
        ).all()
        
        if not faces:
            logger.info("No face thumbnails to backfill.")
            return
            
        logger.info(f"Found {len(faces)} faces to backfill.")
        
        from collections import defaultdict
        faces_by_image = defaultdict(list)
        for face in faces:
            faces_by_image[face.image_id].append(face)
            
        import face_recognition
        import numpy as np
        import json
        import io
        from PIL import Image as PILImage
        
        success_count = 0
        for image_id, image_faces in faces_by_image.items():
            image = session.get(Image, image_id)
            if not image or image.is_deleted or not os.path.exists(image.path or ""):
                continue
                
            try:
                with PILImage.open(image.path) as img:
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    
                    width, height = img.size
                    image_np = np.array(img)
                    
                    face_locations = face_recognition.face_locations(image_np)
                    if face_locations:
                        face_encodings = face_recognition.face_encodings(image_np, face_locations)
                        
                        for face in image_faces:
                            db_encoding = np.array(json.loads(face.encoding))
                            distances = face_recognition.face_distance(face_encodings, db_encoding)
                            if len(distances) > 0:
                                best_match_idx = np.argmin(distances)
                                if distances[best_match_idx] < 0.6:
                                    top, right, bottom, left = face_locations[best_match_idx]
                                    
                                    h = bottom - top
                                    w = right - left
                                    pad_h = int(h * 0.4)
                                    pad_w = int(w * 0.4)
                                    
                                    crop_top = max(0, top - pad_h)
                                    crop_bottom = min(height, bottom + pad_h)
                                    crop_left = max(0, left - pad_w)
                                    crop_right = min(width, right + pad_w)
                                    
                                    cropped = img.crop((crop_left, crop_top, crop_right, crop_bottom))
                                    cropped.thumbnail((200, 200))
                                    buffered = io.BytesIO()
                                    cropped.save(buffered, format="JPEG", quality=85)
                                    
                                    face.thumbnail = buffered.getvalue()
                                    session.add(face)
                                    success_count += 1
            except Exception as e:
                logger.error(f"Error backfilling image {image_id}: {e}")
                
        session.commit()
        logger.info(f"Backfill complete. Successfully generated {success_count} face thumbnails.")
