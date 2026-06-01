# PhotoHub V3 - Scaling, Optimization & Redesign Roadmap

This document outlines the architectural changes, database optimizations, and UI redesign plan scheduled for **PhotoHub V3**. These modifications target performance, scalability, space efficiency, and a smoother user experience matching Google Photos.

---

## 1. Architectural Changes (Separated CPU / GPU Workers)

To scale compute efficiency and prevent queue bottlenecks:
* **`default`/`cpu` Queue**: Handles lightweight I/O operations (metadata extraction, thumbnail generation, OCR text extraction, and location geocoding).
* **`gpu` Queue**: Dedicated exclusively to machine learning workloads (CLIP vector embedding generation, face detection, and embedding extraction using dlib).

### System Topology
```
                  ┌─────────────────────────┐
                  │ Client Browser / Mobile │
                  └────────────┬────────────┘
                               │ HTTP / HTTPS
                               ▼
                        ┌─────────────┐
                        │ Nginx Proxy │
                        └──────┬──────┘
                               │
                ┌──────────────┴──────────────┐
                ▼                             ▼
        ┌──────────────┐              ┌───────────────┐
        │ React Web UI │              │ FastAPI App   │
        └──────────────┘              └───────┬───────┘
                                              │ Reads/Writes
                                              ▼
                                      ┌───────────────┐
                                      │ Redis Broker  │
                                      └───────┬───────┘
                                              │
                      ┌───────────────────────┴───────────────────────┐
                      ▼                                               ▼
          ┌──────────────────────┐                        ┌──────────────────────┐
          │ Celery CPU Worker    │                        │ Celery GPU Worker    │
          │ (Queue: default,cpu) │                        │ (Queue: gpu)         │
          └──────────┬───────────┘                        └──────────┬───────────┘
                     │ Thumbnail/OCR/WebP                                │ Face/CLIP Embeddings
                     └───────────────────────┬───────────────────────────┘
                                             ▼
                                     ┌───────────────┐
                                     │ PostgreSQL    │
                                     │ (pgvector +   │
                                     │  HNSW Indexes)│
                                     └───────────────┘
```

---

## 2. Backend & Database Optimizations

### WebP Thumbnail & Crop Storage
* **Current State**: Image thumbnails and face crops are saved in the PostgreSQL database as raw JPEGs, consuming significant space and increasing payload sizes.
* **V3 Optimization**: Convert all database-stored binary images to WebP format (`65-75%` quality). This cuts database storage requirements by **30-40%** and speeds up payload delivery.

### Database Indexing & Query Speed
* **HNSW (Hierarchical Navigable Small World) Index**: Build an HNSW index on the `clip_embedding` pgvector column. This improves image vector search performance from linear scan $O(N)$ to logarithmic logarithmic search time $O(\log N)$ as the photo volume grows.
* **Composite Indexes**: Set up indexes on `(is_deleted, capture_date DESC, timestamp DESC)` to speed up sorted queries for the timeline page.

### Soft Delete & Trash System
* Introduce an `is_deleted` column to the `Image` table.
* **API Endpoints**:
  * `POST /api/images/{id}/delete` - Sets `is_deleted = True`.
  * `POST /api/images/{id}/restore` - Restores the image.
* **Automated Cleanup**: A Celery beat task runs nightly to hard-delete files and database records for items that have been in the trash for longer than 30 days.

---

## 3. Frontend & Google Photos UI Redesign

### Google Photos Visual Theme
* **Color Palette**: Clean, crisp light mode (pure white backgrounds, subtle gray borders, and Google Primary colors for focus elements) with a premium switchable Dark Mode.
* **Layout Navigation**:
  * **Desktop**: Left navigation rail (collapsible) with pill-shaped active buttons.
  * **Mobile**: Sticky Bottom Navigation Bar featuring quick tabs (Photos, Search, Sharing, Library).
  * **Top Bar**: Styled header with a rounded search input box and profile icon.

### Interface Smoothness & Responsiveness
* **Pinch-to-Zoom Grid**: Multi-column responsive layout allowing users to pinch (on mobile) or `Ctrl + Mousewheel` (on web) to scale active columns dynamically (from compact 6-column view to detailed 2-column view).
* **Progressive Loading**: Low-resolution placeholders (10px wide base64 strings) load initially, applying a smooth CSS blur-up transition as the WebP thumbnails are streamed.
* **Interactive Timeline Scrollbar**: A floating vertical scroll indicator on the right side of the viewport that previews dates when dragged, enabling rapid navigation.
