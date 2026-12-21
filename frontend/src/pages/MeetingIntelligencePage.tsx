import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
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
  Sparkles,
  Trash2,
  Users,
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
  return `${m}m ${String(s).padStart(2, '0')}s`;
}

function statusPillStyle(status: MeetingRecord['status']): { fg: string; bg: string } {
  if (status === 'processed') return { fg: 'var(--emerald)', bg: 'var(--emerald-soft)' };
  if (status === 'transcribing' || status === 'uploaded') return { fg: 'var(--amber)', bg: 'var(--amber-soft)' };
  return { fg: 'var(--rose)', bg: 'var(--rose-soft)' };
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
  const [loading, setLoading] = useState(true);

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

  const selected = useMemo(
    () => meetings.find((m) => m.id === selectedId) || null,
    [meetings, selectedId],
  );

  const wordCount = useMemo(() => {
    if (!selected?.transcript_text) return 0;
    return selected.transcript_text.trim().split(/\s+/).filter(Boolean).length;
  }, [selected]);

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

  const handleCreateTranscript = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trTitle.trim() || !trText.trim()) return;
    setSavingTranscript(true);
    try {
      const created = await ecoApi.createMeetingTranscript({
        title: trTitle.trim(),
        meeting_date: trDate || undefined,
        participants: trParticipants
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        transcript_text: trText.trim(),
      });
      setMeetings((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setShowTranscriptModal(false);
      setTrTitle('');
      setTrDate('');
      setTrParticipants('');
      setTrText('');
      onToast('success', `Created meeting "${created.title}".`);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed saving transcript');
    } finally {
      setSavingTranscript(false);
    }
  };

  const handleAnalyze = async () => {
    if (!selected) return;
    setAnalyzing(true);
    try {
      const updated = await ecoApi.analyzeMeeting(selected.id);
      setMeetings((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      onToast('success', 'Meeting analyzed: summary, decisions, and action items updated.');
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Meeting analysis failed');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleConvertTasks = async () => {
    if (!selected) return;
    setConverting(true);
    try {
      const res = await ecoApi.createTasksFromMeeting(selected.id);
      const count = res.created_tasks?.length || 0;
      onToast('success', `Converted ${count} action item${count === 1 ? '' : 's'} into workspace tasks.`);
      const refreshed = await ecoApi.meeting(selected.id);
      setMeetings((prev) => prev.map((m) => (m.id === refreshed.id ? refreshed : m)));
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed converting action items');
    } finally {
      setConverting(false);
    }
  };

  const handlePublishKb = async () => {
    if (!selected) return;
    setPublishing(true);
    try {
      const res = await ecoApi.publishMeetingToKb(selected.id);
      if (res.success) {
        onToast('success', `Published meeting notes to Knowledge Base (DOC ${res.document_id.slice(0, 8)}).`);
        const refreshed = await ecoApi.meeting(selected.id);
        setMeetings((prev) => prev.map((m) => (m.id === refreshed.id ? refreshed : m)));
      }
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed publishing to Knowledge Base');
    } finally {
      setPublishing(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    try {
      await ecoApi.deleteMeeting(deleteTarget.id);
      const next = meetings.filter((m) => m.id !== deleteTarget.id);
      setMeetings(next);
      setSelectedId(next[0]?.id ?? null);
      setDeleteTarget(null);
      onToast('success', `Deleted meeting "${deleteTarget.title}".`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed deleting meeting');
    }
  };

  const handleCopyTranscript = async () => {
    if (!selected?.transcript_text) return;
    try {
      await navigator.clipboard.writeText(selected.transcript_text);
      onToast('info', 'Transcript copied to clipboard.');
    } catch {
      onToast('error', 'Could not copy transcript.');
    }
  };

  const unconvertedCount = useMemo(() => {
    if (!selected?.action_items) return 0;
    return selected.action_items.filter((a) => !a.converted_task_id).length;
  }, [selected]);

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Knowledge / Notes Studio"
        title="Meeting Intelligence"
        description="Transcribe audio recordings or import transcripts to extract executive briefs, decisions, tasks, and searchable knowledge notes."
        actions={
          <>
            <Button variant="ghost" size="sm" onClick={() => void load(true)} aria-label="Refresh meetings">
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
            <Button variant="secondary" size="sm" onClick={() => setShowAudioModal(true)}>
              <Mic className="h-3.5 w-3.5" /> Upload Recording
            </Button>
            <Button variant="signal" size="sm" onClick={() => setShowTranscriptModal(true)}>
              <FileText className="h-3.5 w-3.5" /> Add Transcript
            </Button>
          </>
        }
      />

      {loading ? (
        <SkeletonRows count={6} />
      ) : meetings.length === 0 ? (
        <EmptyState
          icon={<Mic className="h-7 w-7" />}
          title="No meetings in studio yet"
          description="Upload an audio recording (.mp3, .wav, .m4a, .ogg, .webm) or paste a transcript (.txt, .vtt, .srt, .md) to begin."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button variant="secondary" size="sm" onClick={() => setShowAudioModal(true)}>
                <Mic className="h-3.5 w-3.5" /> Upload Recording
              </Button>
              <Button variant="signal" size="sm" onClick={() => setShowTranscriptModal(true)}>
                <FileText className="h-3.5 w-3.5" /> Add Transcript
              </Button>
            </div>
          }
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 border border-[var(--border)] bg-[var(--surface)]/40 min-h-[640px]">
          {/* Meetings List Left */}
          <div className="lg:col-span-4 border-b lg:border-b-0 lg:border-r border-[var(--border)] max-h-[720px] overflow-y-auto divide-y divide-[var(--border)]">
            {meetings.map((m) => {
              const active = m.id === selectedId;
              const st = statusPillStyle(m.status);
              return (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(m.id);
                    setDetailTab('brief');
                  }}
                  className={`w-full text-left p-4 transition-colors cursor-pointer space-y-2 ${
                    active ? 'bg-[var(--surface-elevated)]' : 'hover:bg-[var(--surface)]'
                  }`}
                  style={{
                    borderLeft: active ? '2px solid var(--signal)' : '2px solid transparent',
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-sm font-medium text-[var(--text)] leading-snug">{m.title}</h3>
                    <span
                      className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase tracking-wider shrink-0"
                      style={{ backgroundColor: st.bg, color: st.fg }}
                    >
                      {m.status}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-3 font-mono-num text-[10px] text-[var(--text-muted)]">
                    <span className="inline-flex items-center gap-1">
                      <Calendar className="h-3 w-3" />
                      {m.meeting_date ? formatDate(m.meeting_date) : formatDate(m.created_at)}
                    </span>
                    {m.has_recording && (
                      <span className="inline-flex items-center gap-1 text-[var(--iris)]">
                        <FileAudio className="h-3 w-3" /> Audio
                      </span>
                    )}
                    <span>{m.action_items?.length || 0} actions</span>
                  </div>
                  {m.published_doc_id && (
                    <div className="inline-flex items-center gap-1 font-mono-num text-[9px] uppercase tracking-wider text-[var(--emerald)]">
                      <BookOpen className="h-3 w-3" /> Published to KB
                    </div>
                  )}
                </button>
              );
            })}
          </div>

          {/* Studio Detail Right */}
          <div className="lg:col-span-8 flex flex-col">
            {!selected ? (
              <div className="flex-1 flex items-center justify-center p-12 text-sm text-[var(--text-muted)]">
                Select a meeting from the list to inspect notes.
              </div>
            ) : (
              <div className="p-6 space-y-6 overflow-y-auto max-h-[720px]">
                {/* Header */}
                <div className="space-y-4 border-b border-[var(--border)] pb-5">
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="space-y-2 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                          style={{
                            backgroundColor: statusPillStyle(selected.status).bg,
                            color: statusPillStyle(selected.status).fg,
                          }}
                        >
                          {selected.status}
                        </span>
                        {selected.has_recording && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase border border-[var(--border-strong)] text-[var(--iris)]">
                            <FileAudio className="h-3 w-3" /> Recording Attached
                          </span>
                        )}
                        {selected.published_doc_id && (
                          <span
                            className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase"
                            style={{ backgroundColor: 'var(--emerald-soft)', color: 'var(--emerald)' }}
                          >
                            <BookOpen className="h-3 w-3" /> Published · DOC {selected.published_doc_id.slice(0, 8)}
                          </span>
                        )}
                      </div>
                      <h2 className="font-display text-2xl font-medium text-[var(--text)] leading-tight">
                        {selected.title}
                      </h2>
                      <div className="flex flex-wrap items-center gap-4 text-xs font-mono-num text-[var(--text-muted)]">
                        <span className="inline-flex items-center gap-1.5">
                          <Calendar className="h-3.5 w-3.5" />
                          {selected.meeting_date ? formatDate(selected.meeting_date) : formatDate(selected.created_at)}
                        </span>
                        {selected.duration_seconds && (
                          <span className="inline-flex items-center gap-1.5">
                            <Clock className="h-3.5 w-3.5" />
                            {formatDuration(selected.duration_seconds)}
                          </span>
                        )}
                        {selected.participants && selected.participants.length > 0 && (
                          <span className="inline-flex items-center gap-1.5">
                            <Users className="h-3.5 w-3.5" />
                            {selected.participants.join(', ')}
                          </span>
                        )}
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => setDeleteTarget(selected)}
                      className="p-2 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer border border-[var(--border)] hover:border-[var(--rose)]/40"
                      aria-label="Delete meeting"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>

                  {selected.error_message && (
                    <div
                      className="px-3 py-2 text-xs border border-[var(--rose)]/40 text-[var(--rose)]"
                      style={{ backgroundColor: 'var(--rose-soft)' }}
                    >
                      {selected.error_message}
                    </div>
                  )}

                  {/* Primary Studio Actions */}
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button variant="secondary" size="sm" onClick={() => void handleAnalyze()} disabled={analyzing}>
                      {analyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                      {analyzing ? 'Analyzing…' : 'Analyze Notes'}
                    </Button>
                    <Button
                      variant="signal"
                      size="sm"
                      onClick={() => void handleConvertTasks()}
                      disabled={converting || !selected.action_items || selected.action_items.length === 0}
                    >
                      {converting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ListTodo className="h-3.5 w-3.5" />}
                      Convert Action Items → Tasks
                      {unconvertedCount > 0 ? ` (${unconvertedCount})` : ''}
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => void handlePublishKb()}
                      disabled={publishing || !!selected.published_doc_id}
                    >
                      {publishing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BookOpen className="h-3.5 w-3.5" />}
                      {selected.published_doc_id ? 'Published to Knowledge Base' : 'Publish Notes → Knowledge Base'}
                    </Button>
                  </div>
                </div>

                {/* Inner Tabs */}
                <div className="flex items-center gap-6 border-b border-[var(--border)]">
                  {[
                    { key: 'brief' as const, label: 'Executive Brief & Actions' },
                    { key: 'transcript' as const, label: `Full Transcript (${wordCount} words)` },
                  ].map((t) => {
                    const active = detailTab === t.key;
                    return (
                      <button
                        key={t.key}
                        type="button"
                        onClick={() => setDetailTab(t.key)}
                        className={`relative pb-3 font-mono-num text-[11px] uppercase tracking-[0.14em] cursor-pointer transition-colors ${
                          active ? 'text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
                        }`}
                      >
                        {t.label}
                        {active && (
                          <motion.span
                            layoutId="meeting-detail-tab"
                            className="absolute left-0 right-0 bottom-0 h-[2px] bg-[var(--signal)]"
                          />
                        )}
                      </button>
                    );
                  })}
                </div>

                {detailTab === 'brief' ? (
                  <div className="space-y-8">
                    {/* AI Summary */}
                    <section className="space-y-2.5">
                      <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                        01 / AI Summary
                      </div>
                      {selected.summary ? (
                        <div className="nexus-md text-sm text-[var(--text-secondary)] border-l-2 border-[var(--signal)] pl-4 py-1">
                          <ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.summary}</ReactMarkdown>
                        </div>
                      ) : (
                        <p className="text-xs text-[var(--text-muted)] border border-dashed border-[var(--border-strong)] p-4">
                          No summary extracted yet. Click <strong className="text-[var(--text)]">Analyze Notes</strong> to process this meeting.
                        </p>
                      )}
                    </section>

                    {/* Decisions */}
                    <section className="space-y-3 pt-5 border-t border-[var(--border)]">
                      <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                        02 / Key Decisions ({selected.decisions?.length || 0})
                      </div>
                      {selected.decisions && selected.decisions.length > 0 ? (
                        <ol className="divide-y divide-[var(--border)] border-y border-[var(--border)]">
                          {selected.decisions.map((d, idx) => (
                            <li key={idx} className="flex items-start gap-4 py-3 text-sm text-[var(--text)]">
                              <span className="font-mono-num text-xs text-[var(--signal)] shrink-0 mt-0.5">
                                {String(idx + 1).padStart(2, '0')}
                              </span>
                              <span className="leading-relaxed">{d}</span>
                            </li>
                          ))}
                        </ol>
                      ) : (
                        <p className="text-xs text-[var(--text-muted)]">No decisions recorded yet.</p>
                      )}
                    </section>

                    {/* Action Items */}
                    <section className="space-y-3 pt-5 border-t border-[var(--border)]">
                      <div className="font-mono-num text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                        03 / Action Items ({selected.action_items?.length || 0})
                      </div>
                      {selected.action_items && selected.action_items.length > 0 ? (
                        <div className="overflow-x-auto border-b border-[var(--border)]">
                          <table className="w-full text-left border-collapse text-sm">
                            <thead>
                              <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.14em] text-[var(--text-muted)]">
                                <th className="py-2.5 pr-3">Action Item</th>
                                <th className="py-2.5 px-3">Owner</th>
                                <th className="py-2.5 px-3">Due</th>
                                <th className="py-2.5 px-3">Priority</th>
                                <th className="py-2.5 pl-3 text-right">Task Status</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[var(--border)]">
                              {selected.action_items.map((item, idx) => (
                                <tr key={idx} className="hover:bg-[var(--surface-elevated)] transition-colors">
                                  <td className="py-3 pr-3 text-[var(--text)]">{item.title}</td>
                                  <td className="py-3 px-3 text-xs text-[var(--text-secondary)]">
                                    {item.owner || '—'}
                                  </td>
                                  <td className="py-3 px-3 font-mono-num text-xs text-[var(--text-muted)]">
                                    {item.due_date ? formatDate(item.due_date) : '—'}
                                  </td>
                                  <td className="py-3 px-3 font-mono-num text-[10px] uppercase text-[var(--signal)]">
                                    {item.priority || 'medium'}
                                  </td>
                                  <td className="py-3 pl-3 text-right whitespace-nowrap">
                                    {item.converted_task_id ? (
                                      <span
                                        className="inline-flex items-center gap-1 px-2 py-0.5 font-mono-num text-[10px] uppercase"
                                        style={{ backgroundColor: 'var(--emerald-soft)', color: 'var(--emerald)' }}
                                      >
                                        <CheckCircle2 className="h-3 w-3" /> Task #{item.converted_task_id}
                                      </span>
                                    ) : (
                                      <span className="font-mono-num text-[10px] uppercase text-[var(--text-muted)]">
                                        Pending
                                      </span>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <p className="text-xs text-[var(--text-muted)]">No action items extracted yet.</p>
                      )}
                    </section>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                        Raw Transcript · {wordCount} words
                      </span>
                      <Button variant="ghost" size="sm" onClick={() => void handleCopyTranscript()}>
                        <Copy className="h-3.5 w-3.5" /> Copy
                      </Button>
                    </div>
                    <div className="border border-[var(--border)] bg-[var(--bg)] p-5 text-sm text-[var(--text-secondary)] whitespace-pre-wrap leading-relaxed font-sans max-h-[500px] overflow-y-auto">
                      {selected.transcript_text || 'No transcript text available yet.'}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Upload Audio Recording Modal */}
      <Modal
        open={showAudioModal}
        onClose={() => setShowAudioModal(false)}
        title="Upload Meeting Recording"
      >
        <form onSubmit={handleUploadAudio} className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Meeting Title
            </label>
            <input
              required
              value={audioTitle}
              onChange={(e) => setAudioTitle(e.target.value)}
              placeholder="e.g. Q4 Vendor Renewal Review"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Meeting Date (optional)
            </label>
            <input
              type="date"
              value={audioDate}
              onChange={(e) => setAudioDate(e.target.value)}
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
            />
          </div>
          <div className="border border-dashed border-[var(--border-strong)] p-6 text-center space-y-3">
            <FileAudio className="h-7 w-7 mx-auto text-[var(--iris)]" />
            <div className="text-xs text-[var(--text-secondary)]">
              Accepted formats: <span className="font-mono-num">.mp3, .wav, .m4a, .ogg, .webm</span>
            </div>
            <input
              ref={audioInputRef}
              type="file"
              accept=".mp3,.wav,.m4a,.ogg,.webm,audio/*"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0] || null;
                setAudioFile(f);
                if (f && !audioTitle.trim()) {
                  setAudioTitle(f.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '));
                }
              }}
            />
            <Button type="button" variant="secondary" size="sm" onClick={() => audioInputRef.current?.click()}>
              {audioFile ? 'Change Audio File' : 'Select Audio File'}
            </Button>
            {audioFile && (
              <div className="font-mono-num text-[11px] text-[var(--emerald)]">
                {audioFile.name} ({formatBytes(audioFile.size)})
              </div>
            )}
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowAudioModal(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="signal" size="sm" disabled={uploadingAudio || !audioFile}>
              {uploadingAudio && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {uploadingAudio ? 'Uploading…' : 'Upload Recording'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Paste / Upload Transcript Modal */}
      <Modal
        open={showTranscriptModal}
        onClose={() => setShowTranscriptModal(false)}
        title="Add Meeting Transcript"
        wide
      >
        <form onSubmit={handleCreateTranscript} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Meeting Title
              </label>
              <input
                required
                value={trTitle}
                onChange={(e) => setTrTitle(e.target.value)}
                placeholder="Weekly Finance Ops Sync"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Meeting Date (optional)
              </label>
              <input
                type="date"
                value={trDate}
                onChange={(e) => setTrDate(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
              />
            </div>
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Participants (comma separated)
            </label>
            <input
              value={trParticipants}
              onChange={(e) => setTrParticipants(e.target.value)}
              placeholder="Aarav, Priya, Finance Team"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                Transcript Text
              </label>
              <div>
                <input
                  ref={transcriptInputRef}
                  type="file"
                  accept=".txt,.vtt,.srt,.md"
                  className="hidden"
                  onChange={(e) => void handleLoadTranscriptFile(e.target.files?.[0] || null)}
                />
                <button
                  type="button"
                  onClick={() => transcriptInputRef.current?.click()}
                  className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--signal)] hover:underline cursor-pointer"
                >
                  Load .txt / .vtt / .srt / .md file
                </button>
              </div>
            </div>
            <textarea
              required
              rows={9}
              value={trText}
              onChange={(e) => setTrText(e.target.value)}
              placeholder="Paste meeting notes, VTT captions, or SRT transcript here…"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowTranscriptModal(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="signal" size="sm" disabled={savingTranscript}>
              {savingTranscript && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Save Transcript
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Meeting"
        message={`Delete meeting "${deleteTarget?.title}"? Published Knowledge Base documents remain preserved.`}
        confirmLabel="Delete Meeting"
        danger
        onConfirm={() => void handleDelete()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
