import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Activity,
  Bell,
  BookOpen,
  Building2,
  Check,
  CheckSquare,
  ChevronDown,
  ChevronsUpDown,
  FileBarChart2,
  FileSpreadsheet,
  FileText,
  FolderKanban,
  History,
  Home,
  LayoutDashboard,
  ListTodo,
  LogOut,
  Mail,
  Menu,
  MessageSquare,
  Mic,
  Moon,
  Plug,
  Plus,
  Receipt,
  Search,
  Settings,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Sun,
  TrendingUp,
  Upload,
  Users,
} from 'lucide-react';
import { CitationDrawer } from './components/CitationDrawer';
import { CommandPalette, type CommandItem } from './components/CommandPalette';
import { DraggableNavBar, type PrimaryNavItem } from './components/DraggableNavBar';
import { NexusLogo } from './components/NexusLogo';
import { DocumentIntelligenceModal } from './components/DocumentIntelligenceModal';
import { InvoiceDetailModal } from './components/InvoiceDetailModal';
import { Drawer, Modal, ToastStack, type ToastItem } from './components/ui/Primitives';
import { api } from './lib/api';
import { ecoApi } from './lib/ecosystemApi';
import { LandingPage } from './pages/LandingPage';

const AssistantPanel = lazy(() => import('./components/AssistantPanel').then((m) => ({ default: m.AssistantPanel })));
const AuthPage = lazy(() => import('./pages/AuthPage').then((m) => ({ default: m.AuthPage })));
const HomePage = lazy(() => import('./pages/HomePage').then((m) => ({ default: m.HomePage })));
const ActivityLogsPage = lazy(() => import('./pages/AdminPages').then((m) => ({ default: m.ActivityLogsPage })));
const MembersPage = lazy(() => import('./pages/AdminPages').then((m) => ({ default: m.MembersPage })));
const SettingsPage = lazy(() => import('./pages/AdminPages').then((m) => ({ default: m.SettingsPage })));
const ChatHistoryPage = lazy(() => import('./pages/ChatHistoryPage').then((m) => ({ default: m.ChatHistoryPage })));
const CollectionsPage = lazy(() => import('./pages/CollectionsPage').then((m) => ({ default: m.CollectionsPage })));
const DocumentsPage = lazy(() => import('./pages/DocumentsPage').then((m) => ({ default: m.DocumentsPage })));
const EmailIntelligencePage = lazy(() => import('./pages/EmailIntelligencePage').then((m) => ({ default: m.EmailIntelligencePage })));
const ExportCenterPage = lazy(() => import('./pages/ExportCenterPage').then((m) => ({ default: m.ExportCenterPage })));
const FinancialIntelligencePage = lazy(() => import('./pages/FinancialIntelligencePage').then((m) => ({ default: m.FinancialIntelligencePage })));
const IntegrationsPage = lazy(() => import('./pages/IntegrationsPage').then((m) => ({ default: m.IntegrationsPage })));
const InvoiceAnalyticsPage = lazy(() => import('./pages/InvoiceAnalyticsPage').then((m) => ({ default: m.InvoiceAnalyticsPage })));
const InvoicesPage = lazy(() => import('./pages/InvoicesPage').then((m) => ({ default: m.InvoicesPage })));
const InvoiceUploadPage = lazy(() => import('./pages/InvoiceUploadPage').then((m) => ({ default: m.InvoiceUploadPage })));
const KnowledgeDashboardPage = lazy(() => import('./pages/KnowledgeDashboardPage').then((m) => ({ default: m.KnowledgeDashboardPage })));
const MeetingIntelligencePage = lazy(() => import('./pages/MeetingIntelligencePage').then((m) => ({ default: m.MeetingIntelligencePage })));
const NotificationsPage = lazy(() => import('./pages/NotificationsPage').then((m) => ({ default: m.NotificationsPage })));
const OverviewPage = lazy(() => import('./pages/OverviewPage').then((m) => ({ default: m.OverviewPage })));
const UnifiedAssistantPage = lazy(() => import('./pages/UnifiedAssistantPage').then((m) => ({ default: m.UnifiedAssistantPage })));
const ReportsPage = lazy(() => import('./pages/ReportsPage').then((m) => ({ default: m.ReportsPage })));
const RiskMonitoringPage = lazy(() => import('./pages/RiskMonitoringPage').then((m) => ({ default: m.RiskMonitoringPage })));
const UniversalSearchPage = lazy(() => import('./pages/UniversalSearchPage').then((m) => ({ default: m.UniversalSearchPage })));
const VendorsPage = lazy(() => import('./pages/VendorsPage').then((m) => ({ default: m.VendorsPage })));
const WorkflowsPage = lazy(() => import('./pages/WorkflowsPage').then((m) => ({ default: m.WorkflowsPage })));
import type {
  AuthStatus,
  ChatScope,
  CollectionRecord,
  DocumentRecord,
  NavRoute,
  SourceCitation,
  UserProfile,
} from './types';

