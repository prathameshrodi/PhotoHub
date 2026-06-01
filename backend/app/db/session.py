from sqlmodel import create_engine, Session, SQLModel
from sqlalchemy import inspect, text
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv
import logging

load_dotenv()

# Database setup
postgres_user = os.getenv("POSTGRES_USER", "postgres")
postgres_password = os.getenv("POSTGRES_PASSWORD", "password")
postgres_server = os.getenv("POSTGRES_SERVER", "localhost")
postgres_port = os.getenv("POSTGRES_PORT", "5432")
postgres_db = os.getenv("POSTGRES_DB", "photoviewer")

# URL-encode the user and password
encoded_user = quote_plus(postgres_user)
encoded_password = quote_plus(postgres_password)

database_url = f"postgresql://{encoded_user}:{encoded_password}@{postgres_server}:{postgres_port}/{postgres_db}"

engine = create_engine(database_url)
logger = logging.getLogger("backend")


import time
from sqlalchemy.exc import OperationalError

def init_db():
    # Import models to ensure they are registered with SQLModel
    import app.models

    # Wait/retry loop for Postgres to be ready
    max_retries = 15
    retry_interval = 2
    for attempt in range(1, max_retries + 1):
        try:
            # Check connection
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            break
        except (OperationalError, Exception) as e:
            if attempt == max_retries:
                logger.error(f"Database connection failed after {max_retries} attempts: {e}")
                raise e
            logger.warning(f"Database connection attempt {attempt}/{max_retries} failed. Retrying in {retry_interval}s...")
            time.sleep(retry_interval)

    try:
        # Enable vector extension
        with engine.connect() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
            conn.commit()

        inspector = inspect(engine)
        existing_tables = inspector.get_table_names()

        # Simple migration check for new columns (if not wiping)
        if "image" in existing_tables:
            columns = [col["name"] for col in inspector.get_columns("image")]
            if "capture_date" not in columns:
                logger.info("Adding new metadata columns to Image table")
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE image ADD COLUMN capture_date TIMESTAMP"))
                    conn.execute(text("ALTER TABLE image ADD COLUMN location TEXT"))
                    conn.execute(text("ALTER TABLE image ADD COLUMN latitude FLOAT"))
                    conn.execute(text("ALTER TABLE image ADD COLUMN longitude FLOAT"))
                    conn.execute(text("ALTER TABLE image ADD COLUMN format TEXT"))
                    conn.commit()

            if "placeholder" not in columns:
                logger.info("Adding placeholder column to Image table")
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE image ADD COLUMN placeholder TEXT"))
                    conn.commit()

            # Migration for thumbnail to binary
            columns = {col["name"]: col["type"] for col in inspector.get_columns("image")}
            column_type = str(columns.get("thumbnail", "")).upper()
            if "BYTEA" not in column_type and "BINARY" not in column_type:
                logger.info("Converting thumbnail column from TEXT to BYTEA")
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE image ALTER COLUMN thumbnail TYPE BYTEA USING NULL"))
                    conn.commit()

        # Create all tables (e.g. image_ai_feature and face_cluster)
        SQLModel.metadata.create_all(engine)

        # Migrate face table to add new columns referencing face_cluster
        if "face" in existing_tables:
            columns = [col["name"] for col in inspector.get_columns("face")]
            if "cluster_id" not in columns or "face_embedding" not in columns or "thumbnail" not in columns:
                logger.info("Migrating Face table for AI clustering features")
                with engine.connect() as conn:
                    if "cluster_id" not in columns:
                        conn.execute(text("ALTER TABLE face ADD COLUMN cluster_id INT REFERENCES face_cluster(id) ON DELETE SET NULL"))
                    if "face_embedding" not in columns:
                        conn.execute(text("ALTER TABLE face ADD COLUMN face_embedding vector(128)"))
                    if "thumbnail" not in columns:
                        conn.execute(text("ALTER TABLE face ADD COLUMN thumbnail BYTEA"))
                    conn.commit()

        logger.info("Database initialized successfully.")
    except Exception as e:
        logger.error(f"Database initialization failed: {e}")
        raise e


def get_session():
    with Session(engine) as session:
        yield session
