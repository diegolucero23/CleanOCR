import { useEffect, useState } from 'react';
import { CheckCircle2, AlertTriangle, ExternalLink, Download, Loader2 } from 'lucide-react';
import {
    getPageImageUrl,
    submitReviewDecisions,
    type JobReviewResponse,
    type ReviewProposal,
} from '../lib/api';

type DecisionChoice = 'accept' | 'reject' | 'defer' | 'mark_ambiguous' | 'replace_selection';

interface PassageReviewPanelProps {
    jobId: string;
    review: JobReviewResponse | null;
    loading: boolean;
    error: string | null;
    onSelectPage: (page: number) => void;
    onSaved?: (reviewedMarkdown: string) => void;
}

export function PassageReviewPanel({
    jobId,
    review,
    loading,
    error,
    onSelectPage,
    onSaved,
}: PassageReviewPanelProps) {
    const [decisions, setDecisions] = useState<Record<string, DecisionChoice>>({});
    const [alternativesText, setAlternativesText] = useState<Record<string, string>>({});
    const [annotations, setAnnotations] = useState<
        Record<string, { preferred?: string; reasoning?: string; evidence?: string }>
    >({});
    const [selections, setSelections] = useState<
        Record<string, { original: string; replacement: string }>
    >({});
    const [saving, setSaving] = useState(false);
    const [saveError, setSaveError] = useState<string | null>(null);
    const [savedMarkdown, setSavedMarkdown] = useState<string | null>(null);

    useEffect(() => {
        const prev = review?.saved_decisions;
        if (prev?.decisions) {
            setDecisions(prev.decisions as Record<string, DecisionChoice>);
        }
        if (prev?.alternatives) {
            const mapped: Record<string, string> = {};
            for (const [k, list] of Object.entries(prev.alternatives)) {
                mapped[k] = list.join('\n');
            }
            setAlternativesText(mapped);
        }
        if (prev?.annotations) {
            setAnnotations(prev.annotations);
        }
        if (prev?.selections) {
            setSelections(prev.selections);
        }
    }, [review]);

    if (loading) {
        return (
            <div className="flex items-center justify-center p-8 text-muted-foreground gap-2">
                <Loader2 className="w-5 h-5 animate-spin text-primary" />
                <span>Scanning passages for uncertainty &amp; conflicts...</span>
            </div>
        );
    }

    if (error) {
        return (
            <div className="p-6">
                <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                    <span>{error}</span>
                </div>
            </div>
        );
    }

    const proposals: ReviewProposal[] = review?.proposals ?? [];

    if (proposals.length === 0) {
        return (
            <div className="p-6 text-sm text-muted-foreground space-y-2">
                <div className="flex items-center gap-2 text-foreground font-medium">
                    <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                    <span>No uncertain markers or conflicting passages flagged.</span>
                </div>
                <p>
                    Passages marked with <code className="px-1 py-0.5 bg-muted rounded">[?]</code>,{' '}
                    <code className="px-1 py-0.5 bg-muted rounded">[illegible]</code>,{' '}
                    <code className="px-1 py-0.5 bg-muted rounded">[unclear]</code>, or quality divergence
                    warnings appear here for scholarly review.
                </p>
            </div>
        );
    }

    const readyCount = proposals.filter((p) => Boolean(decisions[p.id])).length;

    const handleSave = async () => {
        if (!review) return;
        setSaving(true);
        setSaveError(null);
        try {
            const altsPayload: Record<string, string[]> = {};
            for (const [id, text] of Object.entries(alternativesText)) {
                const lines = text
                    .split(/\r?\n/)
                    .map((s) => s.trim())
                    .filter(Boolean);
                if (lines.length > 0) altsPayload[id] = lines;
            }
            const res = await submitReviewDecisions(jobId, {
                review_sha256: review.review_sha256,
                decisions,
                alternatives: altsPayload,
                annotations,
                selections,
            });
            setSavedMarkdown(res.reviewed_markdown);
            onSaved?.(res.reviewed_markdown);
        } catch (err) {
            setSaveError(err instanceof Error ? err.message : 'Failed to save review decisions.');
        } finally {
            setSaving(false);
        }
    };

    const handleDownloadReviewed = () => {
        if (!savedMarkdown) return;
        const blob = new Blob([savedMarkdown], { type: 'text/markdown' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${jobId}-reviewed.md`;
        a.click();
    };

    return (
        <div className="p-4 sm:p-6 space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3">
                <div>
                    <h3 className="text-sm font-semibold text-foreground">
                        Human-in-the-Loop Passage Audit ({readyCount} / {proposals.length} decided)
                    </h3>
                    <p className="text-xs text-muted-foreground">
                        Inspect the native scan and record scholarly decisions without mutating the raw OCR record.
                    </p>
                </div>
                <div className="flex items-center gap-2">
                    {savedMarkdown && (
                        <button
                            onClick={handleDownloadReviewed}
                            className="px-3 py-1.5 rounded-md border text-xs font-medium hover:bg-muted flex items-center gap-1.5"
                        >
                            <Download className="w-3.5 h-3.5" /> Reviewed MD
                        </button>
                    )}
                    <button
                        onClick={handleSave}
                        disabled={saving || readyCount === 0}
                        className="px-3 py-1.5 rounded-md bg-primary text-primary-foreground text-xs font-medium hover:bg-primary/90 disabled:opacity-50 flex items-center gap-1.5"
                    >
                        {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : null}
                        Save Decisions
                    </button>
                </div>
            </div>

            {saveError && (
                <div className="rounded-md border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
                    {saveError}
                </div>
            )}

            {savedMarkdown && (
                <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-300">
                    Decisions saved and reviewed transcript generated.
                </div>
            )}

            <div className="space-y-4">
                {proposals.map((prop, idx) => {
                    const choice = decisions[prop.id];
                    const pageUrl = getPageImageUrl(jobId, prop.page);
                    const sel = selections[prop.id] ?? { original: '', replacement: '' };
                    const ann = annotations[prop.id] ?? {};

                    return (
                        <div key={prop.id} className="rounded-lg border bg-background/60 p-4 space-y-3">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <div>
                                    <span className="text-xs font-mono uppercase text-primary mr-2">
                                        #{String(idx + 1).padStart(2, '0')}
                                    </span>
                                    <span className="text-sm font-semibold">{prop.title}</span>
                                </div>
                                <div className="flex items-center gap-2 text-xs">
                                    <button
                                        type="button"
                                        onClick={() => onSelectPage(prop.page)}
                                        className="px-2 py-1 rounded border hover:bg-muted"
                                    >
                                        Jump to Page {prop.page}
                                    </button>
                                    <a
                                        href={pageUrl}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="px-2 py-1 rounded border hover:bg-muted inline-flex items-center gap-1 text-primary"
                                    >
                                        Full-Res Scan <ExternalLink className="w-3 h-3" />
                                    </a>
                                </div>
                            </div>

                            <p className="text-xs text-muted-foreground">{prop.reason}</p>

                            <div className={`grid gap-3 ${prop.candidate ? 'sm:grid-cols-2' : 'grid-cols-1'}`}>
                                <div className="rounded border bg-muted/30 p-3">
                                    <div className="text-[11px] font-mono uppercase text-muted-foreground mb-1">
                                        OCR Output
                                    </div>
                                    <pre className="text-xs font-mono whitespace-pre-wrap break-words">
                                        {prop.source_text}
                                    </pre>
                                </div>
                                {prop.candidate && (
                                    <div className="rounded border bg-muted/30 p-3">
                                        <div className="text-[11px] font-mono uppercase text-muted-foreground mb-1">
                                            Candidate Reading
                                        </div>
                                        <pre className="text-xs font-mono whitespace-pre-wrap break-words">
                                            {prop.candidate}
                                        </pre>
                                    </div>
                                )}
                            </div>

                            <div className="flex flex-wrap gap-2 pt-1">
                                {(['accept', 'reject', 'defer', 'mark_ambiguous', 'replace_selection'] as DecisionChoice[])
                                    .filter((opt) => opt !== 'accept' || Boolean(prop.candidate))
                                    .map((opt) => {
                                        const labels: Record<DecisionChoice, { text: string; hint: string }> = {
                                            accept: { text: 'Accept candidate', hint: 'Replace OCR text with candidate reading' },
                                            reject: { text: 'Keep OCR as-is', hint: 'Dismiss this flag and keep the current OCR text' },
                                            defer: { text: 'Defer', hint: 'Leave unresolved for later review' },
                                            mark_ambiguous: { text: 'Mark [unclear]', hint: 'Insert [unclear] marker and scholarly footnote' },
                                            replace_selection: { text: 'Edit wording', hint: 'Replace specific words in this passage' },
                                        };
                                        return (
                                            <button
                                                key={opt}
                                                type="button"
                                                title={labels[opt].hint}
                                                onClick={() => setDecisions((d) => ({ ...d, [prop.id]: opt }))}
                                                className={`px-2.5 py-1.5 rounded-md text-xs font-medium border transition-colors ${
                                                    choice === opt
                                                        ? 'bg-primary text-primary-foreground border-primary'
                                                        : 'bg-card hover:bg-muted'
                                                }`}
                                            >
                                                {labels[opt].text}
                                            </button>
                                        );
                                    })}
                            </div>

                            {choice === 'mark_ambiguous' && (
                                <div className="rounded border bg-muted/20 p-3 space-y-2 text-xs">
                                    <label className="block font-medium">
                                        Possible readings (one per line, optional)
                                        <textarea
                                            rows={2}
                                            value={alternativesText[prop.id] ?? ''}
                                            onChange={(e) =>
                                                setAlternativesText((m) => ({ ...m, [prop.id]: e.target.value }))
                                            }
                                            className="mt-1 w-full rounded border bg-background p-2 font-mono"
                                        />
                                    </label>
                                    <div className="grid sm:grid-cols-2 gap-2">
                                        <label className="block font-medium">
                                            Preferred reading (optional)
                                            <input
                                                type="text"
                                                value={ann.preferred ?? ''}
                                                onChange={(e) =>
                                                    setAnnotations((a) => ({
                                                        ...a,
                                                        [prop.id]: { ...ann, preferred: e.target.value },
                                                    }))
                                                }
                                                className="mt-1 w-full rounded border bg-background p-1.5"
                                            />
                                        </label>
                                        <label className="block font-medium">
                                            Reasoning / evidence (optional)
                                            <input
                                                type="text"
                                                value={ann.reasoning ?? ''}
                                                onChange={(e) =>
                                                    setAnnotations((a) => ({
                                                        ...a,
                                                        [prop.id]: { ...ann, reasoning: e.target.value },
                                                    }))
                                                }
                                                className="mt-1 w-full rounded border bg-background p-1.5"
                                            />
                                        </label>
                                    </div>
                                </div>
                            )}

                            {choice === 'replace_selection' && (
                                <div className="rounded border bg-muted/20 p-3 grid sm:grid-cols-2 gap-2 text-xs">
                                    <label className="block font-medium">
                                        Exact original wording
                                        <input
                                            type="text"
                                            value={sel.original}
                                            onChange={(e) =>
                                                setSelections((s) => ({
                                                    ...s,
                                                    [prop.id]: { ...sel, original: e.target.value },
                                                }))
                                            }
                                            className="mt-1 w-full rounded border bg-background p-1.5 font-mono"
                                        />
                                    </label>
                                    <label className="block font-medium">
                                        Replacement wording
                                        <input
                                            type="text"
                                            value={sel.replacement}
                                            onChange={(e) =>
                                                setSelections((s) => ({
                                                    ...s,
                                                    [prop.id]: { ...sel, replacement: e.target.value },
                                                }))
                                            }
                                            className="mt-1 w-full rounded border bg-background p-1.5 font-mono"
                                        />
                                    </label>
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>
        </div>
    );
}