interface NavGroup {
  id: string;
  label: string;
  items: Array<{ id: NavRoute; label: string; icon: React.ComponentType<{ className?: string }> }>;
}

const PRIMARY_NAV: PrimaryNavItem[] = [
  { id: 'overview', label: 'Overview', matchRoutes: ['overview'] },
  {
    id: 'invoices',
    label: 'Invoices',
    matchRoutes: ['invoices', 'invoice-upload', 'invoice-review', 'invoice-dashboard', 'invoice-analytics', 'finance', 'vendors', 'risks', 'invoice-exports'],
  },
  { id: 'meetings', label: 'Meetings', matchRoutes: ['meetings'] },
  {
    id: 'assistant',
    label: 'AI Assistant',
    matchRoutes: ['assistant', 'documents', 'knowledge-dashboard', 'collections', 'ask-knowledge', 'chat-history'],
  },
  {
    id: 'workflows',
    label: 'Operations',
    matchRoutes: ['workflows', 'emails', 'reports', 'notifications'],
  },
];

const SUB_NAV: Array<{
  matchRoutes: NavRoute[];
  items: Array<{ id: NavRoute; label: string }>;
}> = [
  {
    matchRoutes: ['invoices', 'invoice-upload', 'invoice-review', 'invoice-dashboard', 'invoice-analytics', 'finance', 'vendors', 'risks', 'invoice-exports'],
    items: [
      { id: 'invoices', label: 'All Invoices' },
      { id: 'invoice-upload', label: 'Upload' },
      { id: 'finance', label: 'Analytics' },
      { id: 'vendors', label: 'Vendors' },
      { id: 'risks', label: 'Risk' },
      { id: 'invoice-exports', label: 'Exports' },
    ],
  },
  {
    matchRoutes: ['assistant', 'documents', 'knowledge-dashboard', 'collections', 'ask-knowledge', 'chat-history'],
    items: [
      { id: 'assistant', label: 'Chat' },
      { id: 'documents', label: 'Documents' },
      { id: 'collections', label: 'Collections' },
    ],
  },
  {
    matchRoutes: ['workflows', 'emails', 'reports'],
    items: [
      { id: 'workflows', label: 'Tasks & Workflows' },
      { id: 'emails', label: 'Emails' },
      { id: 'reports', label: 'Reports' },
    ],
  },
];

