import { useEffect, useRef, useState } from 'react';
import Lenis from 'lenis';
import {
  AnimatePresence,
  motion,
  useScroll,
  useSpring,
  useTransform,
} from 'framer-motion';
import {
  ArrowRight,
  ArrowUpRight,
  CheckCircle2,
  Menu,
  Search,
  X,
} from 'lucide-react';

const EASE_EDITORIAL: [number, number, number, number] = [0.22, 1, 0.36, 1];
const SPRING_SCROLL = { stiffness: 140, damping: 26, mass: 0.25 };

const INVOICE_STAGES = [
  {
    id: 0,
    tag: '01 · Document Arrival',
    title: 'Sample PDF uploaded',
    desc: 'Vanguard Precision.pdf enters the workspace queue without manual entry.',
    badge: 'Document arrived',
    highlight: 'none' as const,
  },
  {
    id: 1,
    tag: '02 · Vendor & Invoice Details',
    title: 'Supplier & date extracted',
    desc: 'Vanguard Precision Ltd, #INV-0421, and invoice date captured.',
    badge: 'Vendor matched',
    highlight: 'vendor' as const,
  },
  {
    id: 2,
    tag: '03 · GSTIN & Line Items',
    title: 'GSTIN & HSN 8466 revealed',
    desc: '15-digit GSTIN 29AABCV3910M1Z4 (Karnataka) and 2 line items parsed.',
    badge: '2 line items parsed',
    highlight: 'lines' as const,
  },
  {
    id: 3,
    tag: '04 · Taxable & GST Amounts',
    title: 'CGST, SGST & total appear',
    desc: '₹84,000 taxable base + 9% CGST + 9% SGST = ₹99,120 total.',
    badge: '₹99,120.00 totaled',
    highlight: 'totals' as const,
  },
  {
    id: 4,
    tag: '05 · Deterministic Validation',
    title: 'GSTIN & arithmetic verified',
    desc: 'Checksum, intra-state tax split, and HSN rate checks all pass.',
    badge: 'GST Validation Passed',
    highlight: 'validation' as const,
  },
  {
    id: 5,
    tag: '06 · Review Readiness',
    title: 'Ready for Manager approval',
    desc: 'Validation complete; routed cleanly to the Manager approval queue.',
    badge: 'Ready for approval',
    highlight: 'approval' as const,
  },
] as const;

const KG_ORDER: Array<keyof typeof KG_NODES> = [
  'vendor-policy',
  'approval-limits',
  'procurement',
  'gst-sop',
  'finance-handbook',
];

const KG_NODES = {
  'vendor-policy': {
    collection: 'Vendor Contracts',
    citation: '§2.4 · Page 4',
    title: 'Vendor_Policy_v3.pdf',
    passage:
      '“Monthly stationery and office supply expenses up to ₹15,000 are pre-approved when billed by a GST-registered vendor.”',
    related: 'Approval Limits, Procurement Guidelines',
    aiLink: 'Cited in November stationery spend query',
  },
  'approval-limits': {
    collection: 'Finance Governance',
    citation: 'Sheet 1 · Row 12',
    title: 'Approval_Limits.xlsx',
    passage:
      '“Invoices above ₹50,000 require Manager approval; single-shipment freight up to ₹1,25,000 is eligible under standard freight SLA.”',
    related: 'Vendor Policy, Internal Finance Handbook',
    aiLink: 'Governs INV-0417 & INV-0421 routing',
  },
  procurement: {
    collection: 'Operations SOP',
    citation: '§4.1 · Page 9',
    title: 'Procurement_Guidelines.docx',
    passage:
      '“All recurring machine tooling and office vendors must maintain an active 15-character GSTIN on file prior to invoice settlement.”',
    related: 'Vendor Policy, GST Compliance SOP, Internal Finance Handbook',
    aiLink: 'Referenced in vendor onboarding checks',
  },
  'gst-sop': {
    collection: 'Tax & Compliance',
    citation: '§1.2 · Page 2',
    title: 'GST_Compliance_SOP.pdf',
    passage:
      '“Intra-state supplies require equal CGST + SGST splits; inter-state supplies must declare IGST matching the supplier state code.”',
    related: 'Procurement Guidelines, Internal Finance Handbook',
    aiLink: 'Enforced in Python invoice validation layer',
  },
  'finance-handbook': {
    collection: 'Executive Playbook',
    citation: '§7.3 · Page 22',
    title: 'Internal_Finance_Handbook.pdf',
    passage:
      '“Every approval, rejection, and export is immutably logged with user identity, workspace scope, and timestamp for audit readiness.”',
    related: 'Approval Limits, Procurement Guidelines, GST Compliance SOP',
    aiLink: 'Powers workspace audit & compliance reports',
  },
} as const;

const AI_DEMOS = {
  stationery: {
    question: 'How much did we spend on stationery in November?',
    answer: 'You spent ₹12,450 across 4 invoices in November 2026.',
    sub: 'PaperCraft Office Supplies accounted for ₹8,465 across two invoices. Total spend remains within the ₹15,000 monthly stationery cap.',
    citations: [
      { label: 'INV-0402 · PaperCraft Office Supplies', value: '₹5,120' },
      { label: 'INV-0409 · PaperCraft Office Supplies', value: '₹3,345' },
      { label: 'INV-0412 · Archival Print & Bind', value: '₹2,485' },
      { label: 'INV-0415 · Metro Stationers', value: '₹1,500' },
    ],
    docCite: 'Document citation: Vendor_Policy_v3.pdf (§2.4 Office Supplies Cap)',
    showConfirm: false,
  },
  vanguard: {
    question: 'Find invoices from Vanguard Precision.',
    answer: 'Found 2 invoices from Vanguard Precision Ltd totaling ₹1,64,120.',
    sub: 'GSTIN 29AABCV3910M1Z4 (Karnataka). One invoice (#INV-0421) is pending Manager review.',
    citations: [
      { label: 'INV-0421 · Vanguard Precision Ltd (Pending)', value: '₹99,120' },
      { label: 'INV-0388 · Vanguard Precision Ltd (Approved)', value: '₹65,000' },
    ],
    docCite: 'Source: Verified SQLite invoice ledger',
    showConfirm: false,
  },
  procurement: {
    question: 'Summarise our procurement policy.',
    answer: 'Vendors require an active GSTIN, and spend above ₹50,000 requires Manager approval.',
    sub: 'Stationery up to ₹15,000/month is pre-approved; freight shipments up to ₹1,25,000 require Manager sign-off.',
    citations: [
      { label: 'Procurement_Guidelines.docx · §4.1', value: 'Page 9' },
      { label: 'Vendor_Policy_v3.pdf · §2.4', value: 'Page 4' },
    ],
    docCite: 'Document citations: Scoped Knowledge Collections',
    showConfirm: false,
  },
  pending: {
    question: 'Which invoices need approval?',
    answer: 'There are 3 invoices currently in the Needs Review queue totaling ₹2,61,520.',
    sub: 'All three passed deterministic GST checksum validation and await Manager sign-off.',
    citations: [
      { label: 'INV-0417 · Apex Logistics Pvt Ltd', value: '₹1,14,200' },
      { label: 'INV-0421 · Vanguard Precision Ltd', value: '₹99,120' },
      { label: 'INV-0014 · Apex Logistics Pvt Ltd', value: '₹48,200' },
    ],
    docCite: 'Source: Live approval queue query',
    showConfirm: false,
  },
  approve14: {
    question: 'Approve invoice #14',
    answer: 'Invoice #14 (Apex Logistics · ₹48,200) passed GSTIN verification and is within your Manager approval limit.',
    sub: 'Because approving an invoice changes financial ledger state, NEXUS requires your explicit confirmation below.',
    citations: [
      { label: 'INV-0014 · Apex Logistics Pvt Ltd (GSTIN 27AABCA9182K1Z5)', value: '₹48,200' },
    ],
    docCite: 'Document citation: Approval_Limits_Matrix.xlsx (Manager Queue · ₹2,50,000 cap)',
    showConfirm: true,
  },
} as const;

