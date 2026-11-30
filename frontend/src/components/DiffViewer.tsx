import { useState, useCallback, useEffect, useRef, type MouseEventHandler, type ReactNode } from 'react';
import { Maximize2, Minimize2, Download, ChevronLeft, ChevronRight, Loader2, ClipboardCopy, FileJson, X, ExternalLink, Eye, AlertTriangle, Grid, Pencil, Save } from 'lucide-react';
import { motion } from 'framer-motion';
import { Document, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';
import {
    fetchJobAudit,
    fetchJobReview,
    getPageImageUrl,
    submitPageEdit,
    type JobReviewResponse,
    type PageAuditEntry,
} from '../lib/api';
import { PassageReviewPanel } from './PassageReviewPanel';

// --- Worker Configuration for Vite ---
// Standard way to load worker in Vite without extra plugins
pdfjs.GlobalWorkerOptions.workerSrc = `//unpkg.com/pdfjs-dist@${pdfjs.version}/build/pdf.worker.min.mjs`;

interface SimpleButtonProps {
    children: ReactNode;
    onClick?: MouseEventHandler<HTMLButtonElement>;
    className?: string;
    disabled?: boolean;
}

const SimpleButton = ({ children, onClick, className = '', disabled }: SimpleButtonProps) => (
    <button
        onClick={onClick}
        disabled={disabled}
        className={`px-3 py-2 bg-primary text-primary-foreground rounded-md text-sm font-medium hover:bg-primary/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2 ${className}`}
    >
        {children}
    </button>
);

interface DiffViewerProps {
    job_id?: string;
    markdown?: string;
    file_size?: number;
    processing_time?: number;
    complexity?: number;
    onClose: () => void;
}

// Basic parser to split markdown by page metadata
// Looks for "## METADATA ... **Page:** <Num>"
// Robust parser: Splits by the separator "----------" (10 dashes)
const parseMarkdownByPage = (md: string): Record<number, string> => {
    const pages: Record<number, string> = {};

    // Split by the separator used in stitch_to_markdown.py
    // We use a regex to handle potential whitespace around the dashes
    // We match a line that has at least 10 dashes
    const chunks = md.split(/\n-{10,}\s*\n/);

    let currentPage = 1;

    chunks.forEach(chunk => {
        // Line format: **Volume:** 1 | **Issue:** 1 | **Page:** 1
        // We look for "**Page:** <digits>" or "Page: <digits>"
        const pageMatch = chunk.match(/\*\*Page:\*\*\s*(\d+)/) || chunk.match(/Page:\s*(\d+)/);

        if (pageMatch) {
            currentPage = parseInt(pageMatch[1]);
            // Re-add the separator for visual consistency if desired, 
            // or just ensure the metadata block is clean.
            // We append the chunk to that page.
            pages[currentPage] = (pages[currentPage] || "") + "\n----------\n" + chunk;
        } else {
            // No page header found? It belongs to the PREVIOUS page (or Page 1 if at start)
            pages[currentPage] = (pages[currentPage] || "") + chunk;
        }
    });

    return pages;
};

export function DiffViewer({ job_id, markdown, file_size, processing_time, complexity, onClose }: DiffViewerProps) {
    const [isFullscreen, setIsFullscreen] = useState(false);
    const [numPages, setNumPages] = useState<number>(0);
    const [pageNumber, setPageNumber] = useState<number>(1);
    const [scale, setScale] = useState(1.0);

    // Feature: Page Sync & Audit / Passage Review
    const [rightTab, setRightTab] = useState<'sync' | 'full' | 'audit'>('sync');
    const [scanMode, setScanMode] = useState<'pdf' | 'native'>('pdf');
    const [showSlices, setShowSlices] = useState(false);
    const [showStrategyDetails, setShowStrategyDetails] = useState(false);
    const [isEditingPage, setIsEditingPage] = useState(false);
    const [draftPageText, setDraftPageText] = useState('');
    const [savingEdit, setSavingEdit] = useState(false);
    const [editFeedback, setEditFeedback] = useState<string | null>(null);
    const [naturalSize, setNaturalSize] = useState<{ width: number; height: number } | null>(null);
    const [isDragging, setIsDragging] = useState(false);
    const viewerRef = useRef<HTMLDivElement | null>(null);
    const dragOriginRef = useRef<{ x: number; y: number; scrollLeft: number; scrollTop: number } | null>(null);
    const [pageMap, setPageMap] = useState<Record<number, string>>({});
    const [auditPages, setAuditPages] = useState<Record<number, PageAuditEntry>>({});
    const [reviewData, setReviewData] = useState<JobReviewResponse | null>(null);
    const [reviewError, setReviewError] = useState<string | null>(null);
    const reviewLoading = Boolean(job_id) && reviewData === null && reviewError === null;

    // Parse markdown when it loads
    useState(() => {
        if (markdown) {
            setPageMap(parseMarkdownByPage(markdown));
        }
    });

    useEffect(() => {
        if (!job_id) return;
        let cancelled = false;
        fetchJobAudit(job_id)
            .then((res) => {
                if (cancelled) return;
                const byPage: Record<number, PageAuditEntry> = {};
                for (const p of res.pages) byPage[p.page] = p;
                setAuditPages(byPage);
            })
            .catch(() => {
                // Non-blocking: older jobs may not have audit metadata.
            });

        fetchJobReview(job_id)
            .then((res) => {
                if (cancelled) return;
                setReviewData(res);
                setReviewError(null);
            })
            .catch((err) => {
                if (cancelled) return;
                setReviewError(err instanceof Error ? err.message : 'Failed to load passage review.');
            });

        return () => {
            cancelled = true;
        };
    }, [job_id]);

    const currentAudit = auditPages[pageNumber];
    const nativeImageUrl = job_id ? getPageImageUrl(job_id, pageNumber) : null;
    const reviewCount = reviewData?.proposals.length ?? 0;

    const zoomTo = useCallback((nextRaw: number) => {
        const nextScale = Math.min(4.0, Math.max(0.1, Number(nextRaw.toFixed(3))));
        const container = viewerRef.current;
        if (!container) {
            setScale(nextScale);
            return;
        }
        const ratio = nextScale / scale;
        const centerX = container.scrollLeft + container.clientWidth / 2;
        const centerY = container.scrollTop + container.clientHeight / 2;
        setScale(nextScale);
        requestAnimationFrame(() => {
            container.scrollLeft = Math.max(0, centerX * ratio - container.clientWidth / 2);
            container.scrollTop = Math.max(0, centerY * ratio - container.clientHeight / 2);
        });
    }, [scale]);

    const fitToViewer = useCallback(() => {
        const container = viewerRef.current;
        if (!container) {
            setScale(1.0);
            return;
        }
        if (scanMode === 'native' && naturalSize) {
            const fit = Math.min(
                (container.clientWidth - 24) / naturalSize.width,
                (container.clientHeight - 24) / naturalSize.height,
            );
            setScale(Math.min(4.0, Math.max(0.1, Number(fit.toFixed(3)))));
        } else {
            const baseW = isFullscreen ? 1200 : 900;
            const fit = (container.clientWidth - 24) / baseW;
            setScale(Math.min(4.0, Math.max(0.1, Number(fit.toFixed(3)))));
        }
        requestAnimationFrame(() => {
            if (viewerRef.current) {
                viewerRef.current.scrollLeft = 0;
                viewerRef.current.scrollTop = 0;
            }
        });
    }, [scanMode, naturalSize, isFullscreen]);

    const handlePanStart: MouseEventHandler<HTMLDivElement> = (e) => {
        if (e.button !== 0 || !viewerRef.current) return;
        setIsDragging(true);
        dragOriginRef.current = {
            x: e.clientX,
            y: e.clientY,
            scrollLeft: viewerRef.current.scrollLeft,
            scrollTop: viewerRef.current.scrollTop,
        };
    };

    const handlePanMove: MouseEventHandler<HTMLDivElement> = (e) => {
        if (!isDragging || !dragOriginRef.current || !viewerRef.current) return;
        const dx = e.clientX - dragOriginRef.current.x;
        const dy = e.clientY - dragOriginRef.current.y;
        viewerRef.current.scrollLeft = dragOriginRef.current.scrollLeft - dx;
        viewerRef.current.scrollTop = dragOriginRef.current.scrollTop - dy;
    };

    const handlePanEnd = () => {
        setIsDragging(false);
        dragOriginRef.current = null;
    };

    const onDocumentLoadSuccess = useCallback(({ numPages }: { numPages: number }) => {
        setNumPages(numPages);
    }, []);

    // Construct PDF URL
    // Nginx/Vite Proxy will route /uploads -> Backend
    const pdfUrl = job_id ? `/uploads/${job_id}.pdf` : null;

    return (
        <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            className={`fixed z-50 flex flex-col bg-background/95 backdrop-blur-md border rounded-xl shadow-2xl overflow-hidden ${isFullscreen ? 'inset-0' : 'inset-2 sm:inset-4'}`}
        >
            {/* Header */}
            <div className="flex flex-wrap items-center justify-between p-3 sm:p-4 gap-2 border-b bg-card/60">
                <div className="flex flex-wrap items-center gap-2 sm:gap-4">
                    <h2 className="text-lg sm:text-xl font-bold font-mono text-primary">Result Viewer</h2>
                    <span className="text-xs sm:text-sm text-muted-foreground font-mono">
                        {job_id ? `ID: ${job_id.substring(0, 8)}...` : 'Preview'}
                    </span>

                    <div className="hidden lg:flex items-center gap-2 ml-2">
                        {file_size && (
                            <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-secondary text-secondary-foreground border">
                                {(file_size / (1024 * 1024)).toFixed(1)} MB
                            </span>
                        )}
                        {processing_time && (
                            <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-secondary text-secondary-foreground border">
                                {processing_time > 60 ? `${Math.floor(processing_time / 60)}m ${Math.floor(processing_time % 60)}s` : `${Math.floor(processing_time)}s`}
                            </span>
                        )}
                        {complexity && (
                            <span className={`px-2 py-0.5 rounded-full text-xs font-medium border ${complexity < 4 ? "bg-green-500/10 text-green-600 border-green-500/20" : complexity < 7 ? "bg-yellow-500/10 text-yellow-600 border-yellow-500/20" : "bg-red-500/10 text-red-600 border-red-500/20"}`}>
                                Complexity: {complexity.toFixed(1)}
                            </span>
                        )}
                    </div>

                    {/* Mode Tabs */}
                    <div className="flex items-center gap-1 bg-muted/50 p-1 rounded-lg border">
                        <button
                            onClick={() => setRightTab('sync')}
                            className={`px-2.5 py-1 rounded-md text-xs font-medium transition-all ${rightTab === 'sync' ? 'bg-primary text-primary-foreground shadow-sm' : 'hover:bg-muted text-muted-foreground'}`}
                        >
                            Sync Page
                        </button>
                        <button
                            onClick={() => setRightTab('full')}
                            className={`px-2.5 py-1 rounded-md text-xs font-medium transition-all ${rightTab === 'full' ? 'bg-primary text-primary-foreground shadow-sm' : 'hover:bg-muted text-muted-foreground'}`}
                        >
                            Full Text
                        </button>
                        <button
                            onClick={() => setRightTab('audit')}
                            className={`px-2.5 py-1 rounded-md text-xs font-medium transition-all flex items-center gap-1.5 ${rightTab === 'audit' ? 'bg-primary text-primary-foreground shadow-sm' : 'hover:bg-muted text-muted-foreground'}`}
                        >
                            Passage Audit
                            {reviewCount > 0 && (
                                <span className="px-1.5 py-0.2 rounded-full text-[10px] bg-amber-500/20 text-amber-600 dark:text-amber-300 font-mono">
                                    {reviewCount}
                                </span>
                            )}
                        </button>
                    </div>

                    {currentAudit && (
                        <div className="relative">
                            <button
                                type="button"
                                onClick={() => setShowStrategyDetails((v) => !v)}
                                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-mono bg-secondary text-secondary-foreground border hover:bg-muted transition-colors"
                                title="Click to inspect how this page was transcribed"
                            >
                                <span>
                                    {currentAudit.strategy === 'native_column_crops'
                                        ? `NC·${currentAudit.column_count}c·${currentAudit.crop_count}s`
                                        : `WP·${currentAudit.column_count}c`}
                                </span>
                                {currentAudit.truncation_fallback && <span className="text-amber-600">·FB</span>}
                                {currentAudit.scan_quality && currentAudit.scan_quality.status !== 'good' && (
                                    <AlertTriangle className="w-3 h-3 text-amber-500" />
                                )}
                            </button>
                            {showStrategyDetails && (
                                <div className="absolute left-0 top-full mt-1.5 z-30 w-72 rounded-lg border bg-popover p-3 shadow-xl text-xs space-y-1.5">
                                    <div className="font-semibold text-foreground">Transcription Provenance (Page {pageNumber})</div>
                                    <div className="text-muted-foreground font-mono">
                                        Strategy: {currentAudit.strategy === 'native_column_crops' ? 'Native Column Crops' : 'Whole Page'}
                                    </div>
                                    <div className="text-muted-foreground font-mono">
                                        Layout: {currentAudit.layout_type} · {currentAudit.column_count} col(s) · {currentAudit.crop_count} slice(s)
                                    </div>
                                    {currentAudit.scan_quality && (
                                        <div className="text-muted-foreground font-mono">
                                            Quality: {currentAudit.scan_quality.status} ({currentAudit.scan_quality.px_per_column} px/col, sharpness {currentAudit.scan_quality.sharpness_score})
                                        </div>
                                    )}
                                    {currentAudit.truncation_fallback && (
                                        <div className="text-amber-600 font-medium">3-col truncation fallback triggered</div>
                                    )}
                                </div>
                            )}
                        </div>
                    )}
                </div>

                <div className="flex items-center gap-1.5 sm:gap-2">
                    <SimpleButton onClick={() => {
                        navigator.clipboard.writeText(markdown || "");
                    }} className="text-xs px-2.5 py-1.5">
                        <ClipboardCopy className="w-3.5 h-3.5" /> <span className="hidden sm:inline">Copy</span>
                    </SimpleButton>

                    <SimpleButton onClick={() => {
                        const blob = new Blob([markdown || ""], { type: "text/markdown" });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = `${job_id || "result"}.md`;
                        a.click();
                    }} className="text-xs px-2.5 py-1.5">
                        <Download className="w-3.5 h-3.5" /> MD
                    </SimpleButton>

                    {/* JSON Download */}
                    <button
                        onClick={() => {
                            const data = { job_id, markdown, source: "CleanOCR Export" };
                            const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement("a");
                            a.href = url;
                            a.download = `${job_id || "result"}.json`;
                            a.click();
                        }}
                        className="p-1.5 hover:bg-muted rounded-md text-muted-foreground hover:text-foreground transition-colors"
                        title="Download Raw JSON"
                    >
                        <FileJson className="w-4 h-4" />
                    </button>

                    <div className="w-px h-5 bg-border mx-1 self-center" />

                    <button onClick={() => setIsFullscreen(!isFullscreen)} className="p-1.5 hover:bg-muted rounded-md transition-colors" title="Toggle Fullscreen">
                        {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
                    </button>
                    <button onClick={onClose} className="p-1.5 hover:bg-muted rounded-md text-muted-foreground hover:text-foreground transition-colors" aria-label="Close">
                        <X className="w-4 h-4" />
                    </button>
                </div>
            </div>

            {currentAudit?.scan_quality && currentAudit.scan_quality.status !== 'good' && (
                <div className="mx-3 sm:mx-4 mt-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200 flex items-center gap-2">
                    <AlertTriangle className="w-4 h-4 shrink-0 text-amber-500" />
                    <span>
                        <strong>Scan Quality Warning (Page {pageNumber}):</strong>{' '}
                        {currentAudit.scan_quality.warning || 'Low scan resolution or sharpness may cause OCR hallucinations.'}
                    </span>
                </div>
            )}

            {/* Split View */}
            <div className="flex-1 flex flex-col md:flex-row gap-3 sm:gap-4 p-3 sm:p-4 min-h-0 overflow-y-auto md:overflow-hidden">

                {/* Left: PDF / Native Scan Viewer */}
                <div className="flex-1 min-h-[300px] md:min-h-0 rounded-lg border bg-muted/20 flex flex-col overflow-hidden relative group">
                    {/* Top-right Scan Resolution Controls */}
                    {nativeImageUrl && (
                        <div className="absolute top-3 right-3 z-10 flex items-center gap-1.5 bg-background/90 backdrop-blur rounded-lg p-1 shadow border text-xs">
                            <button
                                onClick={() => setScanMode('pdf')}
                                className={`px-2 py-1 rounded font-medium ${scanMode === 'pdf' ? 'bg-primary text-primary-foreground' : 'hover:bg-muted text-muted-foreground'}`}
                            >
                                PDF
                            </button>
                            <button
                                onClick={() => setScanMode('native')}
                                className={`px-2 py-1 rounded font-medium flex items-center gap-1 ${scanMode === 'native' ? 'bg-primary text-primary-foreground' : 'hover:bg-muted text-muted-foreground'}`}
                                title="View unretouched native-resolution PNG"
                            >
                                <Eye className="w-3 h-3" /> Native 1:1
                            </button>
                            {scanMode === 'native' && (currentAudit?.crop_boxes?.length ?? 0) > 0 && (
                                <button
                                    onClick={() => setShowSlices((s) => !s)}
                                    className={`px-2 py-1 rounded font-medium flex items-center gap-1 ${showSlices ? 'bg-amber-600 text-white' : 'hover:bg-muted text-muted-foreground'}`}
                                    title="Toggle native column/tile slice overlay"
                                >
                                    <Grid className="w-3 h-3" /> Slices
                                </button>
                            )}
                            <a
                                href={nativeImageUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="px-2 py-1 rounded font-medium hover:bg-muted text-primary flex items-center gap-1"
                                title="Open full-resolution scan in a new tab"
                            >
                                Full-Res <ExternalLink className="w-3 h-3" />
                            </a>
                        </div>
                    )}

                    {/* Controls */}
                    <div className="absolute bottom-4 left-1/2 -translate-x-1/2 z-10 flex items-center gap-2 bg-background/80 backdrop-blur rounded-full px-4 py-2 shadow-lg border">
                        <button
                            onClick={() => setPageNumber(p => Math.max(1, p - 1))}
                            disabled={pageNumber <= 1}
                            className="p-1 hover:bg-primary/20 rounded disabled:opacity-30"
                            title="Previous Page"
                        >
                            <ChevronLeft className="w-4 h-4" />
                        </button>
                        <span className="text-xs font-mono w-16 text-center">{pageNumber} / {numPages || '-'}</span>
                        <button
                            onClick={() => setPageNumber(p => Math.min(numPages, p + 1))}
                            disabled={pageNumber >= numPages}
                            className="p-1 hover:bg-primary/20 rounded disabled:opacity-30"
                            title="Next Page"
                        >
                            <ChevronRight className="w-4 h-4" />
                        </button>

                        <div className="w-px h-4 bg-border/50 mx-2" />

                        <button
                            onClick={() => zoomTo(scale / 1.25)}
                            className="text-xs font-mono hover:text-primary px-1.5"
                            title="Zoom Out (down to 10%)"
                        >
                            -
                        </button>
                        <span className="text-xs font-mono w-12 text-center">{Math.round(scale * 100)}%</span>
                        <button
                            onClick={() => zoomTo(scale * 1.25)}
                            className="text-xs font-mono hover:text-primary px-1.5"
                            title="Zoom In (up to 400%)"
                        >
                            +
                        </button>
                        <button
                            onClick={fitToViewer}
                            className="text-[11px] font-medium hover:text-primary px-1.5 border-l border-border/50 ml-1"
                            title="Fit full page in view"
                        >
                            Fit
                        </button>
                        <button
                            onClick={() => zoomTo(1.0)}
                            className="text-[11px] font-medium hover:text-primary px-1"
                            title="Reset to 100% native scale"
                        >
                            1:1
                        </button>
                    </div>

                    <div
                        ref={viewerRef}
                        onMouseDown={handlePanStart}
                        onMouseMove={handlePanMove}
                        onMouseUp={handlePanEnd}
                        onMouseLeave={handlePanEnd}
                        className={`flex-1 overflow-auto flex items-start justify-start bg-zinc-900/5 p-3 select-none ${isDragging ? 'cursor-grabbing' : 'cursor-grab'}`}
                    >
                        {scanMode === 'native' && nativeImageUrl ? (
                            <div
                                className="relative mx-auto"
                                style={
                                    naturalSize
                                        ? { width: `${Math.round(naturalSize.width * scale)}px`, height: `${Math.round(naturalSize.height * scale)}px` }
                                        : undefined
                                }
                            >
                                <img
                                    src={nativeImageUrl}
                                    alt={`Native scan page ${pageNumber}`}
                                    draggable={false}
                                    onLoad={(e) => {
                                        const img = e.currentTarget;
                                        setNaturalSize({ width: img.naturalWidth, height: img.naturalHeight });
                                    }}
                                    style={
                                        naturalSize
                                            ? { width: `${Math.round(naturalSize.width * scale)}px`, height: `${Math.round(naturalSize.height * scale)}px` }
                                            : undefined
                                    }
                                    className="max-w-none shadow-xl block"
                                />
                                {showSlices && naturalSize && (currentAudit?.crop_boxes?.length ?? 0) > 0 && (
                                    <svg
                                        viewBox={`0 0 ${naturalSize.width} ${naturalSize.height}`}
                                        className="absolute inset-0 w-full h-full pointer-events-none"
                                    >
                                        {currentAudit!.crop_boxes!.map((box, idx) => {
                                            const [x0, y0, x1, y1] = box;
                                            return (
                                                <g key={idx}>
                                                    <rect
                                                        x={x0}
                                                        y={y0}
                                                        width={Math.max(1, x1 - x0)}
                                                        height={Math.max(1, y1 - y0)}
                                                        fill="rgba(217, 119, 6, 0.08)"
                                                        stroke="#d97706"
                                                        strokeWidth={Math.max(4, Math.round(naturalSize.width / 400))}
                                                    />
                                                    <text
                                                        x={x0 + 18}
                                                        y={y0 + 48}
                                                        fill="#d97706"
                                                        fontSize={Math.max(24, Math.round(naturalSize.width / 80))}
                                                        fontWeight="bold"
                                                    >
                                                        S{idx + 1}
                                                    </text>
                                                </g>
                                            );
                                        })}
                                    </svg>
                                )}
                            </div>
                        ) : pdfUrl ? (
                            <Document
                                file={pdfUrl}
                                onLoadSuccess={onDocumentLoadSuccess}
                                loading={
                                    <div className="flex flex-col items-center gap-2 text-muted-foreground m-auto">
                                        <Loader2 className="w-8 h-8 animate-spin text-primary" />
                                        <span>Loading PDF...</span>
                                    </div>
                                }
                                error={
                                    <div className="text-destructive text-sm text-center p-4 m-auto">
                                        Failed to load PDF.<br />
                                        Is the Backend running?
                                    </div>
                                }
                                className="shadow-lg mx-auto"
                            >
                                <Page
                                    pageNumber={pageNumber}
                                    scale={scale}
                                    width={isFullscreen ? 1200 : 900}
                                    className="shadow-xl"
                                    renderTextLayer={false}
                                    renderAnnotationLayer={false}
                                />
                            </Document>
                        ) : (
                            <p className="text-muted-foreground m-auto">No PDF Loaded</p>
                        )}
                    </div>
                </div>

                {/* Right: Markdown or HITL Passage Audit */}
                <div className="flex-1 rounded-lg border bg-card overflow-auto relative">
                    {rightTab === 'audit' && job_id ? (
                        <PassageReviewPanel
                            jobId={job_id}
                            review={reviewData}
                            loading={reviewLoading}
                            error={reviewError}
                            onSelectPage={(p) => {
                                setPageNumber(p);
                                setScanMode('native');
                            }}
                        />
                    ) : rightTab === 'sync' ? (
                        <div className="flex flex-col h-full">
                            {job_id && (
                                <div className="flex items-center justify-between gap-2 px-4 py-2 border-b bg-muted/20 text-xs">
                                    <span className="text-muted-foreground font-mono">Page {pageNumber} Transcript</span>
                                    <div className="flex items-center gap-2">
                                        {editFeedback && (
                                            <span className="text-emerald-600 dark:text-emerald-400">{editFeedback}</span>
                                        )}
                                        {isEditingPage ? (
                                            <>
                                                <button
                                                    type="button"
                                                    onClick={() => setIsEditingPage(false)}
                                                    className="px-2.5 py-1 rounded border hover:bg-muted"
                                                >
                                                    Cancel
                                                </button>
                                                <button
                                                    type="button"
                                                    disabled={savingEdit}
                                                    onClick={async () => {
                                                        setSavingEdit(true);
                                                        setEditFeedback(null);
                                                        try {
                                                            await submitPageEdit(job_id, {
                                                                page: pageNumber,
                                                                markdown: draftPageText,
                                                            });
                                                            setPageMap((prev) => ({ ...prev, [pageNumber]: draftPageText }));
                                                            setIsEditingPage(false);
                                                            setEditFeedback('Saved to reviewed transcript');
                                                        } catch (err) {
                                                            setEditFeedback(err instanceof Error ? err.message : 'Save failed');
                                                        } finally {
                                                            setSavingEdit(false);
                                                        }
                                                    }}
                                                    className="px-2.5 py-1 rounded bg-primary text-primary-foreground font-medium inline-flex items-center gap-1 disabled:opacity-50"
                                                >
                                                    <Save className="w-3 h-3" /> Save Edit
                                                </button>
                                            </>
                                        ) : (
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    setDraftPageText(pageMap[pageNumber] || '');
                                                    setEditFeedback(null);
                                                    setIsEditingPage(true);
                                                }}
                                                className="px-2.5 py-1 rounded border hover:bg-muted inline-flex items-center gap-1"
                                            >
                                                <Pencil className="w-3 h-3" /> Edit Page
                                            </button>
                                        )}
                                    </div>
                                </div>
                            )}
                            {isEditingPage ? (
                                <textarea
                                    value={draftPageText}
                                    onChange={(e) => setDraftPageText(e.target.value)}
                                    className="flex-1 w-full p-6 text-sm font-mono bg-background text-foreground leading-relaxed resize-none focus:outline-none"
                                />
                            ) : (
                                <pre className="p-6 text-sm font-mono whitespace-pre-wrap text-foreground leading-relaxed flex-1 overflow-auto">
                                    {pageMap[pageNumber] || `[No parsed content found for Page ${pageNumber}]`}
                                </pre>
                            )}
                        </div>
                    ) : (
                        <pre className="p-6 text-sm font-mono whitespace-pre-wrap text-foreground leading-relaxed">
                            {markdown || "No content extracted."}
                        </pre>
                    )}
                </div>
            </div>
        </motion.div>
    );
}
