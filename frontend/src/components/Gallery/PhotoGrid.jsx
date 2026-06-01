import React, { useMemo, useState, useEffect, useRef } from 'react';
import { VariableSizeList as List } from 'react-window';
import { MapPin, Calendar, Maximize2, CheckCircle } from 'lucide-react';
import { API_BASE_URL } from '../../api';

const GridImage = ({ img, isSelected, isSelectMode, API_BASE_URL }) => {
    const [loaded, setLoaded] = useState(false);
    const [placeholderVisible, setPlaceholderVisible] = useState(true);

    useEffect(() => {
        if (loaded) {
            const timer = setTimeout(() => setPlaceholderVisible(false), 500);
            return () => clearTimeout(timer);
        }
    }, [loaded]);

    const thumbnailUrl = img.face_id 
        ? `${API_BASE_URL}/images/face/${img.face_id}`
        : `${API_BASE_URL}/images/thumbnail/${img.id}`;

    return (
        <div className="position-absolute top-0 start-0 w-100 h-100 overflow-hidden" style={{ pointerEvents: 'none' }}>
            {/* Tiny Blurred Placeholder */}
            {img.placeholder && placeholderVisible && (
                <img 
                    src={img.placeholder} 
                    alt="" 
                    className="w-100 h-100 object-fit-cover position-absolute top-0 start-0"
                    style={{
                        filter: 'blur(12px)',
                        transform: 'scale(1.1)',
                        opacity: loaded ? 0 : 1,
                        transition: 'opacity 0.4s ease-out',
                        zIndex: 2,
                    }}
                />
            )}
            
            {/* Full-Quality Cached Thumbnail */}
            <img 
                src={thumbnailUrl} 
                alt={img.filename}
                onLoad={() => setLoaded(true)}
                className={`w-100 h-100 object-fit-cover position-absolute top-0 start-0 transition-transform ${isSelected ? 'scale-90 opacity-75' : ''}`}
                style={{
                    opacity: loaded ? 1 : (img.placeholder ? 0 : 1),
                    transition: 'opacity 0.4s ease-in, transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1)',
                    zIndex: 1,
                }}
            />
        </div>
    );
};