const GOVERNANCE_ROWS = [
  {
    safeguard: 'Workspace isolation',
    guarantee:
      'Every workspace maintains its own isolated invoice ledger and scoped document collections, so records never cross workspace boundaries.',
    enforcement: 'Scoped SQLite & ChromaDB collections',
  },
  {
    safeguard: 'Role-based access',
    guarantee:
      'Member, Manager, and Admin roles govern who can upload documents, approve invoices, export ledgers, and manage team access.',
    enforcement: 'Enforced per API route',
  },
  {
    safeguard: 'Secure authentication',
    guarantee:
      'Protected workspace sessions with scrypt credential hashing and rate-limited sign-in endpoints.',
    enforcement: 'Session token & scrypt',
  },
  {
    safeguard: 'Human confirmation',
    guarantee:
      'Approving or rejecting invoices via the AI assistant always pauses for explicit user confirmation before writing to the ledger.',
    enforcement: 'No silent state mutations',
  },
] as const;

const NAV_CHAPTERS = [
  { id: 'scene-inversion', href: '#scene-inversion', label: 'Story' },
  { id: 'invoices', href: '#invoices', label: 'Invoices' },
  { id: 'knowledge', href: '#knowledge', label: 'Knowledge' },
  { id: 'assistant', href: '#assistant', label: 'Assistant' },
  { id: 'security', href: '#security', label: 'Governance' },
] as const;

