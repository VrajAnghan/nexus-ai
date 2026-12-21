import { useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import {
  AlertCircle,
  Calendar,
  Columns3,
  History,
  List,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  Workflow,
  X,
} from 'lucide-react';
import { ApiError } from '../lib/api';
import { ecoApi } from '../lib/ecosystemApi';
import { formatDate, formatRelativeTime, roleRank } from '../lib/format';
import type { UserRole } from '../types';
import type { TaskRecord, WorkflowRun, WorkflowTemplate } from '../types/ecosystem';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Modal,
  PageHeader,
  SkeletonRows,
  StatusPill,
} from '../components/ui/Primitives';

type TabKey = 'tasks' | 'templates' | 'runs';
type TaskView = 'kanban' | 'table';

const KANBAN_COLS: Array<{ status: TaskRecord['status']; label: string; accent: string }> = [
  { status: 'todo', label: 'To Do', accent: 'var(--text-muted)' },
  { status: 'in_progress', label: 'In Progress', accent: 'var(--signal)' },
  { status: 'review', label: 'Review', accent: 'var(--amber)' },
  { status: 'done', label: 'Done', accent: 'var(--emerald)' },
];

const ALL_STATUSES: TaskRecord['status'][] = ['todo', 'in_progress', 'review', 'done', 'cancelled'];
const PRIORITIES: TaskRecord['priority'][] = ['low', 'medium', 'high', 'critical'];

const TRIGGER_EVENTS = [
  { value: 'invoice.uploaded', label: 'invoice.uploaded', desc: 'Fires when a new invoice is uploaded to the ledger' },
  { value: 'invoice.validation_failed', label: 'invoice.validation_failed', desc: 'Fires when arithmetic or GST checks flag an invoice' },
  { value: 'invoice.approved', label: 'invoice.approved', desc: 'Fires when a Manager/Admin approves an invoice' },
  { value: 'document.expiring', label: 'document.expiring', desc: 'Fires when a document approaches its expiration date' },
  { value: 'document.failed', label: 'document.failed', desc: 'Fires when knowledge ingestion or indexing fails' },
];

function priorityStyle(p: string): { fg: string; bg: string } {
  if (p === 'critical') return { fg: 'var(--rose)', bg: 'var(--rose-soft)' };
  if (p === 'high') return { fg: 'var(--amber)', bg: 'var(--amber-soft)' };
  if (p === 'medium') return { fg: 'var(--signal)', bg: 'var(--signal-soft)' };
  return { fg: 'var(--text-muted)', bg: 'var(--bg-subtle)' };
}

