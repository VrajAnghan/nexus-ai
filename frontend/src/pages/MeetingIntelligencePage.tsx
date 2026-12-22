import { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertCircle,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  Copy,
  FileAudio,
  FileText,
  ListTodo,
  Loader2,
  Mic,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  Users,
  X,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatBytes, formatDate } from '../lib/format';
import type { UserRole } from '../types';
import type { MeetingRecord } from '../types/ecosystem';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
} from '../components/ui/Primitives';

function formatDuration(sec: number | null | undefined): string {
  if (!sec || sec <= 0) return '—';
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function statusPillStyle(status: MeetingRecord['status']): { fg: string; bg: string; label: string } {
  if (status === 'processed') return { fg: 'var(--emerald)', bg: 'var(--emerald-soft)', label: 'Completed' };
  if (status === 'transcribing' || status === 'uploaded') {
    return { fg: 'var(--amber)', bg: 'var(--amber-soft)', label: status === 'transcribing' ? 'Processing' : 'Uploaded' };
  }
  return { fg: 'var(--rose)', bg: 'var(--rose-soft)', label: 'Failed' };
}

interface ParsedTranscriptLine {
  timestamp: string;
  speaker: string | null;
  text: string;
}

function parseTranscriptLines(raw: string): ParsedTranscriptLine[] {
  if (!raw?.trim()) return [];
  return raw
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line, idx) => {
      const tsMatch = line.match(/^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(.*)$/);
      const ts = tsMatch ? tsMatch[1] : formatDuration(idx * 15);
      const rest = tsMatch ? tsMatch[2] : line;
      const spMatch = rest.match(/^([A-Za-z][A-Za-z0-9 ._-]{0,28}):\s+(.+)$/);
      return {
        timestamp: ts,
        speaker: spMatch ? spMatch[1].trim() : null,
        text: spMatch ? spMatch[2].trim() : rest,
      };
    });
}