export function LandingPage({
  needsSetup,
  onSignIn,
  onGetStarted,
}: {
  needsSetup: boolean;
  onSignIn: () => void;
  onGetStarted: () => void;
}) {
  const [heroMode, setHeroMode] = useState<'invoices' | 'knowledge' | 'assistant'>('invoices');
  const [dismissedCards, setDismissedCards] = useState<number[]>([]);
  const [invStage, setInvStage] = useState<number>(0);
  const [kgNode, setKgNode] = useState<keyof typeof KG_NODES>('vendor-policy');
  const [aiQuery, setAiQuery] = useState<keyof typeof AI_DEMOS>('approve14');
  const [showCitations, setShowCitations] = useState(true);
  const [simConfirmState, setSimConfirmState] = useState<'idle' | 'confirmed' | 'dismissed'>('idle');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [chapterId, setChapterId] = useState<string>('hero-scene');
  const [headerHidden, setHeaderHidden] = useState(false);

  const invManualLockRef = useRef(false);
  const lastScrollYRef = useRef(0);
  const heroSceneRef = useRef<HTMLElement>(null);
  const inversionRef = useRef<HTMLElement>(null);
  const invStageRefs = useRef<Array<HTMLButtonElement | null>>([]);

  // 0. Scoped inertial smooth scrolling (Lenis) + Headroom scroll direction detection
  useEffect(() => {
    const prefersReduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    if (prefersReduced) {
      const onScrollDir = () => {
        const y = window.scrollY || 0;
        if (y > 90 && y > lastScrollYRef.current + 6) {
          setHeaderHidden(true);
        } else if (y < lastScrollYRef.current - 6 || y <= 90) {
          setHeaderHidden(false);
        }
        lastScrollYRef.current = y;
      };
      window.addEventListener('scroll', onScrollDir, { passive: true });
      return () => window.removeEventListener('scroll', onScrollDir);
    }

    const lenis = new Lenis({
      duration: 1.05,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      smoothWheel: true,
    });

    lenis.on('scroll', ({ scroll, direction }) => {
      if (scroll > 90 && direction === 1) {
        setHeaderHidden(true);
      } else if (direction === -1 || scroll <= 90) {
        setHeaderHidden(false);
      }
    });

    let rafId = 0;
    const raf = (time: number) => {
      lenis.raf(time);
      rafId = requestAnimationFrame(raf);
    };
    rafId = requestAnimationFrame(raf);

    const onAnchorClick = (e: MouseEvent) => {
      const anchor = (e.target as HTMLElement | null)?.closest('a[href^="#"]');
      const href = anchor?.getAttribute('href');
      if (!href || href === '#') return;
      const targetEl = document.querySelector(href);
      if (targetEl instanceof HTMLElement) {
        e.preventDefault();
        lenis.scrollTo(targetEl, { offset: -64 });
      }
    };
    document.addEventListener('click', onAnchorClick);

    return () => {
      document.removeEventListener('click', onAnchorClick);
      cancelAnimationFrame(rafId);
      lenis.destroy();
    };
  }, []);

  // 1. Compositor-only global scroll progress hairline
  const { scrollYProgress } = useScroll();
  const smoothGlobalProgress = useSpring(scrollYProgress, SPRING_SCROLL);

  // 2. Hero parallax (no blur)
  const { scrollYProgress: heroScroll } = useScroll({
    target: heroSceneRef,
    offset: ['start start', 'end start'],
  });
  const smoothHero = useSpring(heroScroll, SPRING_SCROLL);
  const heroHeadY = useTransform(smoothHero, [0, 1], [0, -18]);
  const heroHeadOpacity = useTransform(smoothHero, [0, 0.75], [1, 0.35]);
  const heroFrameY = useTransform(smoothHero, [0, 1], [0, -14]);
  const heroFrameScale = useTransform(smoothHero, [0, 0.5, 1], [1, 1.01, 0.99]);

  // 3. Signature Scroll-Pinned Dark Inversion (#FFFFFF -> #0A0A0A -> #FFFFFF)
  const { scrollYProgress: invScroll } = useScroll({
    target: inversionRef,
    offset: ['start end', 'end start'],
  });
  const smoothInv = useSpring(invScroll, SPRING_SCROLL);
  const invBg = useTransform(
    smoothInv,
    [0, 0.22, 0.78, 1],
    ['#FFFFFF', '#0A0A0A', '#0A0A0A', '#FFFFFF'],
  );
  const invText = useTransform(
    smoothInv,
    [0, 0.22, 0.78, 1],
    ['#0A0A0A', '#FFFFFF', '#FFFFFF', '#0A0A0A'],
  );

  // 4. Chapter nav observer
  useEffect(() => {
    const ids = ['hero-scene', ...NAV_CHAPTERS.map((c) => c.id)];
    const obs = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting && entry.target.id) {
            setChapterId(entry.target.id);
          }
        }
      },
      { rootMargin: '-32% 0px -55% 0px' },
    );
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (el) obs.observe(el);
    });
    return () => obs.disconnect();
  }, []);

  // 5. Centered IntersectionObserver for 6-stage Invoice walkthrough
  useEffect(() => {
    const obs = new IntersectionObserver(
      (entries) => {
        if (invManualLockRef.current || window.innerWidth < 1024) return;
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const idx = Number(entry.target.getAttribute('data-inv-index'));
            if (!Number.isNaN(idx)) setInvStage(idx);
          }
        }
      },
      { rootMargin: '-40% 0px -40% 0px', threshold: 0.1 },
    );
    invStageRefs.current.forEach((el) => {
      if (el) obs.observe(el);
    });
    return () => obs.disconnect();
  }, []);

  const activeInvStage = INVOICE_STAGES[invStage] || INVOICE_STAGES[0];
  const activeKg = KG_NODES[kgNode];
  const activeAi = AI_DEMOS[aiQuery];

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#0A0A0A] overflow-x-clip">
      {/* Global Scroll Progress Hairline */}
      <div className="fixed top-0 left-0 right-0 z-50 h-0.5 bg-[#E5E5E5] pointer-events-none" aria-hidden="true">
        <motion.div
          className="h-full bg-[#0A0A0A] origin-left"
          style={{ scaleX: smoothGlobalProgress }}
        />
      </div>

      {/* SMART HEADROOM NAVIGATION (Hides on scroll down, reveals on scroll up) */}
      <header
        className={`sticky top-0 z-40 bg-[#FFFFFF]/95 backdrop-blur-md border-b border-[#E5E5E5] transition-transform duration-300 ease-out ${
          headerHidden ? '-translate-y-full' : 'translate-y-0'
        }`}
      >
        <div className="max-w-7xl mx-auto px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
          <a href="#hero-scene" className="flex items-center gap-2.5 shrink-0">
            <span className="w-2.5 h-2.5 rounded-full bg-[#0A0A0A] inline-block" />
            <span className="font-display font-medium text-[15px] tracking-[0.06em] uppercase text-[#0A0A0A]">
              NEXUS AI
            </span>
          </a>

          {/* Centered Uppercase Links with Vertical Hairline Separators */}
          <nav aria-label="Public Navigation" className="hidden md:flex items-center text-[11px] font-medium uppercase tracking-[0.14em]">
            {NAV_CHAPTERS.map((item, idx) => {
              const active = chapterId === item.id;
              return (
                <div key={item.id} className="flex items-center">
                  {idx > 0 && <span className="w-px h-3.5 bg-[#D4D4D4]" aria-hidden="true" />}
                  <a
                    href={item.href}
                    className={`px-4 py-1 transition-colors ${
                      active ? 'text-[#0A0A0A] underline underline-offset-4' : 'text-[#525252] hover:text-[#0A0A0A]'
                    }`}
                  >
                    {item.label}
                  </a>
                </div>
              );
            })}
          </nav>

          {/* Right Actions */}
          <div className="flex items-center gap-3">
            {!needsSetup && (
              <button
                onClick={onSignIn}
                className="hidden sm:inline-block px-3 py-2 text-[11px] font-medium uppercase tracking-[0.14em] text-[#525252] hover:text-[#0A0A0A] transition-colors cursor-pointer"
              >
                Sign in
              </button>
            )}
            <button
              onClick={onGetStarted}
              className="border border-[#0A0A0A] text-[#0A0A0A] hover:bg-[#0A0A0A] hover:text-[#FFFFFF] px-4 py-2 text-[11px] font-medium uppercase tracking-[0.14em] transition-colors cursor-pointer"
            >
              {needsSetup ? 'Initialize' : 'Get Started'}
            </button>
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              aria-label="Open navigation menu"
              className="md:hidden w-9 h-9 border border-[#E5E5E5] hover:border-[#0A0A0A] inline-flex items-center justify-center cursor-pointer"
            >
              <Menu className="h-4 w-4" />
            </button>
          </div>
        </div>
      </header>

      <main>
        {/* 1. ASYMMETRIC OFFSET HERO */}
        <section ref={heroSceneRef} id="hero-scene" className="bg-[#FFFFFF] text-[#0A0A0A] border-b border-[#E5E5E5]">
          <div className="max-w-7xl mx-auto px-6 lg:px-8 pt-14 pb-20 lg:pt-20 lg:pb-28">
            <div className="mb-6 flex items-center justify-between text-[11px] font-medium uppercase tracking-[0.16em] text-[#525252]">
              <span>Unified AI Business Workspace</span>
              <span>01 / Introduction</span>
            </div>

            {/* Massive Upper-Left Display Headline (Regular weight) */}
            <motion.h1
              initial={{ opacity: 0, y: 18 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.65, ease: EASE_EDITORIAL }}
              style={{ y: heroHeadY, opacity: heroHeadOpacity }}
              className="font-display font-normal text-[clamp(2.5rem,6vw,5.25rem)] leading-[1.03] tracking-[-0.03em] text-[#0A0A0A] max-w-5xl mb-14 lg:mb-20"
            >
              <span className="block">Everything your business needs to know.</span>
              <span className="block font-editorial italic font-normal text-[#525252]">In one place.</span>
            </motion.h1>

            {/* Right-Aligned Offset Block (~60% width) */}
            <motion.div
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.6, delay: 0.14, ease: EASE_EDITORIAL }}
              className="lg:ml-auto lg:w-[60%] flex flex-col gap-7 mb-20 lg:mb-24"
            >
              <p className="font-editorial text-[20px] lg:text-[23px] text-[#3F3F3E] leading-[1.5]">
                Manage GST invoices, search company documents, and get source-cited answers from your operational data — without switching between disconnected tools.
              </p>
              <div className="flex flex-wrap items-center gap-4">
                <button
                  onClick={onGetStarted}
                  className="inline-flex items-center gap-3 bg-[#0A0A0A] text-[#FFFFFF] px-7 py-3.5 text-[12px] font-medium uppercase tracking-[0.14em] hover:bg-[#1C1C1B] transition-colors cursor-pointer"
                >
                  <span>{needsSetup ? 'Initialize Workspace' : 'Get Started'}</span>
                  <ArrowRight className="h-4 w-4 text-[#CCFF00]" />
                </button>
                <a
                  href="#scene-inversion"
                  className="inline-flex items-center gap-2 border border-[#0A0A0A] text-[#0A0A0A] px-7 py-3.5 text-[12px] font-medium uppercase tracking-[0.14em] hover:bg-[#F5F5F5] transition-colors"
                >
                  Explore Story
                </a>
              </div>
            </motion.div>

            {/* Interactive Product Demonstration Frame */}
            <motion.div
              style={{ y: heroFrameY, scale: heroFrameScale }}
              className="border border-[#0A0A0A] bg-[#FFFFFF] overflow-hidden"
            >
              <div className="px-6 py-4 bg-[#FAFAFA] border-b border-[#E5E5E5] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3 text-[11px] font-medium uppercase tracking-[0.14em] text-[#525252]">
                  <span className="text-[#0A0A0A]">NEXUS AI</span>
                  <span>·</span>
                  <span>Interactive Sample Workspace</span>
                </div>

                <div role="tablist" aria-label="Product preview modes" className="flex flex-wrap items-center gap-2">
                  {[
                    { id: 'invoices' as const, label: '01 — Invoices' },
                    { id: 'knowledge' as const, label: '02 — Knowledge' },
                    { id: 'assistant' as const, label: '03 — Ask Nexus' },
                  ].map((m) => {
                    const active = heroMode === m.id;
                    return (
                      <button
                        key={m.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        onClick={() => setHeroMode(m.id)}
                        className={`px-3.5 py-1.5 text-[11px] font-medium uppercase tracking-[0.12em] transition-colors cursor-pointer ${
                          active
                            ? 'bg-[#0A0A0A] text-[#FFFFFF]'
                            : 'bg-[#FFFFFF] border border-[#D4D4D4] text-[#525252] hover:border-[#0A0A0A]'
                        }`}
                      >
                        {m.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <AnimatePresence mode="wait">
                {heroMode === 'invoices' && (
                  <motion.div
                    key="h-inv"
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                    className="p-6 lg:p-10 grid grid-cols-1 lg:grid-cols-12 gap-8 items-start"
                  >
                    <div className="lg:col-span-7 flex flex-col gap-6">
                      <div className="flex flex-wrap items-start justify-between gap-4 pb-5 border-b border-[#E5E5E5]">
                        <div>
                          <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252] block mb-1">Invoice #INV-0417</span>
                          <h2 className="font-display font-medium text-[22px] text-[#0A0A0A]">Apex Logistics Pvt Ltd</h2>
                          <span className="text-xs text-[#525252] tabular-nums">GSTIN 27AABCA9182K1Z5 · Maharashtra (27)</span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <span className="inline-flex items-center rounded-full bg-[#FFFFFF] border border-[#15803D]/40 text-[#15803D] px-3 py-1 text-xs font-medium">
                            GSTIN Verified
                          </span>
                          <span className="inline-flex items-center rounded-full bg-[#FFFFFF] border border-[#B45309]/40 text-[#B45309] px-3 py-1 text-xs font-medium">
                            Pending Approval
                          </span>
                        </div>
                      </div>
                      <div className="grid grid-cols-3 gap-6">
                        <div>
                          <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">Taxable amount</span>
                          <span className="font-display font-medium text-[22px] text-[#0A0A0A] tabular-nums">₹96,780.00</span>
                        </div>
                        <div>
                          <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">IGST (18%)</span>
                          <span className="font-display font-medium text-[22px] text-[#0A0A0A] tabular-nums">₹17,420.00</span>
                        </div>
                        <div>
                          <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">Invoice total</span>
                          <span className="font-display font-medium text-[22px] text-[#0A0A0A] tabular-nums">₹1,14,200.00</span>
                        </div>
                      </div>
                    </div>
                    <div className="lg:col-span-5 bg-[#FAFAFA] border border-[#E5E5E5] p-6 flex flex-col gap-3">
                      <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252]">Automated Checks</span>
                      <div className="divide-y divide-[#E5E5E5] text-xs">
                        <div className="py-2.5 flex justify-between"><span>Supplier GSTIN checksum</span><span className="text-[#15803D] font-medium">Passed</span></div>
                        <div className="py-2.5 flex justify-between"><span>HSN 996511 rate (18%)</span><span className="text-[#15803D] font-medium">Matched</span></div>
                        <div className="py-2.5 flex justify-between"><span>Approval status</span><span className="text-[#B45309] font-medium">Awaiting Manager</span></div>
                      </div>
                    </div>
                  </motion.div>
                )}

                {heroMode === 'knowledge' && (
                  <motion.div
                    key="h-kg"
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                    className="p-6 lg:p-10 grid grid-cols-1 lg:grid-cols-12 gap-8 items-start"
                  >
                    <div className="lg:col-span-4 flex flex-col gap-3">
                      <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252]">Collections</span>
                      <div className="border border-[#0A0A0A] bg-[#FAFAFA] px-4 py-2.5 flex justify-between text-xs font-medium"><span>Vendor Contracts</span><span className="tabular-nums text-[#525252]">14 docs</span></div>
                      <div className="border border-[#E5E5E5] px-4 py-2.5 flex justify-between text-xs text-[#525252]"><span>GST Compliance SOP</span><span className="tabular-nums">11 docs</span></div>
                      <div className="border border-[#E5E5E5] px-4 py-2.5 flex justify-between text-xs text-[#525252]"><span>Procurement Guidelines</span><span className="tabular-nums">9 docs</span></div>
                    </div>
                    <div className="lg:col-span-8 flex flex-col gap-4">
                      <div className="border border-[#E5E5E5] bg-[#FAFAFA] px-4 py-2.5 text-xs text-[#0A0A0A] flex items-center gap-2">
                        <Search className="h-4 w-4 text-[#525252]" />
                        <span>Search results for &quot;freight cap &amp; approval threshold&quot;</span>
                      </div>
                      <div className="border border-[#E5E5E5] p-5 flex flex-col gap-2">
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-medium text-[#4338CA]">Vendor_Policy_v3.pdf · §2.4</span>
                          <span className="text-[#525252]">Related: Approval_Limits.xlsx</span>
                        </div>
                        <p className="font-editorial text-sm text-[#0A0A0A]">
                          “Single-shipment freight invoices up to ₹1,25,000 require Manager sign-off when matched to an active GSTIN.”
                        </p>
                      </div>
                    </div>
                  </motion.div>
                )}

                {heroMode === 'assistant' && (
                  <motion.div
                    key="h-ai"
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.22, ease: EASE_EDITORIAL }}
                    className="p-6 lg:p-10 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center"
                  >
                    <div className="lg:col-span-7 flex flex-col gap-4">
                      <div className="self-end bg-[#0A0A0A] text-[#FFFFFF] px-4 py-2.5 text-xs">
                        Does INV-0417 comply with our freight policy?
                      </div>
                      <div className="border border-[#E5E5E5] bg-[#FAFAFA] p-5 flex flex-col gap-3">
                        <p className="font-editorial text-sm text-[#0A0A0A] leading-relaxed">
                          Yes. Apex Logistics invoice <span className="font-medium">#INV-0417</span> (<span className="tabular-nums font-medium">₹1,14,200</span>) is within your ₹1,25,000 freight cap and carries a verified GSTIN.
                        </p>
                        <div className="flex flex-wrap gap-2 text-xs">
                          <span className="bg-[#FFFFFF] border border-[#E5E5E5] px-2.5 py-1 text-[#525252]">Citation: INV-0417</span>
                          <span className="bg-[#FFFFFF] border border-[#E5E5E5] px-2.5 py-1 text-[#525252]">Citation: Vendor_Policy_v3.pdf, p. 4</span>
                        </div>
                      </div>
                    </div>
                    <div className="lg:col-span-5 border border-[#E5E5E5] bg-[#FAFAFA] p-6 flex flex-col gap-3">
                      <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252]">Referenced Invoice</span>
                      <span className="font-display font-medium text-base text-[#0A0A0A]">Apex Logistics · #INV-0417</span>
                      <span className="text-xs text-[#525252] tabular-nums">₹1,14,200 · GSTIN 27AABCA9182K1Z5</span>
                      <a href="#assistant" className="text-[11px] font-medium uppercase tracking-[0.12em] text-[#0A0A0A] underline underline-offset-4 pt-1">
                        Try interactive assistant below →
                      </a>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          </div>
        </section>

        {/* 2. SIGNATURE DARK INVERSION SCENE + DRAGGABLE CARDS */}
        <motion.section
          ref={inversionRef}
          id="scene-inversion"
          style={{ backgroundColor: invBg, color: invText }}
          className="relative lg:min-h-[185vh] border-b border-[#E5E5E5]"
        >
          <div className="lg:sticky lg:top-0 lg:min-h-screen max-w-7xl mx-auto px-6 lg:px-8 py-20 lg:py-24 flex flex-col justify-between gap-10">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00] bg-[#0A0A0A] px-3 py-1">
                02 / Unified Architecture
              </span>
              <div className="flex items-center gap-3">
                <span className="text-[11px] uppercase tracking-[0.14em] opacity-75 hidden sm:inline">
                  Drag or dismiss cards to reveal statement
                </span>
                <button
                  type="button"
                  onClick={() => setDismissedCards([])}
                  className="border border-current px-3 py-1.5 text-[11px] font-medium uppercase tracking-[0.12em] hover:opacity-80 transition-opacity cursor-pointer"
                >
                  Reset Cards
                </button>
              </div>
            </div>

            {/* Pinned Serif Statement + 3 Tilted Draggable Cards */}
            <div className="relative py-8 lg:py-16 flex flex-col lg:flex-row items-center justify-center gap-8">
              <h2 className="font-editorial font-normal text-[clamp(2rem,4.6vw,4.25rem)] leading-[1.12] tracking-[-0.02em] text-center max-w-4xl mx-auto select-none">
                Three disconnected sources, brought into <span className="italic">one unified</span> workspace.
              </h2>

              <div className="lg:absolute lg:inset-0 grid grid-cols-1 md:grid-cols-3 gap-6 items-center pointer-events-none">
                <AnimatePresence>
                  {/* Card 01: Invoices */}
                  {!dismissedCards.includes(0) && (
                    <motion.article
                      key="sig-card-0"
                      drag
                      dragSnapToOrigin
                      dragElastic={0.22}
                      whileDrag={{ scale: 1.03, cursor: 'grabbing' }}
                      initial={{ rotate: -2, opacity: 1 }}
                      exit={{ opacity: 0, scale: 0.85, transition: { duration: 0.2 } }}
                      onDragEnd={(_, info) => {
                        if (
                          Math.hypot(info.offset.x, info.offset.y) > 130 ||
                          Math.hypot(info.velocity.x, info.velocity.y) > 450
                        ) {
                          setDismissedCards((p) => [...p, 0]);
                        }
                      }}
                      className="pointer-events-auto cursor-grab bg-[#1C1C1B] text-[#FFFFFF] border border-[#FFFFFF]/20 p-6 flex flex-col gap-4 shadow-2xl"
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-[#FFFFFF]/15 pb-3">
                        <span className="text-[11px] font-medium uppercase tracking-[0.14em] text-[#CCFF00]">01 · Invoices</span>
                        <button
                          type="button"
                          onClick={() => setDismissedCards((p) => [...p, 0])}
                          aria-label="Dismiss Invoices card"
                          className="w-7 h-7 border border-[#FFFFFF]/25 text-[#FFFFFF] hover:bg-[#CCFF00] hover:text-[#0A0A0A] hover:border-[#CCFF00] inline-flex items-center justify-center text-xs transition-colors cursor-pointer"
                        >
                          ×
                        </button>
                      </div>
                      <div>
                        <span className="text-[11px] text-[#A3A3A3] block">Vanguard Precision Ltd</span>
                        <span className="font-display font-medium text-2xl tabular-nums">₹99,120.00</span>
                      </div>
                      <div className="bg-[#141414] border border-[#FFFFFF]/10 p-3 text-xs flex flex-col gap-1.5">
                        <div className="flex justify-between"><span className="text-[#A3A3A3]">GSTIN</span><span className="tabular-nums">29AABCV3910M1Z4</span></div>
                        <div className="flex justify-between"><span className="text-[#A3A3A3]">CGST + SGST</span><span className="text-[#4ADE80] font-medium">18% Matched</span></div>
                      </div>
                    </motion.article>
                  )}

                  {/* Card 02: Knowledge */}
                  {!dismissedCards.includes(1) && (
                    <motion.article
                      key="sig-card-1"
                      drag
                      dragSnapToOrigin
                      dragElastic={0.22}
                      whileDrag={{ scale: 1.03, cursor: 'grabbing' }}
                      initial={{ rotate: 1.5, opacity: 1 }}
                      exit={{ opacity: 0, scale: 0.85, transition: { duration: 0.2 } }}
                      onDragEnd={(_, info) => {
                        if (
                          Math.hypot(info.offset.x, info.offset.y) > 130 ||
                          Math.hypot(info.velocity.x, info.velocity.y) > 450
                        ) {
                          setDismissedCards((p) => [...p, 1]);
                        }
                      }}
                      className="pointer-events-auto cursor-grab bg-[#1C1C1B] text-[#FFFFFF] border border-[#FFFFFF]/20 p-6 flex flex-col gap-4 shadow-2xl"
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-[#FFFFFF]/15 pb-3">
                        <span className="text-[11px] font-medium uppercase tracking-[0.14em] text-[#CCFF00]">02 · Knowledge</span>
                        <button
                          type="button"
                          onClick={() => setDismissedCards((p) => [...p, 1])}
                          aria-label="Dismiss Knowledge card"
                          className="w-7 h-7 border border-[#FFFFFF]/25 text-[#FFFFFF] hover:bg-[#CCFF00] hover:text-[#0A0A0A] hover:border-[#CCFF00] inline-flex items-center justify-center text-xs transition-colors cursor-pointer"
                        >
                          ×
                        </button>
                      </div>
                      <div>
                        <span className="text-[11px] text-[#A3A3A3] block">Vendor_Policy_v3.pdf · §2.4</span>
                        <p className="font-editorial text-sm leading-relaxed mt-1">
                          “Single-shipment freight up to ₹1,25,000 requires Manager approval.”
                        </p>
                      </div>
                      <div className="bg-[#141414] border border-[#FFFFFF]/10 p-3 text-xs flex justify-between">
                        <span className="text-[#A3A3A3]">Collection</span>
                        <span>Vendor Contracts (14)</span>
                      </div>
                    </motion.article>
                  )}

                  {/* Card 03: Unified AI */}
                  {!dismissedCards.includes(2) && (
                    <motion.article
                      key="sig-card-2"
                      drag
                      dragSnapToOrigin
                      dragElastic={0.22}
                      whileDrag={{ scale: 1.03, cursor: 'grabbing' }}
                      initial={{ rotate: -1.5, opacity: 1 }}
                      exit={{ opacity: 0, scale: 0.85, transition: { duration: 0.2 } }}
                      onDragEnd={(_, info) => {
                        if (
                          Math.hypot(info.offset.x, info.offset.y) > 130 ||
                          Math.hypot(info.velocity.x, info.velocity.y) > 450
                        ) {
                          setDismissedCards((p) => [...p, 2]);
                        }
                      }}
                      className="pointer-events-auto cursor-grab bg-[#1C1C1B] text-[#FFFFFF] border border-[#FFFFFF]/20 p-6 flex flex-col gap-4 shadow-2xl"
                    >
                      <div className="flex items-center justify-between gap-2 border-b border-[#FFFFFF]/15 pb-3">
                        <span className="text-[11px] font-medium uppercase tracking-[0.14em] text-[#CCFF00]">03 · Unified AI</span>
                        <button
                          type="button"
                          onClick={() => setDismissedCards((p) => [...p, 2])}
                          aria-label="Dismiss Unified AI card"
                          className="w-7 h-7 border border-[#FFFFFF]/25 text-[#FFFFFF] hover:bg-[#CCFF00] hover:text-[#0A0A0A] hover:border-[#CCFF00] inline-flex items-center justify-center text-xs transition-colors cursor-pointer"
                        >
                          ×
                        </button>
                      </div>
                      <div>
                        <span className="text-[11px] text-[#A3A3A3] block">Verified Answer + Action</span>
                        <p className="text-xs leading-relaxed mt-1 text-[#D4D4D4]">
                          Cross-references SQL ledger totals with cited policy clauses before proposing any approval.
                        </p>
                      </div>
                      <div className="bg-[#141414] border border-[#FFFFFF]/10 p-3 text-xs flex justify-between">
                        <span className="text-[#A3A3A3]">Confirmation</span>
                        <span className="text-[#CCFF00]">Human-gated</span>
                      </div>
                    </motion.article>
                  )}
                </AnimatePresence>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 border-t border-current/15 pt-5 text-[11px] uppercase tracking-[0.14em] opacity-75">
              <span>SQLite Financial Ledger + Scoped Vector Retrieval</span>
              <span>01 + 02 + 03</span>
            </div>
          </div>
        </motion.section>

        {/* 3. INVOICE INTELLIGENCE (6 Centered Scroll Stages + Pinned Preview) */}
        <section id="invoices" className="bg-[#FFFFFF] text-[#0A0A0A] border-b border-[#E5E5E5]">
          <div className="max-w-7xl mx-auto px-6 lg:px-8 py-24 grid grid-cols-1 lg:grid-cols-12 gap-12 items-start">
            <div className="lg:col-span-5 flex flex-col gap-5">
              <div className="flex flex-col gap-3 mb-2">
                <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#525252]">03 / Invoice Intelligence</span>
                <h2 className="font-display font-normal text-[clamp(2rem,3.6vw,3rem)] leading-[1.08] tracking-[-0.025em]">
                  Every invoice, checked against the numbers that matter.
                </h2>
                <p className="font-editorial text-base text-[#525252]">
                  From PDF arrival to deterministic GST arithmetic and approval routing.
                </p>
              </div>

              <div className="flex flex-col gap-3">
                {INVOICE_STAGES.map((stage, idx) => {
                  const active = invStage === stage.id;
                  return (
                    <button
                      key={stage.id}
                      ref={(el) => {
                        invStageRefs.current[idx] = el;
                      }}
                      data-inv-index={stage.id}
                      type="button"
                      onClick={() => {
                        invManualLockRef.current = true;
                        setInvStage(stage.id);
                      }}
                      className={`relative text-left border p-4 transition-colors duration-200 cursor-pointer ${
                        active
                          ? 'border-[#0A0A0A] bg-[#FAFAFA]'
                          : 'border-[#E5E5E5] bg-[#FFFFFF] opacity-75 hover:opacity-100 hover:border-[#0A0A0A]'
                      }`}
                    >
                      {active && (
                        <motion.span
                          layoutId="inv-stage-indicator"
                          transition={{ type: 'spring', stiffness: 420, damping: 36 }}
                          className="absolute left-0 top-0 bottom-0 w-[3px] bg-[#0A0A0A]"
                        />
                      )}
                      <span className={`text-[11px] uppercase tracking-[0.12em] block mb-0.5 ${active ? 'text-[#4338CA] font-medium' : 'text-[#525252]'}`}>
                        {stage.tag}
                      </span>
                      <span className="font-display font-medium text-sm block mb-0.5">{stage.title}</span>
                      <span className="text-xs text-[#525252]">{stage.desc}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="lg:col-span-7 lg:sticky lg:top-24 border border-[#0A0A0A] bg-[#FFFFFF] p-6 lg:p-8 flex flex-col gap-5">
              <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-[#E5E5E5]">
                <div>
                  <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252] block">Vanguard Precision.pdf</span>
                  <h3 className="font-display font-medium text-xl">Invoice #INV-0421 · 19 Nov 2026</h3>
                </div>
                <span className="inline-flex items-center rounded-full bg-[#FAFAFA] border border-[#0A0A0A] px-3 py-1 text-xs font-medium">
                  {activeInvStage.badge}
                </span>
              </div>

              <div className={`border p-4 transition-colors ${activeInvStage.highlight === 'vendor' ? 'border-[#0A0A0A] bg-[#FAFAFA]' : 'border-[#E5E5E5]'}`}>
                <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252] mb-1">Vendor &amp; Invoice Details</span>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-display font-medium text-sm">Vanguard Precision Ltd</span>
                  <span className="text-xs text-[#525252] tabular-nums">Place of supply: Karnataka (29)</span>
                </div>
              </div>

              <div className={`border p-4 flex flex-col gap-2.5 transition-colors ${activeInvStage.highlight === 'lines' ? 'border-[#0A0A0A] bg-[#FAFAFA]' : 'border-[#E5E5E5]'}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] uppercase tracking-[0.1em] text-[#525252]">GSTIN &amp; Line Items</span>
                  <span className="text-xs font-medium tabular-nums">GSTIN 29AABCV3910M1Z4</span>
                </div>
                <div className="divide-y divide-[#E5E5E5] text-xs">
                  <div className="py-1.5 flex justify-between gap-4">
                    <span className="text-[#525252]">CNC Spindle Collet Set (HSN 8466 · Qty 4)</span>
                    <span className="tabular-nums font-medium">₹56,000</span>
                  </div>
                  <div className="py-1.5 flex justify-between gap-4">
                    <span className="text-[#525252]">Precision Calibration Service (SAC 9987 · 1 lot)</span>
                    <span className="tabular-nums font-medium">₹28,000</span>
                  </div>
                </div>
              </div>

              <div className={`grid grid-cols-3 gap-4 border p-4 transition-colors ${activeInvStage.highlight === 'totals' ? 'border-[#0A0A0A] bg-[#FAFAFA]' : 'border-[#E5E5E5]'}`}>
                <div>
                  <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">Taxable base</span>
                  <span className="font-display font-medium text-base tabular-nums">₹84,000</span>
                </div>
                <div>
                  <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">CGST + SGST (18%)</span>
                  <span className="font-display font-medium text-base tabular-nums">₹15,120</span>
                </div>
                <div>
                  <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252]">Invoice total</span>
                  <span className="font-display font-medium text-base tabular-nums">₹99,120</span>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className={`border p-4 transition-colors ${activeInvStage.highlight === 'validation' ? 'border-[#15803D] bg-[#FAFAFA]' : 'border-[#E5E5E5]'}`}>
                  <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252] mb-1">Python Validation</span>
                  <span className="text-xs font-medium text-[#15803D]">Checksum + CGST/SGST arithmetic passed</span>
                </div>
                <div className={`border p-4 transition-colors ${activeInvStage.highlight === 'approval' ? 'border-[#B45309] bg-[#FAFAFA]' : 'border-[#E5E5E5]'}`}>
                  <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252] mb-1">Approval Routing</span>
                  <span className="text-xs font-medium text-[#B45309]">Queued for Manager sign-off (&gt; ₹50,000)</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 4. KNOWLEDGE GRAPH */}
        <motion.section
          id="knowledge"
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.18 }}
          transition={{ duration: 0.55, ease: EASE_EDITORIAL }}
          className="bg-[#FFFFFF] text-[#0A0A0A] border-b border-[#E5E5E5]"
        >
          <div className="max-w-7xl mx-auto px-6 lg:px-8 py-24">
            <div className="max-w-3xl mb-12 flex flex-col gap-3">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#525252]">04 / Knowledge Intelligence</span>
              <h2 className="font-display font-normal text-[clamp(2rem,3.6vw,3rem)] leading-[1.08] tracking-[-0.025em]">
                Find the information hidden inside your business documents.
              </h2>
              <p className="font-editorial text-base text-[#525252]">
                Explore connected policies, contracts, and SOPs — every passage stays linked to its source page.
              </p>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
              <div className="lg:col-span-7 border border-[#E5E5E5] bg-[#FAFAFA] p-6 lg:p-8 flex flex-col gap-6">
                <div className="flex items-center justify-between">
                  <span className="font-display font-medium text-base">Connected Documents</span>
                  <span className="text-[11px] uppercase tracking-[0.12em] text-[#525252]">5 linked sources</span>
                </div>

                <div className="hidden sm:block relative">
                  <svg viewBox="0 0 600 280" className="w-full h-auto" role="img" aria-label="Interactive document relationship graph">
                    {[
                      { x1: 150, y1: 70, x2: 450, y2: 70, active: kgNode === 'vendor-policy' || kgNode === 'approval-limits' },
                      { x1: 150, y1: 70, x2: 300, y2: 145, active: kgNode === 'vendor-policy' || kgNode === 'procurement' },
                      { x1: 150, y1: 215, x2: 300, y2: 145, active: kgNode === 'gst-sop' || kgNode === 'procurement' },
                      { x1: 450, y1: 70, x2: 450, y2: 215, active: kgNode === 'approval-limits' || kgNode === 'finance-handbook' },
                      { x1: 300, y1: 145, x2: 450, y2: 215, active: kgNode === 'procurement' || kgNode === 'finance-handbook' },
                      { x1: 150, y1: 215, x2: 450, y2: 215, active: kgNode === 'gst-sop' || kgNode === 'finance-handbook' },
                    ].map((edge, idx) => (
                      <motion.line
                        key={idx}
                        initial={{ pathLength: 0 }}
                        whileInView={{ pathLength: 1 }}
                        viewport={{ once: true }}
                        transition={{ duration: 0.7, delay: idx * 0.06, ease: EASE_EDITORIAL }}
                        x1={edge.x1}
                        y1={edge.y1}
                        x2={edge.x2}
                        y2={edge.y2}
                        stroke={edge.active ? '#4338CA' : '#D4D4D4'}
                        strokeWidth={edge.active ? '2' : '1.5'}
                      />
                    ))}
                  </svg>

                  {[
                    { id: 'vendor-policy' as const, label: 'Vendor Policy', style: { left: '5%', top: '14%' } },
                    { id: 'approval-limits' as const, label: 'Approval Limits', style: { left: '62%', top: '14%' } },
                    { id: 'procurement' as const, label: 'Procurement Guidelines', style: { left: '34%', top: '43%' } },
                    { id: 'gst-sop' as const, label: 'GST Compliance SOP', style: { left: '4%', top: '68%' } },
                    { id: 'finance-handbook' as const, label: 'Internal Finance Handbook', style: { left: '57%', top: '68%' } },
                  ].map((node) => {
                    const active = kgNode === node.id;
                    return (
                      <button
                        key={node.id}
                        type="button"
                        onClick={() => setKgNode(node.id)}
                        style={node.style}
                        className={`absolute px-3.5 py-2 text-xs font-medium transition-all cursor-pointer ${
                          active
                            ? 'bg-[#0A0A0A] text-[#FFFFFF]'
                            : 'bg-[#FFFFFF] border border-[#0A0A0A] text-[#0A0A0A] hover:bg-[#FAFAFA]'
                        }`}
                      >
                        {node.label}
                      </button>
                    );
                  })}
                </div>

                <div className="sm:hidden flex flex-col gap-2">
                  {KG_ORDER.map((id) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setKgNode(id)}
                      className={`text-left px-4 py-2.5 text-xs font-medium cursor-pointer ${
                        kgNode === id ? 'bg-[#0A0A0A] text-[#FFFFFF]' : 'bg-[#FFFFFF] border border-[#E5E5E5]'
                      }`}
                    >
                      {KG_NODES[id].title}
                    </button>
                  ))}
                </div>
              </div>

              <AnimatePresence mode="wait">
                <motion.div
                  key={kgNode}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
                  className="lg:col-span-5 border border-[#0A0A0A] bg-[#FFFFFF] p-6 lg:p-8 flex flex-col gap-5"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-[#4338CA]">{activeKg.collection}</span>
                    <span className="text-[#525252]">{activeKg.citation}</span>
                  </div>
                  <h3 className="font-display font-medium text-xl">{activeKg.title}</h3>
                  <div className="bg-[#FAFAFA] border border-[#E5E5E5] p-4">
                    <span className="block text-[11px] uppercase tracking-[0.1em] text-[#525252] mb-1.5">Extracted Source Passage</span>
                    <p className="font-editorial text-sm sm:text-base leading-relaxed">{activeKg.passage}</p>
                  </div>
                  <div className="text-xs flex flex-col gap-2 pt-2 border-t border-[#E5E5E5]">
                    <div>
                      <span className="text-[#525252]">Related documents: </span>
                      <span className="font-medium">{activeKg.related}</span>
                    </div>
                    <div>
                      <span className="text-[#525252]">AI answer link: </span>
                      <span className="text-[#4338CA]">{activeKg.aiLink}</span>
                    </div>
                  </div>
                </motion.div>
              </AnimatePresence>
            </div>
          </div>
        </motion.section>

        {/* 5. UNIFIED AI ASSISTANT */}
        <motion.section
          id="assistant"
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.18 }}
          transition={{ duration: 0.55, ease: EASE_EDITORIAL }}
          className="bg-[#FFFFFF] text-[#0A0A0A] border-b border-[#E5E5E5]"
        >
          <div className="max-w-7xl mx-auto px-6 lg:px-8 py-24 grid grid-cols-1 lg:grid-cols-12 gap-12 items-start">
            <div className="lg:col-span-5 flex flex-col gap-6">
              <div className="flex flex-col gap-3">
                <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#525252]">05 / Unified AI Assistant</span>
                <h2 className="font-display font-normal text-[clamp(2rem,3.6vw,3rem)] leading-[1.08] tracking-[-0.025em]">
                  Ask your business a question. Get an answer you can verify.
                </h2>
                <p className="font-editorial text-base text-[#525252]">
                  Select any sample question to see grounded SQL calculations, document citations, and confirmation gates.
                </p>
              </div>

              <div className="flex flex-col gap-2" role="group" aria-label="Sample assistant questions">
                {[
                  { id: 'stationery' as const, label: 'How much did we spend on stationery in November?' },
                  { id: 'vanguard' as const, label: 'Find invoices from Vanguard Precision.' },
                  { id: 'procurement' as const, label: 'Summarise our procurement policy.' },
                  { id: 'pending' as const, label: 'Which invoices need approval?' },
                  { id: 'approve14' as const, label: 'Approve invoice #14 (Confirmation gate)', warn: true },
                ].map((q) => {
                  const active = aiQuery === q.id;
                  return (
                    <button
                      key={q.id}
                      type="button"
                      onClick={() => {
                        setAiQuery(q.id);
                        setSimConfirmState('idle');
                      }}
                      className={`text-left px-4 py-2.5 text-xs font-medium transition-colors cursor-pointer ${
                        active
                          ? 'bg-[#0A0A0A] text-[#FFFFFF]'
                          : q.warn
                            ? 'border border-[#B45309]/40 text-[#B45309] hover:border-[#B45309]'
                            : 'border border-[#E5E5E5] text-[#525252] hover:border-[#0A0A0A] hover:text-[#0A0A0A]'
                      }`}
                    >
                      {q.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <AnimatePresence mode="wait">
              <motion.div
                key={aiQuery}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.2, ease: EASE_EDITORIAL }}
                className="lg:col-span-7 border border-[#0A0A0A] bg-[#FFFFFF] p-6 lg:p-8 flex flex-col gap-6"
              >
                <div className="flex items-center justify-between text-[11px] uppercase tracking-[0.12em] text-[#525252] border-b border-[#E5E5E5] pb-4">
                  <span>Unified Gemini Assistant</span>
                  <span className="text-[#4338CA] font-medium">Grounded Response</span>
                </div>

                <div className="flex justify-end">
                  <div className="bg-[#0A0A0A] text-[#FFFFFF] px-5 py-3 text-sm">
                    {activeAi.question}
                  </div>
                </div>

                <div className="border-t border-[#E5E5E5] pt-6 flex flex-col gap-4">
                  <p className="font-editorial text-lg leading-relaxed">{activeAi.answer}</p>
                  <p className="text-xs sm:text-sm text-[#525252]">{activeAi.sub}</p>

                  <div>
                    <button
                      type="button"
                      onClick={() => setShowCitations((s) => !s)}
                      className="inline-flex items-center gap-2 text-xs font-medium text-[#4338CA] hover:underline cursor-pointer"
                    >
                      <CheckCircle2 className="h-4 w-4" />
                      <span>
                        {showCitations ? 'Hide' : 'Show'} source citations ({activeAi.citations.length})
                      </span>
                    </button>
                    {showCitations && (
                      <div className="mt-3 bg-[#FAFAFA] border border-[#E5E5E5] p-4 divide-y divide-[#E5E5E5] text-xs">
                        {activeAi.citations.map((c) => (
                          <div key={c.label} className="py-2 flex justify-between">
                            <span>{c.label}</span>
                            <span className="tabular-nums font-medium">{c.value}</span>
                          </div>
                        ))}
                        <div className="pt-2 text-[#4338CA]">{activeAi.docCite}</div>
                      </div>
                    )}
                  </div>

                  {activeAi.showConfirm && (
                    <div className="bg-[#FAFAFA] border border-[#0A0A0A] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                      <div>
                        <span className="text-[11px] uppercase tracking-[0.12em] text-[#B45309] font-medium block mb-1">
                          Confirmation Gate
                        </span>
                        <h3 className="font-display font-medium text-base">Please confirm: approve invoice #14?</h3>
                        <span className="text-xs text-[#525252] tabular-nums">
                          Apex Logistics · ₹48,200 · GSTIN 27AABCA9182K1Z5 verified
                        </span>
                      </div>
                      {simConfirmState === 'idle' ? (
                        <div className="flex items-center gap-3 shrink-0">
                          <button
                            type="button"
                            onClick={() => setSimConfirmState('confirmed')}
                            className="bg-[#0A0A0A] text-[#FFFFFF] px-4 py-2 text-[11px] uppercase tracking-[0.12em] hover:bg-[#1C1C1B] cursor-pointer"
                          >
                            Confirm (Demo)
                          </button>
                          <button
                            type="button"
                            onClick={() => setSimConfirmState('dismissed')}
                            className="border border-[#0A0A0A] text-[#0A0A0A] px-4 py-2 text-[11px] uppercase tracking-[0.12em] hover:bg-[#F5F5F5] cursor-pointer"
                          >
                            Dismiss
                          </button>
                        </div>
                      ) : (
                        <div
                          className={`text-xs font-medium ${
                            simConfirmState === 'confirmed' ? 'text-[#15803D]' : 'text-[#525252]'
                          }`}
                        >
                          {simConfirmState === 'confirmed'
                            ? 'Confirmed — updates the ledger & audit log.'
                            : 'Dismissed — no changes made.'}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </motion.div>
            </AnimatePresence>
          </div>
        </motion.section>

        {/* 6. CAPABILITIES & GOVERNANCE (Full-Bleed Charcoal #1C1C1B, 4-Col Hairline Table, #CCFF00 Labels) */}
        <section id="security" className="bg-[#1C1C1B] text-[#FFFFFF] border-b border-[#FFFFFF]/15">
          <div className="max-w-7xl mx-auto px-6 lg:px-8 py-24 flex flex-col gap-20">
            {/* Part A: 3-Engine Architecture Strip */}
            <div className="flex flex-col gap-10">
              <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6 border-b border-[#FFFFFF]/15 pb-8">
                <div className="max-w-2xl flex flex-col gap-3">
                  <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">
                    06 / System Architecture
                  </span>
                  <h2 className="font-display font-normal text-[clamp(2rem,3.6vw,3rem)] leading-[1.08] tracking-[-0.025em]">
                    Three engines, working as one system.
                  </h2>
                </div>
                <p className="font-editorial text-base text-[#D4D4D4] max-w-md">
                  Deterministic GST accounting, workspace-scoped document retrieval, and tool-calling reasoning without guesswork.
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 border-b border-[#FFFFFF]/15 divide-y md:divide-y-0 md:divide-x divide-[#FFFFFF]/15">
                {[
                  {
                    num: '01 · Invoice Intelligence',
                    title: 'Deterministic ledger',
                    desc: 'SQLite ledger with GSTIN checksums, HSN validation, and exact CGST/SGST/IGST arithmetic.',
                  },
                  {
                    num: '02 · Business Knowledge',
                    title: 'Scoped vector retrieval',
                    desc: 'ChromaDB collections indexed by section and page so every retrieved clause keeps its exact citation.',
                  },
                  {
                    num: '03 · Unified AI Reasoning',
                    title: 'Human-confirmed actions',
                    desc: 'Gemini queries both engines together and pauses for explicit confirmation before approving any invoice.',
                  },
                ].map((eng, i) => (
                  <div
                    key={eng.num}
                    className={`py-6 flex flex-col gap-3 ${
                      i === 0 ? 'md:pr-8' : i === 1 ? 'md:px-8' : 'md:pl-8'
                    }`}
                  >
                    <span className="text-[11px] uppercase tracking-[0.14em] text-[#CCFF00]">{eng.num}</span>
                    <h3 className="font-display font-medium text-xl text-[#FFFFFF]">{eng.title}</h3>
                    <p className="text-xs sm:text-sm text-[#D4D4D4] leading-relaxed">{eng.desc}</p>
                  </div>
                ))}
              </div>
            </div>

            {/* Part B: 4-Column Editorial Governance Table */}
            <div className="flex flex-col gap-8">
              <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4">
                <div className="flex flex-col gap-2">
                  <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">
                    07 / Governance &amp; Control
                  </span>
                  <h2 className="font-display font-normal text-[clamp(1.75rem,3vw,2.5rem)] leading-[1.1] tracking-[-0.02em]">
                    Built for operational accountability.
                  </h2>
                </div>
                <span className="text-[11px] uppercase tracking-[0.14em] text-[#A3A3A3]">
                  Workspace-level safeguards
                </span>
              </div>

              <div className="border-t border-[#FFFFFF]/20 divide-y divide-[#FFFFFF]/15">
                <div className="hidden lg:grid lg:grid-cols-12 gap-6 py-3 text-[11px] font-medium uppercase tracking-[0.14em] text-[#CCFF00]">
                  <div className="col-span-3">Safeguard</div>
                  <div className="col-span-5">Operational Guarantee</div>
                  <div className="col-span-3">System Enforcement</div>
                  <div className="col-span-1 text-right">Scope</div>
                </div>

                {GOVERNANCE_ROWS.map((row) => (
                  <div
                    key={row.safeguard}
                    className="group grid grid-cols-1 lg:grid-cols-12 gap-3 lg:gap-6 py-6 items-start hover:bg-[#141414] transition-colors px-2 -mx-2"
                  >
                    <div className="lg:col-span-3 font-display font-medium text-base text-[#FFFFFF]">
                      {row.safeguard}
                    </div>
                    <div className="lg:col-span-5 text-xs sm:text-sm text-[#D4D4D4] leading-relaxed">
                      {row.guarantee}
                    </div>
                    <div className="lg:col-span-3 text-xs sm:text-sm text-[#A3A3A3]">{row.enforcement}</div>
                    <div className="lg:col-span-1 flex lg:justify-end">
                      <ArrowUpRight className="h-4 w-4 text-[#FFFFFF] group-hover:text-[#CCFF00] group-hover:translate-x-0.5 group-hover:-translate-y-0.5 transition-all" />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* 7. CLOSING STATEMENT */}
        <motion.section
          id="scene-finale"
          initial={{ opacity: 0, y: 18 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.25 }}
          transition={{ duration: 0.55, ease: EASE_EDITORIAL }}
          className="bg-[#FFFFFF] text-[#0A0A0A] py-28 lg:py-36"
        >
          <div className="max-w-5xl mx-auto px-6 lg:px-8 flex flex-col items-start gap-8">
            <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#525252]">
              08 / Ready When You Are
            </span>
            <h2 className="font-display font-normal text-[clamp(2.5rem,5.5vw,4.75rem)] leading-[1.03] tracking-[-0.03em]">
              Your invoices, your documents, and your intelligence.{' '}
              <span className="font-editorial italic text-[#525252]">One connected workspace.</span>
            </h2>
            <div className="flex flex-wrap items-center gap-4 pt-2">
              <button
                onClick={onGetStarted}
                className="inline-flex items-center gap-3 bg-[#0A0A0A] text-[#FFFFFF] px-7 py-4 text-[12px] font-medium uppercase tracking-[0.14em] hover:bg-[#1C1C1B] transition-colors cursor-pointer"
              >
                <span>{needsSetup ? 'Initialize Workspace' : 'Enter NEXUS AI'}</span>
                <ArrowRight className="h-4 w-4 text-[#CCFF00]" />
              </button>
              <a
                href="#hero-scene"
                className="inline-flex items-center gap-2 border border-[#0A0A0A] text-[#0A0A0A] px-7 py-4 text-[12px] font-medium uppercase tracking-[0.14em] hover:bg-[#F5F5F5] transition-colors"
              >
                Back to top
              </a>
            </div>
          </div>
        </motion.section>
      </main>

      {/* 8. OVERSIZED CHARCOAL FOOTER (#141414, #CCFF00 Labels, Circular CTA, Edge-to-Edge Wordmark) */}
      <footer className="bg-[#141414] text-[#FFFFFF] border-t border-[#FFFFFF]/15 overflow-hidden">
        <div className="max-w-7xl mx-auto px-6 lg:px-8 pt-20 pb-10 flex flex-col gap-16">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-10 items-start">
            <div className="lg:col-span-3 flex flex-col gap-3">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">Navigation</span>
              <nav aria-label="Footer Navigation" className="flex flex-col gap-2 text-xs text-[#D4D4D4]">
                <a href="#hero-scene" className="hover:text-[#CCFF00] transition-colors">Overview</a>
                <a href="#scene-inversion" className="hover:text-[#CCFF00] transition-colors">Synthesis</a>
                <a href="#invoices" className="hover:text-[#CCFF00] transition-colors">Invoices</a>
                <a href="#knowledge" className="hover:text-[#CCFF00] transition-colors">Knowledge</a>
                <a href="#assistant" className="hover:text-[#CCFF00] transition-colors">Assistant</a>
                <a href="#security" className="hover:text-[#CCFF00] transition-colors">Governance</a>
              </nav>
            </div>

            <div className="lg:col-span-3 flex flex-col gap-3">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">Contact</span>
              <div className="flex flex-col gap-2 text-xs text-[#D4D4D4]">
                <a href="mailto:hello@nexusai.work" className="hover:text-[#CCFF00] transition-colors">hello@nexusai.work</a>
                <span>Mumbai · Bengaluru</span>
              </div>
            </div>

            <div className="lg:col-span-3 flex flex-col gap-3">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">Access</span>
              <div className="flex flex-col gap-2 text-xs text-[#D4D4D4]">
                <button onClick={onSignIn} className="text-left hover:text-[#CCFF00] transition-colors cursor-pointer">
                  Sign In
                </button>
                <button onClick={onGetStarted} className="text-left hover:text-[#CCFF00] transition-colors cursor-pointer">
                  Create Workspace
                </button>
                <a href="#security" className="hover:text-[#CCFF00] transition-colors">Privacy &amp; Terms</a>
              </div>
            </div>

            <div className="lg:col-span-3 flex flex-col sm:items-end gap-3">
              <span className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#CCFF00]">Start Workspace</span>
              <button
                onClick={onGetStarted}
                aria-label="Start NEXUS AI workspace"
                className="w-24 h-24 rounded-full bg-[#CCFF00] text-[#0A0A0A] inline-flex flex-col items-center justify-center text-[11px] font-semibold uppercase tracking-[0.12em] hover:scale-105 hover:-rotate-6 transition-transform duration-300 cursor-pointer"
              >
                <span>Launch</span>
                <ArrowUpRight className="h-4 w-4 mt-0.5" />
              </button>
            </div>
          </div>

          {/* Enormous Stretching Wordmark */}
          <div className="border-t border-[#FFFFFF]/15 pt-8 flex flex-col gap-4">
            <div
              className="font-display font-medium text-[clamp(3.75rem,17.5vw,15rem)] leading-[0.86] tracking-[-0.04em] text-[#FFFFFF] select-none"
              aria-hidden="true"
            >
              NEXUS AI
            </div>
            <div className="flex flex-wrap items-center justify-between gap-4 text-[11px] uppercase tracking-[0.14em] text-[#A3A3A3] pt-2">
              <span>© 2026 NEXUS AI</span>
              <span>Unified Invoice &amp; Knowledge Workspace</span>
            </div>
          </div>
        </div>
      </footer>

      {/* Mobile Navigation Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 md:hidden flex justify-end">
          <div className="absolute inset-0 bg-[#0A0A0A]/40" onClick={() => setMobileMenuOpen(false)} />
          <div className="relative z-10 w-full max-w-xs h-full bg-[#FFFFFF] border-l border-[#0A0A0A] text-[#0A0A0A] p-8 flex flex-col">
            <div className="flex items-center justify-between mb-8 pb-4 border-b border-[#E5E5E5]">
              <span className="font-display font-medium text-sm uppercase tracking-[0.12em]">NEXUS AI</span>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                aria-label="Close navigation menu"
                className="w-9 h-9 border border-[#E5E5E5] hover:border-[#0A0A0A] inline-flex items-center justify-center cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <nav className="flex flex-col gap-4 font-display text-xl">
              {NAV_CHAPTERS.map((link) => (
                <a
                  key={link.href}
                  href={link.href}
                  onClick={() => setMobileMenuOpen(false)}
                  className="py-1 hover:underline"
                >
                  {link.label}
                </a>
              ))}
              {!needsSetup && (
                <button
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onSignIn();
                  }}
                  className="mt-2 border border-[#0A0A0A] text-[#0A0A0A] px-5 py-3 text-center text-xs uppercase tracking-[0.14em] cursor-pointer"
                >
                  Sign In
                </button>
              )}
              <button
                onClick={() => {
                  setMobileMenuOpen(false);
                  onGetStarted();
                }}
                className="bg-[#0A0A0A] text-[#FFFFFF] px-5 py-3 text-center text-xs uppercase tracking-[0.14em] cursor-pointer"
              >
                Get Started
              </button>
            </nav>
          </div>
        </div>
      )}
    </div>
  );
}