const NAV_GROUPS: NavGroup[] = [
  {
    id: 'workspace',
    label: 'Workspace',
    items: [
      { id: 'home', label: 'Workspace Home', icon: Home },
      { id: 'overview', label: 'Overview', icon: LayoutDashboard },
      { id: 'assistant', label: 'AI Assistant & Docs', icon: Sparkles },
      { id: 'search', label: 'Universal Search', icon: Search },
    ],
  },
  {
    id: 'finance',
    label: 'Financial Intelligence',
    items: [
      { id: 'invoices', label: 'Invoice Intelligence', icon: Receipt },
      { id: 'invoice-upload', label: 'Upload Invoices', icon: Upload },
      { id: 'finance', label: 'Financial Analytics', icon: TrendingUp },
      { id: 'vendors', label: 'Vendors', icon: Building2 },
      { id: 'risks', label: 'Risk Monitoring', icon: ShieldAlert },
      { id: 'invoice-exports', label: 'Export Center', icon: FileSpreadsheet },
    ],
  },
  {
    id: 'knowledge',
    label: 'Documents & Meetings',
    items: [
      { id: 'documents', label: 'Documents', icon: FileText },
      { id: 'collections', label: 'Collections', icon: FolderKanban },
      { id: 'meetings', label: 'Meeting Intelligence', icon: Mic },
    ],
  },
  {
    id: 'ops',
    label: 'Business Operations',
    items: [
      { id: 'workflows', label: 'Tasks & Workflows', icon: ListTodo },
      { id: 'emails', label: 'Email Intelligence', icon: Mail },
      { id: 'notifications', label: 'Notifications', icon: Bell },
      { id: 'reports', label: 'Reports', icon: FileBarChart2 },
    ],
  },
  {
    id: 'admin',
    label: 'Administration',
    items: [
      { id: 'members', label: 'Team Management', icon: Users },
      { id: 'integrations', label: 'Integrations', icon: Plug },
      { id: 'activity', label: 'Audit Logs', icon: Activity },
      { id: 'settings', label: 'Settings', icon: Settings },
    ],
  },
];