export function MeetingIntelligencePage({
  userRole: _userRole,
  onToast,
}: {
  userRole: UserRole;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const audioInputRef = useRef<HTMLInputElement | null>(null);
  const transcriptInputRef = useRef<HTMLInputElement | null>(null);

  const [meetings, setMeetings] = useState<MeetingRecord[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detailTab, setDetailTab] = useState<'brief' | 'transcript'>('brief');
  const [historyFilter, setHistoryFilter] = useState('');
  const [loading, setLoading] = useState(true);

  // Ask Across Meetings bar state
  const [askQuery, setAskQuery] = useState('');
  const [asking, setAsking] = useState(false);
  const [askAnswer, setAskAnswer] = useState<{
    answer: string;
    sources: Array<{ meetingId: number; title: string; timestamp: string; snippet: string }>;
  } | null>(null);
  const [highlightedLineIdx, setHighlightedLineIdx] = useState<number | null>(null);

  // Action states
  const [analyzing, setAnalyzing] = useState(false);
  const [converting, setConverting] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<MeetingRecord | null>(null);

  // Upload Recording Modal
  const [showAudioModal, setShowAudioModal] = useState(false);
  const [audioTitle, setAudioTitle] = useState('');
  const [audioDate, setAudioDate] = useState('');
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [uploadingAudio, setUploadingAudio] = useState(false);

  // Transcript Modal
  const [showTranscriptModal, setShowTranscriptModal] = useState(false);
  const [trTitle, setTrTitle] = useState('');
  const [trDate, setTrDate] = useState('');
  const [trParticipants, setTrParticipants] = useState('');
  const [trText, setTrText] = useState('');
  const [savingTranscript, setSavingTranscript] = useState(false);

  const load = async (keepSelection = true) => {
    setLoading(true);
    try {
      const list = await ecoApi.meetings();
      setMeetings(list);
      if (list.length > 0) {
        if (!keepSelection || !selectedId || !list.some((m) => m.id === selectedId)) {
          setSelectedId(list[0].id);
        }
      } else {
        setSelectedId(null);
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed loading meetings');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(true);
  }, []);

  const filteredMeetings = useMemo(() => {
    const q = historyFilter.trim().toLowerCase();
    if (!q) return meetings;
    return meetings.filter(
      (m) =>
        m.title.toLowerCase().includes(q) ||
        (m.summary || '').toLowerCase().includes(q) ||
        m.participants.some((p) => p.toLowerCase().includes(q)),
    );
  }, [meetings, historyFilter]);

  const selected = useMemo(
    () => meetings.find((m) => m.id === selectedId) || null,
    [meetings, selectedId],
  );

  // Poll status automatically while selected meeting is transcribing
  useEffect(() => {
    if (!selected || selected.status !== 'transcribing') return;
    const timer = window.setInterval(async () => {
      try {
        const st = await ecoApi.meetingStatus(selected.id);
        if (st.status !== 'transcribing') {
          window.clearInterval(timer);
          await load(true);
        }
      } catch {
        // ignore transient polling error
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [selected?.id, selected?.status]);

  const parsedLines = useMemo(
    () => (selected ? parseTranscriptLines(selected.transcript_text) : []),
    [selected],
  );

  const handleAskMeetings = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = askQuery.trim();
    if (!q) return;
    setAsking(true);
    try {
      try {
        const ragRes = await ecoApi.askMeetings(q, 5);
        setAskAnswer({
          answer: ragRes.answer,
          sources: ragRes.sources.map((s) => ({
            meetingId: s.meeting_id,
            title: s.meeting_title || `Meeting #${s.meeting_id}`,
            timestamp: formatDuration(s.timestamp),
            snippet: s.relevant_text,
          })),
        });
        return;
      } catch {
        // Fall back to local transcript keyword search if microservice is not configured/offline
      }

      const terms = q.toLowerCase().split(/\s+/).filter((t) => t.length > 2);
      const hits: Array<{ meetingId: number; title: string; timestamp: string; snippet: string; score: number }> = [];

      for (const m of meetings) {
        const lines = parseTranscriptLines(m.transcript_text);
        for (const line of lines) {
          const lower = line.text.toLowerCase();
          const score = terms.reduce((acc, t) => acc + (lower.includes(t) ? 1 : 0), 0);
          if (score > 0) {
            hits.push({
              meetingId: m.id,
              title: m.title,
              timestamp: line.timestamp,
              snippet: line.text,
              score,
            });
          }
        }
      }

      hits.sort((a, b) => b.score - a.score);
      const top = hits.slice(0, 4);

      if (top.length === 0) {
        setAskAnswer({
          answer: 'No matching excerpts were found in your stored meeting transcripts.',
          sources: [],
        });
      } else {
        setAskAnswer({
          answer: `Found ${top.length} relevant excerpt${top.length > 1 ? 's' : ''} across your meetings: "${top[0].snippet}"`,
          sources: top.map(({ meetingId, title, timestamp, snippet }) => ({
            meetingId,
            title,
            timestamp,
            snippet,
          })),
        });
      }
    } finally {
      setAsking(false);
    }
  };

  const jumpToCitation = (meetingId: number, snippet: string) => {
    setSelectedId(meetingId);
    setDetailTab('transcript');
    const target = meetings.find((m) => m.id === meetingId);
    if (target) {
      const lines = parseTranscriptLines(target.transcript_text);
      const idx = lines.findIndex((l) => l.text === snippet);
      setHighlightedLineIdx(idx >= 0 ? idx : null);
    }
  };

  const handleUploadAudio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!audioFile || !audioTitle.trim()) return;
    setUploadingAudio(true);
    try {
      const created = await ecoApi.uploadMeetingRecording(audioFile, audioTitle.trim(), audioDate || undefined);
      setMeetings((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setShowAudioModal(false);
      setAudioTitle('');
      setAudioDate('');
      setAudioFile(null);
      onToast('success', `Uploaded "${created.title}". Ready for analysis.`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Recording upload failed');
    } finally {
      setUploadingAudio(false);
    }
  };

  const handleLoadTranscriptFile = async (file: File | null) => {
    if (!file) return;
    try {
      const content = await file.text();
      setTrText(content);
      if (!trTitle.trim()) {
        setTrTitle(file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '));
      }
      onToast('info', `Loaded transcript from ${file.name}.`);
    } catch {
      onToast('error', 'Failed reading transcript file.');
    } finally {
      if (transcriptInputRef.current) transcriptInputRef.current.value = '';
    }
  };

  const handleSaveTranscript = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trTitle.trim() || !trText.trim()) return;
    setSavingTranscript(true);
    try {
      const participants = trParticipants
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const created = await ecoApi.createMeetingTranscript({
        title: trTitle.trim(),
        meeting_date: trDate || undefined,
        participants,
        transcript_text: trText.trim(),
      });
      setMeetings((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setShowTranscriptModal(false);
      setTrTitle('');
      setTrDate('');
      setTrParticipants('');
      setTrText('');
      onToast('success', `Saved "${created.title}".`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed saving transcript');
    } finally {
      setSavingTranscript(false);
    }
  };

  const handleAnalyze = async (meeting: MeetingRecord) => {
    setAnalyzing(true);
    try {
      const updated = await ecoApi.analyzeMeeting(meeting.id);
      setMeetings((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setDetailTab('brief');
      onToast('success', 'AI summary, decisions, and action items extracted.');
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Meeting analysis failed');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleCreateTasks = async (meeting: MeetingRecord) => {
    setConverting(true);
    try {
      const res = await ecoApi.createTasksFromMeeting(meeting.id);
      onToast('success', `Created ${res.created_tasks.length} task(s) in Tasks & Workflows.`);
      await load(true);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed converting action items');
    } finally {
      setConverting(false);
    }
  };

  const handlePublish = async (meeting: MeetingRecord) => {
    setPublishing(true);
    try {
      await ecoApi.publishMeetingToKb(meeting.id);
      onToast('success', 'Published meeting notes to Knowledge Base.');
      await load(true);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed publishing to Knowledge Base');
    } finally {
      setPublishing(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    try {
      await ecoApi.deleteMeeting(deleteTarget.id);
      setMeetings((prev) => prev.filter((m) => m.id !== deleteTarget.id));
      if (selectedId === deleteTarget.id) setSelectedId(null);
      onToast('info', `Deleted "${deleteTarget.title}".`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Delete failed');
    } finally {
      setDeleteTarget(null);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Knowledge & Meetings"
        title="Meeting Intelligence"
        description="Upload Hinglish or English recordings, extract decisions & action items, and search across meetings."
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <Button variant="secondary" size="sm" onClick={() => setShowTranscriptModal(true)}>
              <FileText className="h-3.5 w-3.5" /> Paste Transcript
            </Button>
            <Button variant="primary" size="sm" onClick={() => setShowAudioModal(true)}>
              <Upload className="h-3.5 w-3.5" /> Upload Recording
            </Button>
          </div>
        }
      />

      {/* Ask Across Meetings Bar */}
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-4 sm:p-5 space-y-3">
        <form onSubmit={handleAskMeetings} className="flex flex-col sm:flex-row gap-2.5">
          <div className="relative flex-1">
            <Search className="h-4 w-4 text-[var(--text-muted)] absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={askQuery}
              onChange={(e) => setAskQuery(e.target.value)}
              placeholder="Ask a question across all completed meetings (e.g., What did we decide about pricing?)..."
              className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] pl-10 pr-4 py-2.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--border-strong)]"
            />
          </div>
          <button
            type="submit"
            disabled={asking || !askQuery.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-[#4338CA] text-white px-4 py-2.5 text-sm font-medium hover:opacity-95 disabled:opacity-50 transition-opacity cursor-pointer shrink-0"
          >
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            Ask AI
          </button>
        </form>

        {askAnswer && (
          <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3">
            <div className="flex items-start justify-between gap-3">
              <p className="font-editorial text-[15px] leading-relaxed text-[var(--text)]">
                {askAnswer.answer}
              </p>
              <button
                type="button"
                onClick={() => setAskAnswer(null)}
                className="text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                aria-label="Dismiss answer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            {askAnswer.sources.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {askAnswer.sources.map((src, i) => (
                  <button
                    key={`${src.meetingId}-${i}`}
                    type="button"
                    onClick={() => jumpToCitation(src.meetingId, src.snippet)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-[#4338CA]/25 bg-[#4338CA]/8 px-3 py-1 text-xs font-medium text-[#4338CA] hover:bg-[#4338CA]/15 transition-colors cursor-pointer"
                  >
                    <span className="truncate max-w-[180px]">{src.title}</span>
                    <span className="font-mono-num">&middot; {src.timestamp}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Two-Column Split Workspace */}
      {loading ? (
        <SkeletonRows count={5} />
      ) : meetings.length === 0 ? (
        <EmptyState
          icon={<Mic className="h-7 w-7" />}
          title="No meetings yet"
          description="Upload an MP3/WAV/M4A recording or paste a transcript to extract structured summaries, decisions, and action items."
          action={
            <Button variant="primary" size="sm" onClick={() => setShowAudioModal(true)}>
              <Upload className="h-3.5 w-3.5" /> Upload First Recording
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          {/* Left Column: Meeting History List */}
          <div className="lg:col-span-4 rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] overflow-hidden">
            <div className="p-3 border-b border-[var(--border)] bg-[var(--surface)]">
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-[var(--text-muted)] absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="search"
                  value={historyFilter}
                  onChange={(e) => setHistoryFilter(e.target.value)}
                  placeholder="Filter meetings..."
                  className="w-full rounded-md border border-[var(--border)] bg-[var(--surface-elevated)] pl-8 pr-3 py-1.5 text-xs text-[var(--text)] focus:outline-none"
                />
              </div>
            </div>

            <div className="divide-y divide-[var(--border)] max-h-[680px] overflow-y-auto">
              {filteredMeetings.map((m) => {
                const st = statusPillStyle(m.status);
                const isSelected = m.id === selectedId;
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => {
                      setSelectedId(m.id);
                      setHighlightedLineIdx(null);
                    }}
                    className={`w-full text-left p-4 transition-colors cursor-pointer ${
                      isSelected ? 'bg-[var(--bg-subtle)]' : 'hover:bg-[var(--surface)]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="text-sm font-semibold text-[var(--text)] line-clamp-1">{m.title}</h3>
                      <span
                        className="rounded-full px-2 py-0.5 text-[10px] font-semibold shrink-0"
                        style={{ color: st.fg, backgroundColor: st.bg }}
                      >
                        {st.label}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center gap-3 text-xs text-[var(--text-muted)]">
                      <span className="inline-flex items-center gap-1">
                        <Calendar className="h-3 w-3" />
                        {m.meeting_date || formatDate(m.created_at)}
                      </span>
                      <span className="inline-flex items-center gap-1 font-mono-num">
                        <Clock className="h-3 w-3" />
                        {formatDuration(m.duration_seconds)}
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right Column: Meeting Detail Canvas */}
          <div className="lg:col-span-8 space-y-4">
            {selected ? (
              <>
                {/* Conditional Status Banners */}
                {(selected.status === 'transcribing' || selected.status === 'uploaded') && (
                  <div className="rounded-xl border border-[var(--amber)]/30 bg-[var(--amber-soft)] px-4 py-3 flex items-center justify-between gap-3 text-xs text-[var(--amber)]">
                    <span className="inline-flex items-center gap-2 font-medium">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      {selected.status === 'transcribing'
                        ? 'Transcribing audio & extracting notes...'
                        : 'Recording uploaded. Click Analyze to extract summary, decisions, and action items.'}
                    </span>
                    <Button variant="secondary" size="sm" onClick={() => handleAnalyze(selected)} disabled={analyzing}>
                      <Sparkles className="h-3.5 w-3.5" /> {analyzing ? 'Analyzing...' : 'Analyze Now'}
                    </Button>
                  </div>
                )}

                {selected.status === 'failed' && (
                  <div className="rounded-xl border border-[var(--rose)]/30 bg-[var(--rose-soft)] px-4 py-3 flex items-center justify-between gap-3 text-xs text-[var(--rose)]">
                    <span className="inline-flex items-center gap-2 font-medium">
                      <AlertCircle className="h-4 w-4 shrink-0" />
                      {selected.error_message || 'Processing failed.'}
                    </span>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={async () => {
                        if (selected.has_recording) {
                          try {
                            await ecoApi.retryMeeting(selected.id);
                            onToast('info', 'Retrying audio transcription in background...');
                            await load(true);
                            return;
                          } catch {
                            // fallback to analyzeMeeting if microservice isn't configured
                          }
                        }
                        await handleAnalyze(selected);
                      }}
                      disabled={analyzing}
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> Retry
                    </Button>
                  </div>
                )}

                {/* Detail Header Card */}
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-elevated)] p-5 space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h2 className="font-display text-xl font-semibold text-[var(--text)]">{selected.title}</h2>
                      <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-[var(--text-muted)]">
                        <span>{selected.meeting_date || formatDate(selected.created_at)}</span>
                        <span>&middot;</span>
                        <span className="font-mono-num">{formatDuration(selected.duration_seconds)}</span>
                        {selected.participants.length > 0 && (
                          <>
                            <span>&middot;</span>
                            <span className="inline-flex items-center gap-1">
                              <Users className="h-3.5 w-3.5" />
                              {selected.participants.join(', ')}
                            </span>
                          </>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button variant="secondary" size="sm" onClick={() => handleAnalyze(selected)} disabled={analyzing}>
                        {analyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                        Analyze
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => handleCreateTasks(selected)}
                        disabled={converting || selected.action_items.length === 0}
                      >
                        <ListTodo className="h-3.5 w-3.5" /> Create Tasks
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => handlePublish(selected)}
                        disabled={publishing || !!selected.published_doc_id}
                      >
                        <BookOpen className="h-3.5 w-3.5" />
                        {selected.published_doc_id ? 'Published' : 'Publish to KB'}
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => setDeleteTarget(selected)}>
                        <Trash2 className="h-3.5 w-3.5 text-[var(--rose)]" />
                      </Button>
                    </div>
                  </div>

                  {/* Tabs */}
                  <div className="flex gap-5 border-b border-[var(--border)]">
                    <button
                      type="button"
                      onClick={() => setDetailTab('brief')}
                      className={`pb-2.5 text-xs font-semibold border-b-2 transition-colors cursor-pointer ${
                        detailTab === 'brief'
                          ? 'border-[var(--text)] text-[var(--text)]'
                          : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text)]'
                      }`}
                    >
                      AI Brief &amp; Action Items
                    </button>
                    <button
                      type="button"
                      onClick={() => setDetailTab('transcript')}
                      className={`pb-2.5 text-xs font-semibold border-b-2 transition-colors cursor-pointer ${
                        detailTab === 'transcript'
                          ? 'border-[var(--text)] text-[var(--text)]'
                          : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text)]'
                      }`}
                    >
                      Timestamped Transcript ({parsedLines.length})
                    </button>
                  </div>

                  {detailTab === 'brief' ? (
                    <div className="space-y-5 pt-1">
                      {/* Summary */}
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-2">
                          Summary
                        </h3>
                        {selected.summary ? (
                          <div className="prose prose-sm max-w-none font-editorial text-[var(--text)]">
                            <ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.summary}</ReactMarkdown>
                          </div>
                        ) : (
                          <p className="text-xs text-[var(--text-muted)]">No summary extracted yet. Click Analyze.</p>
                        )}
                      </div>

                      {/* Decisions */}
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-4">
                        <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-2">
                          Confirmed Decisions
                        </h3>
                        {selected.decisions.length > 0 ? (
                          <ul className="space-y-2">
                            {selected.decisions.map((d, i) => (
                              <li key={i} className="flex items-start gap-2 text-sm text-[var(--text)]">
                                <CheckCircle2 className="h-4 w-4 text-[var(--emerald)] shrink-0 mt-0.5" />
                                <span>{d}</span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <p className="text-xs text-[var(--text-muted)]">No confirmed decisions extracted.</p>
                        )}
                      </div>

                      {/* Action Items Table */}
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
                        <div className="px-4 py-3 border-b border-[var(--border)]">
                          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                            Action Items ({selected.action_items.length})
                          </h3>
                        </div>
                        {selected.action_items.length > 0 ? (
                          <div className="overflow-x-auto">
                            <table className="w-full text-left text-xs">
                              <thead className="border-b border-[var(--border)] text-[var(--text-muted)]">
                                <tr>
                                  <th className="px-4 py-2.5 font-medium">Person</th>
                                  <th className="px-4 py-2.5 font-medium">Task</th>
                                  <th className="px-4 py-2.5 font-medium">Deadline</th>
                                  <th className="px-4 py-2.5 font-medium">Status</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-[var(--border)]">
                                {selected.action_items.map((item, idx) => (
                                  <tr key={idx}>
                                    <td className="px-4 py-2.5 font-medium text-[var(--text)]">
                                      {item.owner || 'Unassigned'}
                                    </td>
                                    <td className="px-4 py-2.5 text-[var(--text-secondary)]">{item.title}</td>
                                    <td className="px-4 py-2.5 font-mono-num text-[var(--text-muted)]">
                                      {item.due_date || '—'}
                                    </td>
                                    <td className="px-4 py-2.5">
                                      <span className="rounded-full bg-[var(--amber-soft)] text-[var(--amber)] px-2 py-0.5 text-[10px] font-semibold">
                                        {item.converted_task_id ? 'Task Created' : 'Pending'}
                                      </span>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : (
                          <p className="p-4 text-xs text-[var(--text-muted)]">No action items extracted.</p>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-2 max-h-[520px] overflow-y-auto pt-1">
                      <div className="flex justify-end pb-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => {
                            navigator.clipboard.writeText(selected.transcript_text || '');
                            onToast('info', 'Transcript copied to clipboard.');
                          }}
                        >
                          <Copy className="h-3.5 w-3.5" /> Copy Transcript
                        </Button>
                      </div>
                      {parsedLines.length > 0 ? (
                        parsedLines.map((line, idx) => (
                          <div
                            key={idx}
                            className={`flex items-start gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${
                              highlightedLineIdx === idx
                                ? 'bg-[#4338CA]/10 border border-[#4338CA]/30'
                                : 'hover:bg-[var(--surface)]'
                            }`}
                          >
                            <span className="font-mono-num text-[11px] rounded bg-[#4338CA]/10 text-[#4338CA] px-2 py-0.5 shrink-0 mt-0.5">
                              {line.timestamp}
                            </span>
                            <div className="text-[var(--text-secondary)]">
                              {line.speaker && (
                                <span className="font-semibold text-[var(--text)] mr-1.5">{line.speaker}:</span>
                              )}
                              <span>{line.text}</span>
                            </div>
                          </div>
                        ))
                      ) : (
                        <p className="text-xs text-[var(--text-muted)]">No transcript text available.</p>
                      )}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <EmptyState icon={<Mic className="h-7 w-7" />} title="Select a meeting" description="Choose a meeting on the left to view its brief and transcript." />
            )}
          </div>
        </div>
      )}

      {/* Upload Recording Modal */}
      <Modal open={showAudioModal} onClose={() => setShowAudioModal(false)} title="Upload Meeting Recording">
        <form onSubmit={handleUploadAudio} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">Meeting Title</label>
            <input
              type="text"
              required
              value={audioTitle}
              onChange={(e) => setAudioTitle(e.target.value)}
              placeholder="e.g., Weekly Pricing & Launch Sync"
              className="w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[var(--text-secondary)] mb-1">Meeting Date (optional)</label>
            <input
              type="date"
              value={audioDate}
              onChange={(e) => setAudioDate(e.target.value)}
              className="w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
            />
          </div>
          <div
            onClick={() => audioInputRef.current?.click()}
            className="rounded-lg border-2 border-dashed border-[var(--border)] bg-[var(--surface)] p-6 text-center cursor-pointer hover:border-[var(--border-strong)]"
          >
            <input
              ref={audioInputRef}
              type="file"
              accept=".mp3,.wav,.m4a,.ogg,.webm,audio/*"
              className="hidden"
              onChange={(e) => setAudioFile(e.target.files?.[0] || null)}
            />
            <FileAudio className="h-7 w-7 mx-auto text-[var(--text-muted)] mb-2" />
            <p className="text-xs font-medium text-[var(--text)]">
              {audioFile ? `${audioFile.name} (${formatBytes(audioFile.size)})` : 'Click to choose MP3, WAV, or M4A recording'}
            </p>
            <p className="text-[11px] text-[var(--text-muted)] mt-1">Supports English, Hindi, and mixed Hinglish</p>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" type="button" onClick={() => setShowAudioModal(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={uploadingAudio || !audioFile || !audioTitle.trim()}>
              {uploadingAudio ? 'Uploading...' : 'Upload Recording'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Paste Transcript Modal */}
      <Modal open={showTranscriptModal} onClose={() => setShowTranscriptModal(false)} title="Paste Meeting Transcript">
        <form onSubmit={handleSaveTranscript} className="space-y-3">
          <div className="flex justify-end">
            <input
              ref={transcriptInputRef}
              type="file"
              accept=".txt,.vtt,.srt,.md"
              className="hidden"
              onChange={(e) => handleLoadTranscriptFile(e.target.files?.[0] || null)}
            />
            <Button type="button" variant="secondary" size="sm" onClick={() => transcriptInputRef.current?.click()}>
              Load .txt / .vtt / .srt
            </Button>
          </div>
          <input
            type="text"
            required
            value={trTitle}
            onChange={(e) => setTrTitle(e.target.value)}
            placeholder="Meeting title"
            className="w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              type="date"
              value={trDate}
              onChange={(e) => setTrDate(e.target.value)}
              className="rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
            />
            <input
              type="text"
              value={trParticipants}
              onChange={(e) => setTrParticipants(e.target.value)}
              placeholder="Participants (comma-separated)"
              className="rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
            />
          </div>
          <textarea
            required
            rows={7}
            value={trText}
            onChange={(e) => setTrText(e.target.value)}
            placeholder="Paste transcript text here..."
            className="w-full rounded-md border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
          />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" type="button" onClick={() => setShowTranscriptModal(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={savingTranscript}>
              {savingTranscript ? 'Saving...' : 'Save Transcript'}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Delete Meeting"
        message={`Are you sure you want to delete "${deleteTarget?.title}"?`}
        confirmLabel="Delete"
        danger
      />
    </div>
  );
}