function Toggle({
  checked,
  disabled,
  onChange,
  label,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center border transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
        checked ? 'border-[var(--emerald)]' : 'border-[var(--border-strong)] bg-[var(--bg)]'
      }`}
      style={{ backgroundColor: checked ? 'var(--emerald-soft)' : undefined }}
    >
      <span
        className={`inline-block h-3 w-3 transition-transform ${checked ? 'translate-x-4.5' : 'translate-x-0.5'}`}
        style={{ backgroundColor: checked ? 'var(--emerald)' : 'var(--text-muted)' }}
      />
    </button>
  );
}

export function WorkflowsPage({
  userRole,
  onToast,
}: {
  userRole: UserRole;
  onToast: (type: 'success' | 'error' | 'info', msg: string) => void;
}) {
  const [tab, setTab] = useState<TabKey>('tasks');
  const [taskView, setTaskView] = useState<TaskView>('kanban');

  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [templates, setTemplates] = useState<WorkflowTemplate[]>([]);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  // AI Tasks Summary panel
  const [aiSummaryLoading, setAiSummaryLoading] = useState(false);
  const [aiSummary, setAiSummary] = useState<{ summary: string; overdue_count: number; suggestions: string[] } | null>(null);

  // Task Modal
  const [showTaskModal, setShowTaskModal] = useState(false);
  const [editingTask, setEditingTask] = useState<TaskRecord | null>(null);
  const [taskTitle, setTaskTitle] = useState('');
  const [taskDesc, setTaskDesc] = useState('');
  const [taskStatus, setTaskStatus] = useState<TaskRecord['status']>('todo');
  const [taskPriority, setTaskPriority] = useState<TaskRecord['priority']>('medium');
  const [taskDue, setTaskDue] = useState('');
  const [taskTags, setTaskTags] = useState('');
  const [taskEntityType, setTaskEntityType] = useState('');
  const [taskEntityId, setTaskEntityId] = useState('');
  const [taskAiSuggested, setTaskAiSuggested] = useState(false);
  const [savingTask, setSavingTask] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<TaskRecord | null>(null);

  // Template Modal
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [tplName, setTplName] = useState('');
  const [tplDesc, setTplDesc] = useState('');
  const [tplTrigger, setTplTrigger] = useState('invoice.validation_failed');
  const [tplActive, setTplActive] = useState(true);
  const [tplPriority, setTplPriority] = useState<TaskRecord['priority']>('high');
  const [tplDueDays, setTplDueDays] = useState('2');
  const [tplTitleHint, setTplTitleHint] = useState('');
  const [savingTpl, setSavingTpl] = useState(false);
  const [togglingTplId, setTogglingTplId] = useState<number | null>(null);

  const canManage = roleRank(userRole) >= 2;

  const loadAll = async () => {
    setLoading(true);
    try {
      const [tRes, tplRes, rRes] = await Promise.all([
        ecoApi.tasks(),
        ecoApi.workflowTemplates(),
        ecoApi.workflowRuns(),
      ]);
      setTasks(tRes);
      setTemplates(tplRes);
      setRuns(rRes);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed loading workflows');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const filteredTasks = useMemo(() => {
    return tasks.filter((t) => {
      if (priorityFilter !== 'all' && t.priority !== priorityFilter) return false;
      if (statusFilter !== 'all' && t.status !== statusFilter) return false;
      return true;
    });
  }, [tasks, priorityFilter, statusFilter]);

  const metrics = useMemo(() => {
    const open = tasks.filter((t) => t.status !== 'done' && t.status !== 'cancelled').length;
    const overdue = tasks.filter((t) => t.is_overdue && t.status !== 'done' && t.status !== 'cancelled').length;
    const inProgress = tasks.filter((t) => t.status === 'in_progress').length;
    const activeTpls = templates.filter((t) => t.is_active).length;
    return { open, overdue, inProgress, activeTpls, totalRuns: runs.length };
  }, [tasks, templates, runs]);

  const cancelledCount = useMemo(() => filteredTasks.filter((t) => t.status === 'cancelled').length, [filteredTasks]);

  const openCreateTask = (prefillTitle = '', aiSuggested = false) => {
    setEditingTask(null);
    setTaskTitle(prefillTitle);
    setTaskDesc('');
    setTaskStatus('todo');
    setTaskPriority('medium');
    setTaskDue('');
    setTaskTags('');
    setTaskEntityType('');
    setTaskEntityId('');
    setTaskAiSuggested(aiSuggested);
    setShowTaskModal(true);
  };

  const openEditTask = (t: TaskRecord) => {
    setEditingTask(t);
    setTaskTitle(t.title);
    setTaskDesc(t.description || '');
    setTaskStatus(t.status);
    setTaskPriority(t.priority);
    setTaskDue(t.due_date ? t.due_date.slice(0, 10) : '');
    setTaskTags((t.tags || []).join(', '));
    setTaskEntityType(t.entity_type || '');
    setTaskEntityId(t.entity_id || '');
    setTaskAiSuggested(!!t.ai_suggested);
    setShowTaskModal(true);
  };

  const handleSaveTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskTitle.trim()) return;
    setSavingTask(true);
    const payload: Partial<TaskRecord> = {
      title: taskTitle.trim(),
      description: taskDesc.trim(),
      status: taskStatus,
      priority: taskPriority,
      due_date: taskDue || null,
      tags: taskTags
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      entity_type: taskEntityType.trim() || null,
      entity_id: taskEntityId.trim() || null,
      ai_suggested: taskAiSuggested,
    };
    try {
      if (editingTask) {
        const updated = await ecoApi.updateTask(editingTask.id, payload);
        setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
        onToast('success', 'Task updated.');
      } else {
        const created = await ecoApi.createTask(payload);
        setTasks((prev) => [created, ...prev]);
        onToast('success', 'Task created.');
      }
      setShowTaskModal(false);
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed saving task');
    } finally {
      setSavingTask(false);
    }
  };

  const handleQuickStatus = async (task: TaskRecord, status: TaskRecord['status']) => {
    try {
      const updated = await ecoApi.updateTask(task.id, { status });
      setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      onToast('info', `Moved "${task.title}" → ${status.replace(/_/g, ' ')}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Status update failed');
    }
  };

  const handleDeleteTask = async () => {
    if (!deleteTarget) return;
    try {
      await ecoApi.deleteTask(deleteTarget.id);
      setTasks((prev) => prev.filter((t) => t.id !== deleteTarget.id));
      onToast('success', `Deleted task "${deleteTarget.title}".`);
      setDeleteTarget(null);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed deleting task');
    }
  };

  const handleAiSummary = async () => {
    setAiSummaryLoading(true);
    try {
      const res = await ecoApi.tasksAiSummary();
      setAiSummary(res);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'AI summary failed');
    } finally {
      setAiSummaryLoading(false);
    }
  };

  const handleToggleTemplate = async (tpl: WorkflowTemplate) => {
    if (!canManage) return;
    setTogglingTplId(tpl.id);
    try {
      const updated = await ecoApi.toggleWorkflowTemplate(tpl.id, !tpl.is_active);
      setTemplates((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      onToast('info', `${updated.name} ${updated.is_active ? 'activated' : 'paused'}.`);
    } catch (e) {
      onToast('error', e instanceof ApiError ? e.message : 'Failed toggling template');
    } finally {
      setTogglingTplId(null);
    }
  };

  const handleCreateTemplate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tplName.trim()) return;
    setSavingTpl(true);
    try {
      const created = await ecoApi.createWorkflowTemplate({
        name: tplName.trim(),
        description: tplDesc.trim(),
        trigger_event: tplTrigger,
        is_active: tplActive,
        config: {
          priority: tplPriority,
          due_in_days: Number(tplDueDays) || 2,
          ...(tplTitleHint.trim() ? { task_title_template: tplTitleHint.trim() } : {}),
        },
      });
      setTemplates((prev) => [created, ...prev]);
      setShowTemplateModal(false);
      setTplName('');
      setTplDesc('');
      setTplTitleHint('');
      onToast('success', 'Workflow template created.');
    } catch (err) {
      onToast('error', err instanceof ApiError ? err.message : 'Failed creating template');
    } finally {
      setSavingTpl(false);
    }
  };

  const tabs: Array<{ key: TabKey; label: string; count: number }> = [
    { key: 'tasks', label: 'Tasks Board', count: tasks.length },
    { key: 'templates', label: 'Workflow Templates', count: templates.length },
    { key: 'runs', label: 'Automation Runs', count: runs.length },
  ];

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Operations / Automation"
        title="Tasks & Workflows"
        description="Human action queues paired with event-driven workflow templates across invoices, compliance, and documents."
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => void loadAll()}>
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </Button>
            {tab === 'tasks' && (
              <>
                <Button variant="secondary" size="sm" onClick={() => void handleAiSummary()} disabled={aiSummaryLoading}>
                  {aiSummaryLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  AI Summary
                </Button>
                <Button variant="signal" size="sm" onClick={() => openCreateTask()}>
                  <Plus className="h-3.5 w-3.5" /> New Task
                </Button>
              </>
            )}
            {tab === 'templates' && canManage && (
              <Button variant="signal" size="sm" onClick={() => setShowTemplateModal(true)}>
                <Plus className="h-3.5 w-3.5" /> New Template
              </Button>
            )}
          </>
        }
      />

      {/* Hairline KPI Strip */}
      <section className="grid grid-cols-2 lg:grid-cols-5 border-y border-[var(--border)] divide-y lg:divide-y-0 lg:divide-x divide-[var(--border)]">
        {[
          { label: 'Open Tasks', value: String(metrics.open), sub: 'Active queue', accent: 'var(--text)' },
          { label: 'Overdue', value: String(metrics.overdue), sub: 'Past due date', accent: metrics.overdue > 0 ? 'var(--rose)' : 'var(--text)' },
          { label: 'In Progress', value: String(metrics.inProgress), sub: 'Currently active', accent: 'var(--signal)' },
          { label: 'Active Templates', value: String(metrics.activeTpls), sub: `of ${templates.length} total`, accent: 'var(--emerald)' },
          { label: 'Automation Runs', value: String(metrics.totalRuns), sub: 'Recorded executions', accent: 'var(--iris)' },
        ].map((k) => (
          <div key={k.label} className="py-5 px-4 first:pl-0 last:pr-0">
            <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">{k.label}</div>
            <div className="mt-1.5 font-display text-3xl font-semibold font-mono-num tracking-[-0.03em]" style={{ color: k.accent }}>
              {k.value}
            </div>
            <div className="mt-0.5 text-xs text-[var(--text-muted)]">{k.sub}</div>
          </div>
        ))}
      </section>

      {/* Tabs */}
      <div className="flex items-center gap-8 border-b border-[var(--border)] overflow-x-auto">
        {tabs.map((t) => {
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`relative pb-3.5 text-xs font-mono-num uppercase tracking-[0.16em] whitespace-nowrap transition-colors cursor-pointer ${
                active ? 'text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)]'
              }`}
            >
              {t.label}
              <span className="ml-2 text-[10px] text-[var(--signal)]">({t.count})</span>
              {active && (
                <motion.span
                  layoutId="workflows-tab"
                  className="absolute left-0 right-0 bottom-0 h-[2px] bg-[var(--signal)]"
                />
              )}
            </button>
          );
        })}
      </div>

      {loading ? (
        <SkeletonRows count={6} />
      ) : tab === 'tasks' ? (
        <div className="space-y-6">
          {/* AI Tasks Summary Panel */}
          {aiSummary && (
            <motion.section
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              className="border border-[var(--iris)]/35 p-5 space-y-4"
              style={{ backgroundColor: 'var(--iris-soft)' }}
            >
              <div className="flex items-start justify-between gap-4">
                <div className="flex items-center gap-2 font-mono-num text-[11px] uppercase tracking-[0.16em] text-[var(--iris)]">
                  <Sparkles className="h-3.5 w-3.5" />
                  AI Task Briefing
                  {aiSummary.overdue_count > 0 && (
                    <span
                      className="ml-2 px-2 py-0.5 text-[10px]"
                      style={{ backgroundColor: 'var(--rose-soft)', color: 'var(--rose)' }}
                    >
                      {aiSummary.overdue_count} overdue
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setAiSummary(null)}
                  className="text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                  aria-label="Dismiss AI summary"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <p className="text-sm text-[var(--text)] leading-relaxed">{aiSummary.summary}</p>
              {aiSummary.suggestions && aiSummary.suggestions.length > 0 && (
                <div className="space-y-2 pt-2 border-t border-[var(--border)]">
                  <div className="font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    Suggested Next Actions
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {aiSummary.suggestions.map((s, idx) => (
                      <div
                        key={idx}
                        className="flex items-center justify-between gap-3 bg-[var(--surface)] border border-[var(--border)] px-3 py-2 text-xs text-[var(--text-secondary)]"
                      >
                        <span className="leading-snug">{s}</span>
                        <button
                          type="button"
                          onClick={() => openCreateTask(s, true)}
                          className="shrink-0 font-mono-num text-[10px] uppercase tracking-wider text-[var(--signal)] hover:underline cursor-pointer"
                        >
                          + Add
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </motion.section>
          )}

          {/* Toolbar */}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={priorityFilter}
                onChange={(e) => setPriorityFilter(e.target.value)}
                className="bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-1.5 text-xs font-mono-num uppercase"
              >
                <option value="all">All Priorities</option>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
              {taskView === 'table' && (
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-1.5 text-xs font-mono-num uppercase"
                >
                  <option value="all">All Statuses</option>
                  {ALL_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s.replace(/_/g, ' ')}
                    </option>
                  ))}
                </select>
              )}
              {taskView === 'kanban' && cancelledCount > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    setStatusFilter('cancelled');
                    setTaskView('table');
                  }}
                  className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] hover:text-[var(--signal)] cursor-pointer ml-2"
                >
                  {cancelledCount} cancelled (view in table)
                </button>
              )}
            </div>

            <div className="inline-flex border border-[var(--border-strong)] self-start">
              <button
                type="button"
                onClick={() => {
                  setStatusFilter('all');
                  setTaskView('kanban');
                }}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 font-mono-num text-[11px] uppercase tracking-wider cursor-pointer transition-colors ${
                  taskView === 'kanban'
                    ? 'bg-[var(--accent)] text-[var(--accent-ink)]'
                    : 'text-[var(--text-muted)] hover:text-[var(--text)]'
                }`}
              >
                <Columns3 className="h-3.5 w-3.5" /> Kanban
              </button>
              <button
                type="button"
                onClick={() => setTaskView('table')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 font-mono-num text-[11px] uppercase tracking-wider cursor-pointer transition-colors ${
                  taskView === 'table'
                    ? 'bg-[var(--accent)] text-[var(--accent-ink)]'
                    : 'text-[var(--text-muted)] hover:text-[var(--text)]'
                }`}
              >
                <List className="h-3.5 w-3.5" /> Table
              </button>
            </div>
          </div>

          {filteredTasks.length === 0 ? (
            <EmptyState
              icon={<Workflow className="h-6 w-6" />}
              title="No tasks found"
              description="Create a task manually, convert meeting action items, or activate workflow automation templates."
              action={
                <Button variant="signal" size="sm" onClick={() => openCreateTask()}>
                  <Plus className="h-3.5 w-3.5" /> Create First Task
                </Button>
              }
            />
          ) : taskView === 'kanban' ? (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 border-t border-l border-[var(--border)]">
              {KANBAN_COLS.map((col) => {
                const colTasks = filteredTasks.filter((t) => t.status === col.status);
                return (
                  <div
                    key={col.status}
                    className="border-r border-b border-[var(--border)] flex flex-col min-h-[380px] bg-[var(--bg-subtle)]/30"
                  >
                    <div className="flex items-center justify-between px-4 py-3 border-b border-[var(--border)] bg-[var(--surface)]">
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full" style={{ backgroundColor: col.accent }} />
                        <span className="font-mono-num text-[11px] uppercase tracking-[0.14em] text-[var(--text)]">
                          {col.label}
                        </span>
                      </div>
                      <span className="font-mono-num text-[11px] text-[var(--text-muted)]">{colTasks.length}</span>
                    </div>

                    <div className="p-3 space-y-3 flex-1">
                      {colTasks.length === 0 && (
                        <div className="text-[11px] font-mono-num uppercase tracking-wider text-[var(--text-muted)] py-8 text-center">
                          Empty
                        </div>
                      )}
                      {colTasks.map((t) => {
                        const pr = priorityStyle(t.priority);
                        return (
                          <div
                            key={t.id}
                            className="bg-[var(--surface)] border border-[var(--border)] hover:border-[var(--border-strong)] transition-colors p-3.5 space-y-2.5"
                            style={{ borderTop: `2px solid ${pr.fg}` }}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span
                                  className="px-1.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                                  style={{ backgroundColor: pr.bg, color: pr.fg }}
                                >
                                  {t.priority}
                                </span>
                                {t.is_overdue && t.status !== 'done' && (
                                  <span
                                    className="inline-flex items-center gap-1 px-1.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                                    style={{ backgroundColor: 'var(--rose-soft)', color: 'var(--rose)' }}
                                  >
                                    <AlertCircle className="h-2.5 w-2.5" /> Overdue
                                  </span>
                                )}
                                {t.ai_suggested && (
                                  <span
                                    className="px-1.5 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                                    style={{ backgroundColor: 'var(--iris-soft)', color: 'var(--iris)' }}
                                  >
                                    AI
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => openEditTask(t)}
                                  className="p-1 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                                  aria-label="Edit task"
                                >
                                  <Pencil className="h-3 w-3" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleteTarget(t)}
                                  className="p-1 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer"
                                  aria-label="Delete task"
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              </div>
                            </div>

                            <div>
                              <h4 className="text-sm font-medium text-[var(--text)] leading-snug">{t.title}</h4>
                              {t.description && (
                                <p className="mt-1 text-xs text-[var(--text-secondary)] line-clamp-2 leading-relaxed">
                                  {t.description}
                                </p>
                              )}
                            </div>

                            {t.tags && t.tags.length > 0 && (
                              <div className="flex flex-wrap gap-1">
                                {t.tags.slice(0, 3).map((tag) => (
                                  <span
                                    key={tag}
                                    className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase tracking-wider border border-[var(--border)] text-[var(--text-muted)]"
                                  >
                                    {tag}
                                  </span>
                                ))}
                              </div>
                            )}

                            <div className="flex items-center justify-between gap-2 pt-2 border-t border-[var(--border)]">
                              <span className="inline-flex items-center gap-1 font-mono-num text-[10px] text-[var(--text-muted)]">
                                <Calendar className="h-3 w-3" />
                                {t.due_date ? formatDate(t.due_date) : 'No due'}
                              </span>
                              <select
                                value={t.status}
                                onChange={(e) => void handleQuickStatus(t, e.target.value as TaskRecord['status'])}
                                className="bg-[var(--bg)] border border-[var(--border-strong)] px-1.5 py-0.5 font-mono-num text-[10px] uppercase"
                                aria-label="Change task status"
                              >
                                {ALL_STATUSES.map((s) => (
                                  <option key={s} value={s}>
                                    {s.replace(/_/g, ' ')}
                                  </option>
                                ))}
                              </select>
                            </div>
                            {(t.assigned_name || (t.entity_type && t.entity_id)) && (
                              <div className="flex items-center justify-between text-[10px] font-mono-num text-[var(--text-muted)]">
                                <span className="truncate">{t.assigned_name || 'Unassigned'}</span>
                                {t.entity_type && t.entity_id && (
                                  <span className="text-[var(--signal)] shrink-0 ml-2">
                                    {t.entity_type} #{t.entity_id}
                                  </span>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="overflow-x-auto border-b border-[var(--border)]">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    <th className="py-3 pr-4">Task</th>
                    <th className="py-3 px-3">Status</th>
                    <th className="py-3 px-3">Priority</th>
                    <th className="py-3 px-3">Assignee</th>
                    <th className="py-3 px-3">Due Date</th>
                    <th className="py-3 px-3">Entity</th>
                    <th className="py-3 pl-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {filteredTasks.map((t) => {
                    const pr = priorityStyle(t.priority);
                    return (
                      <tr key={t.id} className="hover:bg-[var(--surface-elevated)] transition-colors">
                        <td className="py-3.5 pr-4 min-w-[220px]">
                          <div className="flex items-center gap-2">
                            <span className="font-medium text-[var(--text)]">{t.title}</span>
                            {t.is_overdue && t.status !== 'done' && t.status !== 'cancelled' && (
                              <span
                                className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase"
                                style={{ backgroundColor: 'var(--rose-soft)', color: 'var(--rose)' }}
                              >
                                Overdue
                              </span>
                            )}
                            {t.ai_suggested && (
                              <span
                                className="px-1.5 py-0.5 font-mono-num text-[9px] uppercase"
                                style={{ backgroundColor: 'var(--iris-soft)', color: 'var(--iris)' }}
                              >
                                AI
                              </span>
                            )}
                          </div>
                          {t.description && (
                            <p className="text-xs text-[var(--text-muted)] truncate max-w-md mt-0.5">{t.description}</p>
                          )}
                        </td>
                        <td className="py-3.5 px-3">
                          <select
                            value={t.status}
                            onChange={(e) => void handleQuickStatus(t, e.target.value as TaskRecord['status'])}
                            className="bg-[var(--bg)] border border-[var(--border-strong)] px-2 py-1 text-xs font-mono-num uppercase"
                          >
                            {ALL_STATUSES.map((s) => (
                              <option key={s} value={s}>
                                {s.replace(/_/g, ' ')}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="py-3.5 px-3">
                          <span
                            className="px-2 py-0.5 font-mono-num text-[10px] uppercase tracking-wider"
                            style={{ backgroundColor: pr.bg, color: pr.fg }}
                          >
                            {t.priority}
                          </span>
                        </td>
                        <td className="py-3.5 px-3 text-xs text-[var(--text-secondary)]">
                          {t.assigned_name || 'Unassigned'}
                        </td>
                        <td className="py-3.5 px-3 font-mono-num text-xs text-[var(--text-secondary)]">
                          {t.due_date ? formatDate(t.due_date) : '—'}
                        </td>
                        <td className="py-3.5 px-3 font-mono-num text-xs text-[var(--signal)]">
                          {t.entity_type && t.entity_id ? `${t.entity_type} #${t.entity_id}` : '—'}
                        </td>
                        <td className="py-3.5 pl-3 text-right whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => openEditTask(t)}
                            className="p-1.5 text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
                            aria-label="Edit task"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(t)}
                            className="p-1.5 text-[var(--text-muted)] hover:text-[var(--rose)] cursor-pointer"
                            aria-label="Delete task"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : tab === 'templates' ? (
        <div className="space-y-5">
          {!canManage && (
            <div className="text-xs font-mono-num uppercase tracking-wider text-[var(--text-muted)]">
              Read-only view · Manager or Admin role required to create or toggle automation templates.
            </div>
          )}

          {templates.length === 0 ? (
            <EmptyState
              icon={<Workflow className="h-6 w-6" />}
              title="No workflow templates"
              description="Define automated task triggers for invoice uploads, validation failures, approvals, or document events."
              action={
                canManage && (
                  <Button variant="signal" size="sm" onClick={() => setShowTemplateModal(true)}>
                    <Plus className="h-3.5 w-3.5" /> Create Template
                  </Button>
                )
              }
            />
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 border-t border-l border-[var(--border)]">
              {templates.map((tpl) => (
                <div
                  key={tpl.id}
                  className="border-r border-b border-[var(--border)] p-6 flex flex-col justify-between gap-4 hover:bg-[var(--surface-elevated)] transition-colors"
                >
                  <div className="space-y-2.5">
                    <div className="flex items-start justify-between gap-4">
                      <div>
                        <span
                          className="inline-flex px-2 py-0.5 font-mono-num text-[10px] tracking-wider"
                          style={{ backgroundColor: 'var(--signal-soft)', color: 'var(--signal)' }}
                        >
                          {tpl.trigger_event}
                        </span>
                        <h3 className="mt-2.5 font-display text-xl font-medium text-[var(--text)]">{tpl.name}</h3>
                      </div>
                      <Toggle
                        checked={tpl.is_active}
                        disabled={!canManage || togglingTplId === tpl.id}
                        label={`Toggle ${tpl.name}`}
                        onChange={() => void handleToggleTemplate(tpl)}
                      />
                    </div>
                    <p className="text-sm text-[var(--text-secondary)] leading-relaxed">
                      {tpl.description || 'No description provided.'}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-[var(--border)] font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)]">
                    <span style={{ color: tpl.is_active ? 'var(--emerald)' : 'var(--text-muted)' }}>
                      {tpl.is_active ? 'Active' : 'Paused'}
                    </span>
                    <span>
                      {tpl.config && Object.keys(tpl.config).length > 0
                        ? Object.entries(tpl.config)
                            .slice(0, 2)
                            .map(([k, v]) => `${k}: ${String(v)}`)
                            .join(' · ')
                        : `Created ${formatDate(tpl.created_at)}`}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {runs.length === 0 ? (
            <EmptyState
              icon={<History className="h-6 w-6" />}
              title="No automation runs yet"
              description="Runs are logged here whenever an active workflow template triggers from a workspace event."
            />
          ) : (
            <div className="overflow-x-auto border-b border-[var(--border)]">
              <table className="w-full text-left border-collapse text-sm">
                <thead>
                  <tr className="border-b border-[var(--border-strong)] font-mono-num text-[10px] uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    <th className="py-3 pr-3">Run</th>
                    <th className="py-3 px-3">Trigger Event</th>
                    <th className="py-3 px-3">Entity</th>
                    <th className="py-3 px-3">Summary</th>
                    <th className="py-3 px-3">Status</th>
                    <th className="py-3 pl-3 text-right">Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {runs.map((r) => (
                    <tr key={r.id} className="hover:bg-[var(--surface-elevated)] transition-colors">
                      <td className="py-3.5 pr-3 font-mono-num text-xs text-[var(--text-muted)]">#{r.id}</td>
                      <td className="py-3.5 px-3 font-mono-num text-xs text-[var(--signal)]">{r.trigger_event}</td>
                      <td className="py-3.5 px-3 font-mono-num text-xs text-[var(--text-secondary)]">
                        {r.entity_type && r.entity_id ? `${r.entity_type} #${r.entity_id}` : '—'}
                      </td>
                      <td className="py-3.5 px-3 text-xs text-[var(--text)] max-w-md">{r.summary}</td>
                      <td className="py-3.5 px-3">
                        <StatusPill status={r.status} />
                      </td>
                      <td className="py-3.5 pl-3 text-right font-mono-num text-xs text-[var(--text-muted)] whitespace-nowrap">
                        {formatRelativeTime(r.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Create / Edit Task Modal */}
      <Modal
        open={showTaskModal}
        onClose={() => setShowTaskModal(false)}
        title={editingTask ? `Edit Task #${editingTask.id}` : 'Create Workspace Task'}
      >
        <form onSubmit={handleSaveTask} className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Title
            </label>
            <input
              required
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              placeholder="e.g. Verify GST breakdown on INV-402"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Description
            </label>
            <textarea
              rows={3}
              value={taskDesc}
              onChange={(e) => setTaskDesc(e.target.value)}
              placeholder="Context, acceptance criteria, or escalation instructions."
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Status
              </label>
              <select
                value={taskStatus}
                onChange={(e) => setTaskStatus(e.target.value as TaskRecord['status'])}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm uppercase font-mono-num text-xs"
              >
                {ALL_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s.replace(/_/g, ' ')}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Priority
              </label>
              <select
                value={taskPriority}
                onChange={(e) => setTaskPriority(e.target.value as TaskRecord['priority'])}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm uppercase font-mono-num text-xs"
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Due Date
              </label>
              <input
                type="date"
                value={taskDue}
                onChange={(e) => setTaskDue(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
              />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Tags (comma separated)
              </label>
              <input
                value={taskTags}
                onChange={(e) => setTaskTags(e.target.value)}
                placeholder="gst, finance, urgent"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Entity Type (optional)
              </label>
              <input
                value={taskEntityType}
                onChange={(e) => setTaskEntityType(e.target.value)}
                placeholder="invoice / document / vendor"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Entity ID (optional)
              </label>
              <input
                value={taskEntityId}
                onChange={(e) => setTaskEntityId(e.target.value)}
                placeholder="e.g. 42"
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowTaskModal(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="signal" size="sm" disabled={savingTask}>
              {savingTask && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {editingTask ? 'Save Task' : 'Create Task'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Create Workflow Template Modal */}
      <Modal
        open={showTemplateModal}
        onClose={() => setShowTemplateModal(false)}
        title="Create Workflow Template"
      >
        <form onSubmit={handleCreateTemplate} className="space-y-4">
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Template Name
            </label>
            <input
              required
              value={tplName}
              onChange={(e) => setTplName(e.target.value)}
              placeholder="e.g. Flagged Invoice Escalation"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Trigger Event
            </label>
            <select
              value={tplTrigger}
              onChange={(e) => setTplTrigger(e.target.value)}
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num"
            >
              {TRIGGER_EVENTS.map((ev) => (
                <option key={ev.value} value={ev.value}>
                  {ev.label}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-[var(--text-muted)]">
              {TRIGGER_EVENTS.find((ev) => ev.value === tplTrigger)?.desc}
            </p>
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Description
            </label>
            <textarea
              rows={2}
              value={tplDesc}
              onChange={(e) => setTplDesc(e.target.value)}
              placeholder="Automatically creates a review task when validation fails."
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Default Task Priority
              </label>
              <select
                value={tplPriority}
                onChange={(e) => setTplPriority(e.target.value as TaskRecord['priority'])}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-xs font-mono-num uppercase"
              >
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
                Due In (Days)
              </label>
              <input
                type="number"
                min={0}
                max={90}
                value={tplDueDays}
                onChange={(e) => setTplDueDays(e.target.value)}
                className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm font-mono-num"
              />
            </div>
          </div>
          <div>
            <label className="block font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-1">
              Task Title Template (optional)
            </label>
            <input
              value={tplTitleHint}
              onChange={(e) => setTplTitleHint(e.target.value)}
              placeholder="e.g. Review failed invoice verification"
              className="w-full bg-[var(--bg)] border border-[var(--border-strong)] px-3 py-2 text-sm"
            />
          </div>
          <label className="inline-flex items-center gap-2.5 text-xs text-[var(--text-secondary)] cursor-pointer">
            <input
              type="checkbox"
              checked={tplActive}
              onChange={(e) => setTplActive(e.target.checked)}
              className="accent-[var(--emerald)]"
            />
            Activate immediately after creation
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" size="sm" onClick={() => setShowTemplateModal(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="signal" size="sm" disabled={savingTpl}>
              {savingTpl && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Create Template
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Task"
        message={`Permanently delete task "${deleteTarget?.title}"?`}
        confirmLabel="Delete Task"
        danger
        onConfirm={() => void handleDeleteTask()}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
}