export default function App() {
  const [dark, setDark] = useState<boolean>(() => {
    try {
      return localStorage.getItem('nexus_theme') === 'dark';
    } catch {
      return false;
    }
  });
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState(true);

  const [route, setRoute] = useState<NavRoute>('home');
  const [unauthView, setUnauthView] = useState<'landing' | 'auth'>('landing');
  const [authInitialMode, setAuthInitialMode] = useState<'login' | 'register'>('login');
  const [avatarMenuOpen, setAvatarMenuOpen] = useState(false);
  const [expandedGroups, setExpandedGroups] = useState<Record<string, boolean>>({
    workspace: true,
    finance: true,
    knowledge: true,
    ops: true,
    admin: false,
  });
  const [hiddenModules, setHiddenModules] = useState<NavRoute[]>(() => {
    try {
      return JSON.parse(localStorage.getItem('nexus_hidden_modules') || '[]');
    } catch {
      return [];
    }
  });
  const [showCustomize, setShowCustomize] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [drawerAssistant, setDrawerAssistant] = useState(false);
  const [selectedInvoiceId, setSelectedInvoiceId] = useState<number | null>(null);
  const [selectedCitation, setSelectedCitation] = useState<SourceCitation | null>(null);
  const [intelDocId, setIntelDocId] = useState<string | null>(null);
  const [allDocs, setAllDocs] = useState<DocumentRecord[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [collections, setCollections] = useState<CollectionRecord[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [activeConvScope, setActiveConvScope] = useState<ChatScope>('unified');
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    try {
      localStorage.setItem('nexus_theme', dark ? 'dark' : 'light');
    } catch {}
  }, [dark]);

  useEffect(() => {
    try {
      localStorage.setItem('nexus_hidden_modules', JSON.stringify(hiddenModules));
    } catch {}
  }, [hiddenModules]);

  const toast = useCallback((type: 'success' | 'error' | 'info', message: string) => {
    const id = `${Date.now()}_${Math.random()}`;
    setToasts((prev) => [...prev.slice(-3), { id, type, message }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 4500);
  }, []);

  useEffect(() => {
    Promise.all([api.authStatus().catch(() => null), api.me().catch(() => null)])
      .then(([st, me]) => {
        setAuthStatus(st);
        setUser(me);
      })
      .finally(() => setBooting(false));
  }, []);

  useEffect(() => {
    if (!user) return;
    api.collections().then(setCollections).catch(() => {});
    api.documents({ page_size: 200 }).then((r) => setAllDocs(r.items)).catch(() => {});
    ecoApi.notifications({ unread_only: true }).then((r) => setUnreadCount(r.unread_count)).catch(() => {});
  }, [user, refreshKey]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((o) => !o);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'j') {
        e.preventDefault();
        setDrawerAssistant((o) => !o);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const cmdItems = useMemo<CommandItem[]>(
    () => NAV_GROUPS.flatMap((g) => g.items.map((i) => ({ id: i.id, label: i.label, group: g.label }))),
    [],
  );

  const navigate = (r: NavRoute) => {
    setRoute(r);
    setAvatarMenuOpen(false);
    if (r === 'assistant') setActiveConvScope('unified');
    if (r === 'ask-knowledge') setActiveConvScope('knowledge');
    const group = NAV_GROUPS.find((g) => g.items.some((i) => i.id === r));
    if (group) setExpandedGroups((prev) => ({ ...prev, [group.id]: true }));
  };

  const inspectDoc = (doc: DocumentRecord) => {
    setSelectedCitation({
      document_id: doc.id,
      document_name: doc.filename,
      collection_id: doc.collection_id,
      excerpt: '',
    });
  };

  const openDocIntel = (docId: string) => {
    setIntelDocId(docId);
    api.documents({ page_size: 200 }).then((r) => setAllDocs(r.items)).catch(() => {});
  };

  const switchWs = async (wsId: number) => {
    try {
      const updated = await api.switchWorkspace(wsId);
      setUser(updated);
      setActiveConvId(null);
      setRefreshKey((k) => k + 1);
      toast('success', `Switched to ${updated.workspace_name}`);
    } catch {
      toast('error', 'Failed switching workspace');
    }
  };

  const handleCreateWorkspace = async () => {
    const name = window.prompt('New workspace name:');
    if (!name?.trim()) return;
    try {
      const ws = await api.createWorkspace(name.trim());
      await switchWs(ws.id);
    } catch {
      toast('error', 'Failed creating workspace');
    }
  };

  const handleLogout = async () => {
    await api.logout();
    setUser(null);
    setActiveConvId(null);
    setAvatarMenuOpen(false);
    api.authStatus().then(setAuthStatus).catch(() => {});
  };

  const toggleHideModule = (id: NavRoute) => {
    if (id === 'overview' || id === 'settings') return;
    setHiddenModules((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  if (booting) {
    return (
      <div className="min-h-screen bg-[var(--bg)] flex flex-col items-center justify-center gap-4">
        <span className="h-3 w-3 rounded-full bg-[var(--accent)] nexus-live-dot" />
        <div className="font-mono-num text-[11px] uppercase tracking-[0.22em] text-[var(--text-muted)]">
          Loading NEXUS AI…
        </div>
      </div>
    );
  }

  if (!user) {
    if (unauthView === 'landing') {
      return (
        <LandingPage
          needsSetup={Boolean(authStatus?.needs_setup)}
          onSignIn={() => {
            setAuthInitialMode('login');
            setUnauthView('auth');
          }}
          onGetStarted={() => {
            setAuthInitialMode(authStatus?.allow_registration ? 'register' : 'login');
            setUnauthView('auth');
          }}
        />
      );
    }
    return (
      <Suspense fallback={<div className="min-h-screen bg-[var(--bg)]" />}>
        <AuthPage
          status={authStatus || { needs_setup: false, allow_registration: true, authenticated: false }}
          dark={dark}
          initialMode={authInitialMode}
          onBackToLanding={() => setUnauthView('landing')}
          onToggleTheme={() => setDark((d) => !d)}
          onAuthenticated={(u) => {
            setUser(u);
            setRoute('home');
            setRefreshKey((k) => k + 1);
          }}
        />
      </Suspense>
    );
  }

  const isChatView = route === 'assistant' || route === 'ask-knowledge';

  return (
    <div className="flex flex-col h-screen w-full overflow-hidden bg-[var(--bg)] text-[var(--text)]">
      {/* Compact Editorial Top Navigation (Stitch DESIGN.md) */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--bg)]/90 backdrop-blur-md shrink-0">
        <div className="max-w-[1360px] mx-auto h-16 px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
          {/* Left: Brand + Workspace Pill */}
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => navigate('home')}
              className="flex items-center gap-2 cursor-pointer shrink-0 group"
            >
              <NexusLogo className="h-6 w-6 text-[var(--text)] transition-transform group-hover:scale-105" />
              <span className="font-display font-semibold tracking-tight text-base">NEXUS AI</span>
            </button>

            <div className="hidden sm:flex items-center gap-1 pl-3 border-l border-[var(--border)]">
              <select
                aria-label="Workspace selector"
                value={user.workspace_id}
                onChange={(e) => switchWs(Number(e.target.value))}
                className="rounded-full bg-[var(--surface-elevated)] border border-[var(--border)] px-3 py-1 text-xs font-medium text-[var(--text)] max-w-[160px] truncate focus:outline-none focus:border-[var(--accent)] cursor-pointer"
              >
                {user.workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
              <button
                onClick={handleCreateWorkspace}
                title="Create workspace"
                className="p-1.5 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)] cursor-pointer"
              >
                <Plus className="h-3 w-3" />
              </button>
            </div>
          </div>

          {/* Center: Draggable Sliding Pill Navigation */}
          <DraggableNavBar items={PRIMARY_NAV} activeRoute={route} onSelect={navigate} />

            {/* Right: Search, Notifications, User Avatar Menu */}
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => setCmdOpen(true)}
                className="hidden md:inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] px-3 py-1.5 text-xs text-[var(--text-muted)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
              >
                <Search className="h-3.5 w-3.5" />
                <span>Search</span>
                <span className="font-mono-num text-[10px] text-[var(--text-muted)] pl-1">⌘K</span>
              </button>

              <button
                onClick={() => navigate('notifications')}
                aria-label="Notifications"
                className="relative p-2 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-secondary)] hover:text-[var(--text)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
              >
                <Bell className="h-3.5 w-3.5" />
                {unreadCount > 0 && (
                  <span className="absolute -top-0.5 -right-0.5 h-4 min-w-[16px] px-1 rounded-full bg-[var(--signal)] text-white font-mono-num text-[9px] font-semibold flex items-center justify-center">
                    {unreadCount > 9 ? '9+' : unreadCount}
                  </span>
                )}
              </button>

              {/* VA User Avatar Dropdown */}
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setAvatarMenuOpen((v) => !v)}
                  aria-expanded={avatarMenuOpen}
                  aria-label="User menu"
                  className="inline-flex items-center gap-2 rounded-full border border-[var(--border-strong)] bg-[var(--surface-elevated)] pl-1 pr-2.5 py-1 text-xs font-medium text-[var(--text)] hover:bg-[var(--bg-subtle)] transition-colors cursor-pointer"
                >
                  <span className="w-6 h-6 rounded-full bg-[var(--accent)] text-[var(--accent-ink)] text-[10px] font-semibold flex items-center justify-center">
                    {user.full_name
                      .split(' ')
                      .map((s) => s[0])
                      .filter(Boolean)
                      .slice(0, 2)
                      .join('')
                      .toUpperCase() || 'U'}
                  </span>
                  <ChevronDown className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                </button>

                {avatarMenuOpen && (
                  <>
                    <div
                      className="fixed inset-0 z-30"
                      onClick={() => setAvatarMenuOpen(false)}
                    />
                    <div className="absolute right-0 top-full mt-2 w-64 z-40 rounded-xl border border-[var(--border-strong)] bg-[var(--surface-elevated)] shadow-lg p-2 space-y-1">
                      <div className="px-3 py-2 border-b border-[var(--border)]">
                        <div className="text-xs font-semibold text-[var(--text)] truncate">
                          {user.full_name} · <span className="capitalize text-[var(--text-muted)] font-normal">{user.role}</span>
                        </div>
                        <div className="text-[11px] text-[var(--text-muted)] truncate mt-0.5">
                          {user.workspace_name}
                        </div>
                      </div>

                      {/* Workspace Switcher */}
                      {user.workspaces.length > 0 && (
                        <div className="py-1 border-b border-[var(--border)]">
                          <div className="px-3 py-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                            Switch Workspace
                          </div>
                          {user.workspaces.map((w) => {
                            const isCurrent = w.id === user.workspace_id;
                            return (
                              <button
                                key={w.id}
                                type="button"
                                onClick={() => {
                                  setAvatarMenuOpen(false);
                                  if (!isCurrent) switchWs(w.id);
                                }}
                                className="w-full flex items-center justify-between px-3 py-1.5 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text)] cursor-pointer"
                              >
                                <span className="truncate">{w.name}</span>
                                {isCurrent && <Check className="h-3.5 w-3.5 text-[var(--text)] shrink-0" />}
                              </button>
                            );
                          })}
                          <button
                            type="button"
                            onClick={() => {
                              setAvatarMenuOpen(false);
                              handleCreateWorkspace();
                            }}
                            className="w-full flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text)] cursor-pointer"
                          >
                            <Plus className="h-3.5 w-3.5" /> New Workspace
                          </button>
                        </div>
                      )}

                      <div className="py-1">
                        {[
                          { id: 'members' as NavRoute, label: 'Team Management', icon: Users },
                          { id: 'integrations' as NavRoute, label: 'Integrations', icon: Plug },
                          { id: 'activity' as NavRoute, label: 'Audit Logs', icon: Activity },
                          { id: 'settings' as NavRoute, label: 'Settings', icon: Settings },
                        ].map((item) => {
                          const Icon = item.icon;
                          return (
                            <button
                              key={item.id}
                              type="button"
                              onClick={() => {
                                setAvatarMenuOpen(false);
                                navigate(item.id);
                              }}
                              className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text)] cursor-pointer"
                            >
                              <Icon className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                              <span>{item.label}</span>
                            </button>
                          );
                        })}

                        {/* Dark/Light Mode Toggle below Settings */}
                        <button
                          type="button"
                          onClick={() => setDark((d) => !d)}
                          className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text)] cursor-pointer"
                        >
                          <span className="flex items-center gap-2.5">
                            {dark ? <Sun className="h-3.5 w-3.5 text-[var(--text-muted)]" /> : <Moon className="h-3.5 w-3.5 text-[var(--text-muted)]" />}
                            <span>{dark ? 'Light Mode' : 'Dark Mode'}</span>
                          </span>
                          <span className="text-[10px] text-[var(--text-muted)]">{dark ? 'On' : 'Off'}</span>
                        </button>
                      </div>

                      <div className="pt-1 border-t border-[var(--border)]">
                        <button
                          type="button"
                          onClick={() => {
                            setAvatarMenuOpen(false);
                            handleLogout();
                          }}
                          className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs text-[var(--rose)] hover:bg-[var(--bg-subtle)] cursor-pointer"
                        >
                          <LogOut className="h-3.5 w-3.5" />
                          <span>Sign out</span>
                        </button>
                      </div>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Contextual Sub-Tab Bar */}
          {(() => {
            const activeSub = SUB_NAV.find((s) => s.matchRoutes.includes(route));
            if (!activeSub) return null;
            return (
              <div className="border-t border-[var(--border)] bg-[var(--surface)]/70">
                <div className="max-w-[1360px] mx-auto px-4 sm:px-6 flex items-center gap-6 overflow-x-auto">
                  {activeSub.items.map((sub) => {
                    const isSubActive = route === sub.id;
                    return (
                      <button
                        key={sub.id}
                        type="button"
                        onClick={() => navigate(sub.id)}
                        className={`py-2.5 text-xs font-medium border-b-2 whitespace-nowrap transition-colors cursor-pointer ${
                          isSubActive
                            ? 'border-[var(--accent)] text-[var(--text)]'
                            : 'border-transparent text-[var(--text-muted)] hover:text-[var(--text)]'
                        }`}
                      >
                        {sub.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })()}
      </header>

      {/* Main Content */}
      <main
        className={`flex-1 min-h-0 ${
          isChatView ? 'flex flex-col overflow-hidden' : 'overflow-y-auto px-4 sm:px-6 lg:px-8 py-8'
        }`}
      >
        <AnimatePresence mode="wait">
          <motion.div
            key={`${route}_${refreshKey}`}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
            className={isChatView ? 'flex-1 min-h-0 flex flex-col' : 'max-w-[1360px] mx-auto w-full'}
          >
            <Suspense fallback={<div className="py-12 text-xs text-[var(--text-muted)]">Loading module…</div>}>
            {route === 'home' && (
              <HomePage
                workspaceName={user.workspace_name}
                userName={user.full_name}
                onNavigate={navigate}
                onSelectInvoice={setSelectedInvoiceId}
                onOpenAssistant={() => navigate('assistant')}
                onResumeConversation={(id, sc) => {
                  setActiveConvId(id);
                  setActiveConvScope(sc);
                  navigate(sc === 'knowledge' ? 'ask-knowledge' : 'assistant');
                }}
              />
            )}
            {route === 'overview' && (
              <OverviewPage
                dark={dark}
                workspaceName={user.workspace_name}
                userName={user.full_name}
                onNavigate={navigate}
                onSelectInvoice={setSelectedInvoiceId}
                onOpenAssistant={() => navigate('assistant')}
                onResumeChat={(convId) => {
                  setActiveConvId(convId);
                  navigate('assistant');
                }}
              />
            )}
            {route === 'assistant' && (
              <UnifiedAssistantPage
                conversationId={activeConvId}
                initialScope={activeConvScope}
                collections={collections}
                onConversationChange={(id) => setActiveConvId(id)}
                onSelectCitation={setSelectedCitation}
                onSelectInvoice={setSelectedInvoiceId}
                onNavigate={navigate}
                onDocumentsUploaded={() => setRefreshKey((k) => k + 1)}
                onToast={toast}
              />
            )}
            {route === 'search' && (
              <UniversalSearchPage
                onNavigate={navigate}
                onSelectInvoice={setSelectedInvoiceId}
                onInspectDocId={openDocIntel}
                onToast={toast}
              />
            )}
            {route === 'invoice-dashboard' && <InvoiceAnalyticsPage />}
            {route === 'invoices' && (
              <InvoicesPage
                userRole={user.role}
                refreshKey={refreshKey}
                onSelectInvoice={setSelectedInvoiceId}
                onNavigate={navigate}
                onToast={toast}
              />
            )}
            {route === 'invoice-review' && (
              <InvoicesPage
                defaultStatus="Needs Review"
                title="Review & Approval"
                eyebrow="Financial Intelligence / Queue"
                userRole={user.role}
                refreshKey={refreshKey}
                onSelectInvoice={setSelectedInvoiceId}
                onNavigate={navigate}
                onToast={toast}
              />
            )}
            {route === 'invoice-upload' && (
              <InvoiceUploadPage
                onSelectInvoice={setSelectedInvoiceId}
                onUploaded={() => setRefreshKey((k) => k + 1)}
                onToast={toast}
              />
            )}
            {route === 'invoice-analytics' && <InvoiceAnalyticsPage />}
            {route === 'finance' && (
              <FinancialIntelligencePage
                userRole={user.role}
                onSelectInvoice={setSelectedInvoiceId}
                onToast={toast}
              />
            )}
            {route === 'vendors' && (
              <VendorsPage
                userRole={user.role}
                onSelectInvoice={setSelectedInvoiceId}
                onToast={toast}
              />
            )}
            {route === 'risks' && (
              <RiskMonitoringPage
                userRole={user.role}
                onSelectInvoice={setSelectedInvoiceId}
                onToast={toast}
              />
            )}
            {route === 'invoice-exports' && <ExportCenterPage onToast={toast} />}
            {route === 'knowledge-dashboard' && (
              <KnowledgeDashboardPage onNavigate={navigate} onInspectDoc={inspectDoc} />
            )}
            {route === 'documents' && (
              <DocumentsPage
                userRole={user.role}
                onInspectDoc={inspectDoc}
                onAnalyzeDoc={openDocIntel}
                onToast={toast}
              />
            )}
            {route === 'collections' && <CollectionsPage userRole={user.role} onToast={toast} />}
            {(route === 'ask-knowledge' || route === 'chat-history') && (
              <UnifiedAssistantPage
                conversationId={activeConvId}
                initialScope={route === 'ask-knowledge' ? 'knowledge' : activeConvScope}
                collections={collections}
                onConversationChange={(id) => setActiveConvId(id)}
                onSelectCitation={setSelectedCitation}
                onSelectInvoice={setSelectedInvoiceId}
                onNavigate={navigate}
                onDocumentsUploaded={() => setRefreshKey((k) => k + 1)}
                onToast={toast}
              />
            )}
            {route === 'meetings' && <MeetingIntelligencePage userRole={user.role} onToast={toast} />}
            {route === 'workflows' && <WorkflowsPage userRole={user.role} onToast={toast} />}
            {route === 'emails' && (
              <EmailIntelligencePage
                userRole={user.role}
                onSelectInvoice={setSelectedInvoiceId}
                onToast={toast}
              />
            )}
            {route === 'notifications' && (
              <NotificationsPage
                userRole={user.role}
                onUnreadChange={setUnreadCount}
                onToast={toast}
              />
            )}
            {route === 'reports' && <ReportsPage userRole={user.role} onToast={toast} />}
            {route === 'members' && <MembersPage user={user} onToast={toast} />}
            {route === 'integrations' && <IntegrationsPage userRole={user.role} onToast={toast} />}
            {route === 'activity' && <ActivityLogsPage />}
            {route === 'settings' && (
              <SettingsPage user={user} dark={dark} onToggleTheme={() => setDark((d) => !d)} onToast={toast} />
            )}
            </Suspense>
          </motion.div>
        </AnimatePresence>
      </main>

      {/* Persistent Global Executive AI Drawer */}
      <Drawer
        open={drawerAssistant}
        onClose={() => setDrawerAssistant(false)}
        title="NEXUS Executive Assistant"
        subtitle="Ctrl+J · Connected across all 11 business modules"
        widthClass="max-w-xl"
      >
        <div className="h-[calc(100vh-76px)]">
          <AssistantPanel
            compact
            conversationId={activeConvId}
            initialScope="unified"
            collections={collections}
            onConversationChange={(id) => setActiveConvId(id)}
            onSelectCitation={setSelectedCitation}
            onSelectInvoice={setSelectedInvoiceId}
            onToast={toast}
          />
        </div>
      </Drawer>

      {/* Split-Pane Invoice Reviewer */}
      <InvoiceDetailModal
        invoiceId={selectedInvoiceId}
        userRole={user.role}
        onClose={() => setSelectedInvoiceId(null)}
        onChanged={() => setRefreshKey((k) => k + 1)}
        onToast={toast}
      />

      {/* Click-to-Inspect Source Citation Drawer */}
      <CitationDrawer citation={selectedCitation} onClose={() => setSelectedCitation(null)} />

      {/* Smart Document Intelligence & Version Diff Drawer */}
      <DocumentIntelligenceModal
        docId={intelDocId}
        allDocs={allDocs}
        onClose={() => setIntelDocId(null)}
        onToast={toast}
      />

      {/* Customize Menu Visibility Modal */}
      <Modal open={showCustomize} onClose={() => setShowCustomize(false)} title="Customize Visible Modules">
        <p className="text-xs text-[var(--text-secondary)] mb-4">
          Hide modules you don't need from the workspace menu (they remain accessible via ⌘K / Ctrl+K).
        </p>
        <div className="space-y-4 max-h-[60vh] overflow-y-auto">
          {NAV_GROUPS.map((g) => (
            <div key={g.id}>
              <div className="font-mono-num text-[10px] uppercase tracking-wider text-[var(--text-muted)] mb-2">{g.label}</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                {g.items.map((item) => {
                  const locked = item.id === 'overview' || item.id === 'settings';
                  const checked = !hiddenModules.includes(item.id);
                  return (
                    <label
                      key={item.id}
                      className={`flex items-center gap-2 rounded-md border border-[var(--border)] px-3 py-2 text-xs ${
                        locked ? 'opacity-50' : 'cursor-pointer hover:bg-[var(--bg-subtle)]'
                      }`}
                    >
                      <input
                        type="checkbox"
                        disabled={locked}
                        checked={checked}
                        onChange={() => toggleHideModule(item.id)}
                      />
                      <span>{item.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </Modal>

      {/* Ctrl+K Command Palette */}
      <CommandPalette open={cmdOpen} onClose={() => setCmdOpen(false)} items={cmdItems} onSelect={navigate} />

      <ToastStack toasts={toasts} onDismiss={(id) => setToasts((p) => p.filter((t) => t.id !== id))} />
    </div>
  );
}
