from sqlmodel import Session, select
from app.db.session import engine
from app.models import Image, Person, Face, Album, AlbumImageLink, ImageAIFeature, FaceCluster
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("cleanup")

def cleanup():
    logger.info("Starting cleanup of scan, face, cluster, and OCR data...")
    with Session(engine) as session:
        # Delete link table records first due to foreign keys
        logger.info("Clearing Album-Image links...")
        session.execute(AlbumImageLink.__table__.delete())
        
        logger.info("Clearing Face records...")
        session.execute(Face.__table__.delete())
        
        logger.info("Clearing FaceCluster records...")
        session.execute(FaceCluster.__table__.delete())
        
        logger.info("Clearing Person records...")
        session.execute(Person.__table__.delete())
        
        logger.info("Clearing ImageAIFeature records...")
        session.execute(ImageAIFeature.__table__.delete())
        
        logger.info("Clearing Album records...")
        session.execute(Album.__table__.delete())
        
        logger.info("Clearing Image records...")
        session.execute(Image.__table__.delete())
        
        session.commit()
    logger.info("Database cleanup completed successfully!")

if __name__ == "__main__":
    cleanup()