const PhotoGrid = ({ images, sortOrder, onImageClick, isSelectMode, selectedIds, onToggleSelection }) => {
    
    // Responsive grid columns and layout measurement
    const [cols, setCols] = useState(5);
    const [windowWidth, setWindowWidth] = useState(window.innerWidth);
    const [listHeight, setListHeight] = useState(600);
    const listRef = useRef(null);

    // Local selection state for ultra-smooth rendering (commiting in batches on drag end)
    const [localSelectedIds, setLocalSelectedIds] = useState(new Set(selectedIds));
    const localSelectedIdsRef = useRef(localSelectedIds);
    const isMouseDownRef = useRef(false);
    const dragModeRef = useRef('select'); // 'select' or 'deselect'

    // Keep refs updated for event listener closures
    useEffect(() => {
        setLocalSelectedIds(new Set(selectedIds));
    }, [selectedIds]);

    useEffect(() => {
        localSelectedIdsRef.current = localSelectedIds;
    }, [localSelectedIds]);

    useEffect(() => {
        const handleResize = () => {
            const width = window.innerWidth;
            setWindowWidth(width);
            
            if (width < 576) setCols(2);
            else if (width < 768) setCols(3);
            else if (width < 992) setCols(4);
            else setCols(5);

            setListHeight(window.innerHeight - 200);
        };

        window.addEventListener('resize', handleResize);
        handleResize();

        return () => window.removeEventListener('resize', handleResize);
    }, []);

    // Global mouse-up handler to commit batch selections
    useEffect(() => {
        const handleMouseUpGlobal = () => {
            if (isMouseDownRef.current) {
                isMouseDownRef.current = false;
                onToggleSelection(new Set(localSelectedIdsRef.current));
            }
        };
        window.addEventListener('mouseup', handleMouseUpGlobal);
        return () => window.removeEventListener('mouseup', handleMouseUpGlobal);
    }, [onToggleSelection]);

    // Flatten images and headers for virtualization
    const gridItems = useMemo(() => {
        const sorted = [...images].sort((a, b) => {
            const dateA = new Date(a.capture_date || a.timestamp);
            const dateB = new Date(b.capture_date || b.timestamp);
            return sortOrder === 'desc' ? dateB - dateA : dateA - dateB;
        });

        const items = [];
        let currentGroup = null;
        let currentRow = [];

        sorted.forEach(img => {
            const date = new Date(img.capture_date || img.timestamp);
            const groupKey = date.toLocaleString('default', { month: 'long', year: 'numeric' });

            if (groupKey !== currentGroup) {
                if (currentRow.length > 0) {
                    items.push({ type: 'row', photos: currentRow });
                    currentRow = [];
                }
                items.push({ type: 'header', label: groupKey, photoCount: 0 });
                currentGroup = groupKey;
            }

            const header = items[items.length - 1 - currentRow.length / cols];
            if (header && header.type === 'header') {
                header.photoCount += 1;
            }

            currentRow.push(img);
            if (currentRow.length === cols) {
                items.push({ type: 'row', photos: currentRow });
                currentRow = [];
            }
        });

        if (currentRow.length > 0) {
            items.push({ type: 'row', photos: currentRow });
        }

        return items;
    }, [images, sortOrder, cols]);

    // Recalculate heights on data updates
    useEffect(() => {
        if (listRef.current) {
            listRef.current.resetAfterIndex(0);
        }
    }, [gridItems, cols]);

    if (gridItems.length === 0) return null;

    // Selection Gestures Logic
    const startDragSelection = (imgId, isSelected) => {
        isMouseDownRef.current = true;
        dragModeRef.current = isSelected ? 'deselect' : 'select';

        const nextSet = new Set(localSelectedIdsRef.current);
        if (dragModeRef.current === 'select') {
            nextSet.add(imgId);
        } else {
            nextSet.delete(imgId);
        }
        setLocalSelectedIds(nextSet);
    };

    const updateDragSelection = (imgId) => {
        if (!isMouseDownRef.current) return;
        const nextSet = new Set(localSelectedIdsRef.current);
        const isSelected = nextSet.has(imgId);

        if (dragModeRef.current === 'select' && !isSelected) {
            nextSet.add(imgId);
            setLocalSelectedIds(nextSet);
        } else if (dragModeRef.current === 'deselect' && isSelected) {
            nextSet.delete(imgId);
            setLocalSelectedIds(nextSet);
        }
    };

    const handlePhotoMouseDown = (img, e) => {
        if (!isSelectMode) return;
        e.preventDefault();
        const isSelected = localSelectedIds.has(img.id);
        startDragSelection(img.id, isSelected);
    };

    const handlePhotoMouseEnter = (img) => {
        if (!isSelectMode) return;
        updateDragSelection(img.id);
    };

    const handlePhotoClick = (img, e) => {
        if (isSelectMode) {
            e.preventDefault();
            e.stopPropagation();
            const isSelected = localSelectedIds.has(img.id);
            const nextSet = new Set(localSelectedIds);
            if (isSelected) nextSet.delete(img.id);
            else nextSet.add(img.id);
            
            setLocalSelectedIds(nextSet);
            onToggleSelection(nextSet); // Immediate commit on tap
        } else if (onImageClick) {
            onImageClick(img);
        }
    };

    // Mobile Swipe Selection handlers
    const handleTouchStart = (img, e) => {
        if (!isSelectMode) return;
        const isSelected = localSelectedIds.has(img.id);
        startDragSelection(img.id, isSelected);
    };

    const handleTouchMove = (e) => {
        if (!isSelectMode || !isMouseDownRef.current) return;
        const touch = e.touches[0];
        const element = document.elementFromPoint(touch.clientX, touch.clientY);
        if (element) {
            const container = element.closest('.photo-item-container');
            if (container) {
                const imgId = parseInt(container.getAttribute('data-id'), 10);
                if (imgId) {
                    updateDragSelection(imgId);
                }
            }
        }
    };

    const handleTouchEnd = () => {
        if (isMouseDownRef.current) {
            isMouseDownRef.current = false;
            onToggleSelection(new Set(localSelectedIdsRef.current));
        }
    };

    // Calculate row heights dynamically
    const getRowHeight = (index) => {
        const item = gridItems[index];
        if (!item) return 0;
        if (item.type === 'header') return 55;

        if (cols <= 2) return 130;
        if (cols === 3) return 180;
        if (cols === 4) return 240;
        return 255;
    };

    const Row = ({ index, style }) => {
        const item = gridItems[index];
        if (!item) return null;

        if (item.type === 'header') {
            return (
                <div style={style} className="px-2">
                    <div className="d-flex align-items-center mb-1 gap-3 glass-panel-subtle py-2 px-3 rounded-3">
                        <h4 className="m-0 fs-6 fw-bold text-white tracking-tight">
                            {item.label}
                        </h4>
                        <div className="flex-grow-1 bg-secondary opacity-25" style={{ height: '1px' }}></div>
                        <span className="badge bg-secondary bg-opacity-25 text-white-50 rounded-pill px-3 py-1" style={{ fontSize: '0.7rem' }}>
                            {item.photoCount} {item.photoCount === 1 ? 'photo' : 'photos'}
                        </span>
                    </div>
                </div>
            );
        }

        const rowHeight = cols <= 2 ? 120 : (cols === 3 ? 170 : (cols === 4 ? 230 : 240));

        return (
            <div 
                style={{ ...style, display: 'flex', gap: '8px', padding: '0 8px 10px 8px' }}
                onTouchMove={handleTouchMove}
                onTouchEnd={handleTouchEnd}
            >
                {item.photos.map((img) => {
                    const isSelected = localSelectedIds?.has(img.id);
                    return (
                        <div 
                            key={img.id}
                            data-id={img.id}
                            className={`photo-item-container flex-grow-1 position-relative overflow-hidden rounded-4 shadow-sm ${isSelected ? 'selected' : ''}`}
                            onMouseDown={(e) => handlePhotoMouseDown(img, e)}
                            onMouseEnter={() => handlePhotoMouseEnter(img)}
                            onTouchStart={(e) => handleTouchStart(img, e)}
                            onClick={(e) => handlePhotoClick(img, e)}
                            style={{ 
                                transition: 'all 0.3s cubic-bezier(0.17, 0.67, 0.83, 0.67)',
                                border: isSelected ? '3px solid var(--accent-primary)' : 'none',
                                cursor: isSelectMode ? 'pointer' : 'zoom-in',
                                height: `${rowHeight}px`,
                                flex: '1 0 100px',
                                maxWidth: `${windowWidth / cols - 16}px`,
                                userSelect: 'none',
                                WebkitUserSelect: 'none'
                            }}
                        >
                            <GridImage 
                                img={img} 
                                isSelected={isSelected} 
                                isSelectMode={isSelectMode} 
                                API_BASE_URL={API_BASE_URL} 
                            />
                            
                            {isSelectMode && (
                                <div className={`selection-pill position-absolute top-0 start-0 m-3 d-flex align-items-center justify-content-center rounded-circle border-2 ${isSelected ? 'bg-primary border-white' : 'bg-black bg-opacity-30 border-white border-opacity-50'}`} style={{ width: '28px', height: '28px', zIndex: 10 }}>
                                    {isSelected && <CheckCircle size={18} color="white" />}
                                </div>
                            )}

                            <div className="photo-overlay position-absolute bottom-0 start-0 end-0 p-3 text-white d-flex flex-column justify-content-end gap-1 opacity-0 transition-opacity" style={{ background: 'linear-gradient(transparent, rgba(0,0,0,0.8))', height: '100px', zIndex: 5 }}>
                                <div className="d-flex justify-content-between align-items-center">
                                   <div className="d-flex flex-column">
                                        <span className="fw-medium small d-flex align-items-center gap-1" style={{ fontSize: '0.75rem' }}>
                                            <Calendar size={12} />
                                            {new Date(img.capture_date || img.timestamp).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}
                                        </span>
                                        {img.location && (
                                            <span className="tiny-text opacity-75 d-flex align-items-center gap-1">
                                                <MapPin size={10} />
                                                {img.location.split(',')[0]}
                                            </span>
                                        )}
                                   </div>
                                   {!isSelectMode && <Maximize2 size={15} className="text-white-50" />}
                                </div>
                            </div>
                        </div>
                    );
                })}
                {item.photos.length < cols && (
                    <div style={{ flex: cols - item.photos.length, visibility: 'hidden' }}></div>
                )}
            </div>
        );
    };

    const itemKey = (index) => {
        const item = gridItems[index];
        return item.type === 'header' ? `header-${item.label}` : `row-${item.photos[0].id}`;
    };

    return (
        <div className="pe-lg-0 container-grid">
            <List
                ref={listRef}
                height={listHeight}
                itemCount={gridItems.length}
                itemSize={getRowHeight}
                itemKey={itemKey}
                width="100%"
                className="custom-scrollbar"
                style={{ overflowX: 'hidden' }}
            >
                {Row}
            </List>

            <style>{`
                .photo-item-container:hover .photo-overlay {
                    opacity: 1 !important;
                }
                .photo-item-container:hover img {
                    transform: scale(1.08);
                }
                .photo-item-container.selected img {
                    transform: scale(0.95);
                }
                .photo-item-container:active {
                    transform: scale(0.98);
                }
                .tiny-text {
                    font-size: 10px;
                }
                .glass-panel-subtle {
                    background: rgba(15, 23, 42, 0.45);
                    backdrop-filter: blur(12px);
                    -webkit-backdrop-filter: blur(12px);
                    z-index: 100;
                    border: 1px solid rgba(255, 255, 255, 0.05);
                }
                .transition-transform {
                    transition: transform 0.6s cubic-bezier(0.2, 0.8, 0.2, 1);
                }
                .transition-opacity {
                    transition: opacity 0.3s ease;
                }
                .scale-90 { transform: scale(0.95); }
                .custom-scrollbar::-webkit-scrollbar {
                    width: 6px;
                }
                .custom-scrollbar::-webkit-scrollbar-track {
                    background: transparent;
                }
                .custom-scrollbar::-webkit-scrollbar-thumb {
                    background: rgba(255, 255, 255, 0.15);
                    border-radius: 9px;
                }
                .custom-scrollbar::-webkit-scrollbar-thumb:hover {
                    background: rgba(255, 255, 255, 0.3);
                }
                
                @media (max-width: 768px) {
                    .photo-overlay {
                        display: none !important;
                    }
                    .pe-5, .container-grid {
                         padding-right: 0 !important;
                    }
                }
            `}</style>
        </div>
    );
};

export default PhotoGrid;
