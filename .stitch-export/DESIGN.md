---
name: "NEXUS AI — Editorial Workspace"
description: "Light-first, editorial business workspace inspired by Four Stripes, Brunello Cucinelli, The BrAIn, Loiter Airways, and False Saint. Warm alabaster surfaces, refined neo-grotesque and serif typography, generous whitespace, and effortless clarity."
---

# NEXUS AI — Design System

## Overview

**NEXUS AI** is a calm, editorial, light-first business workspace that unifies GST invoice intelligence, knowledge management, and a Gemini-powered AI assistant. Inspired by contemporary digital design studios and spatial archives, it replaces cluttered dark command centers with warm alabaster paper surfaces, generous negative space, crisp typographic hierarchy, and purposeful micro-interactions.

- **Brand Personality:** Calm, intelligent, editorial, effortless.
- **Theme Polarity:** Light-first (`:root` Warm Alabaster `#F8F7F4` ground, `#FCFBF8` elevated paper, `#141414` charcoal ink). Dark mode is omitted in favor of a singular, cohesive light editorial identity with selective high-contrast charcoal panels where dramatic emphasis is needed (such as authentication split framing).

## Colors

- **Background (`bg`):** `#F8F7F4` (Warm Alabaster)
- **Subtle Background (`bg-subtle`):** `#F1EFEA` (Soft Stone)
- **Surface (`surface`):** `#FCFBF8` (Gallery Paper)
- **Elevated Surface (`surface-elevated`):** `#FFFFFF` (Crisp White)
- **Primary Ink / CTA (`primary`):** `#141414` (`on-primary`: `#FAF9F6`)
- **Secondary Text (`text-secondary`):** `#52514E`
- **Muted Text (`text-muted`):** `#6F6E69`
- **Hairline Borders (`outline` / `outline-strong`):** `#E5E3DC` / `#CECBC2`
- **Editorial Accents & Semantic Statuses:**
  - **Signal / Amber (`signal`):** `#B45309` (`on-signal`: `#FFFFFF`) — Pending review, Loiter-inspired progress rings
  - **Crimson (`crimson`):** `#BE123C` (`on-crimson`: `#FFFFFF`) — False Saint-inspired high-contrast accent, rejections, alerts
  - **Emerald (`emerald`):** `#15803D` (`on-emerald`: `#FFFFFF`) — Verified, approved, indexed
  - **Indigo (`iris`):** `#4338CA` (`on-iris`: `#FFFFFF`) — AI assistant, semantic RAG citations

```yaml
colors:
  light:
    bg: "#F8F7F4"
    bg-subtle: "#F1EFEA"
    surface: "#FCFBF8"
    on-surface: "#141414"
    surface-elevated: "#FFFFFF"
    on-surface-elevated: "#141414"
    primary: "#141414"
    on-primary: "#FAF9F6"
    text-secondary: "#52514E"
    text-muted: "#6F6E69"
    outline: "#E5E3DC"
    outline-strong: "#CECBC2"
    signal: "#B45309"
    on-signal: "#FFFFFF"
    crimson: "#BE123C"
    on-crimson: "#FFFFFF"
    emerald: "#15803D"
    on-emerald: "#FFFFFF"
    iris: "#4338CA"
    on-iris: "#FFFFFF"
    amber: "#B45309"
    on-amber: "#FFFFFF"
    rose: "#BE123C"
    on-rose: "#FFFFFF"
```

## Typography

- **Display & UI (`font-display` / `font-headline`):** `Plus Jakarta Sans`, sans-serif — clean, contemporary neo-grotesque with tight negative tracking (`-0.03em`) for headlines and effortless legibility for navigation and controls.
- **Editorial Serif (`font-serif`):** `Source Serif 4`, serif — used selectively for key editorial statements, assistant summaries, and quote callouts to bring warmth and authority.
- **Body (`font-body`):** `Plus Jakarta Sans`, sans-serif — comfortable `15px` default with `1.6` line-height.

```yaml
typography:
  display-xl:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 48px
    fontWeight: 600
    lineHeight: 54px
    letterSpacing: -0.03em
  display-xl-mobile:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 32px
    fontWeight: 600
    lineHeight: 38px
    letterSpacing: -0.02em
  display-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 36px
    fontWeight: 600
    lineHeight: 42px
    letterSpacing: -0.03em
  display-lg-mobile:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 34px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 26px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-md:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.015em
  title-md:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.01em
  editorial-lg:
    fontFamily: "Source Serif 4"
    fontSize: 22px
    fontWeight: 400
    lineHeight: 32px
    letterSpacing: -0.01em
  body-md:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Plus Jakarta Sans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.02em
```

## Layout & Spacing

- **Generous Negative Space:** Max-width `1320px` centered editorial canvas with `32px` (`gutter-xl`) to `48px` (`section`) breathing room.
- **Simple Top Navigation:** Compact horizontal top bar with brand mark, 6 primary destinations, search, and a slide-over menu drawer for secondary administration routes—avoiding heavy multi-level sidebars.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 32px
```

## Elevation & Depth

- **Tonal Paper Hierarchy:** Soft shifts between `#F8F7F4` (canvas), `#FCFBF8` (surface), and `#FFFFFF` (elevated interactive panels) paired with subtle `1px` warm stone borders (`#E5E3DC`) and ultra-soft ambient shadows (`0 12px 32px -12px rgba(20, 20, 20, 0.08)`) for modals and drawers.

## Shapes

- **Refined Architectural Radius:** Subtle `4px` (`sm`) to `8px` (`md`) corners on interactive controls and containers, with `9999px` (`full`) reserved for compact pill badges and navigation pills. Avoids both harsh `0px` brutalism and bubbly `24px` cards.

```yaml
rounded:
  none: 0px
  sm: 4px
  DEFAULT: 6px
  md: 8px
  lg: 12px
  full: 9999px
```

## Motion & Micro-interaction

- Smooth, unhurried Framer Motion-inspired easing (`cubic-bezier(0.22, 1, 0.36, 1)`) for drawer slides, citation expansions, and subtle hover lifts (`translateY(-1px)`).

```yaml
motion:
  state-change:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  surface-enter:
    duration: 280ms
    delay: 0ms
    timingFunction: cubic-bezier(0.22, 1, 0.36, 1)
  surface-exit:
    duration: 180ms
    delay: 0ms
    timingFunction: cubic-bezier(0.4, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone:** Warm, clear, human, and confident. Sentence case everywhere—no all-caps technical jargon or terminal codes.
- **Clarity:** Present financial figures with `tabular-nums` (`₹48,92,410`), clear dates, and plain-English status labels (`Verified`, `Pending review`, `Needs attention`).

## Components

- [Button](components/button.html) — `button-primary`, `button-signal`, `button-secondary`, `button-ghost`, `button-danger`, `button-icon`, `button-with-icon`
- [Badge](components/badge.html) — `badge-success`, `badge-warning`, `badge-error`, `badge-status`, `badge-numeric`, `badge-dot`
- [Table](components/table.html) — `table-standard`, `table-selectable`
- [Modal](components/modal.html) — `modal-standard`
- [Typography](components/typography.html) — `typography-display`, `typography-body`, `typography-label`
