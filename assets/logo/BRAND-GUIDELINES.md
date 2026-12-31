# 🦅 CekRego — Brand & Logo Guidelines

## 1. The Mark: Falcon
The **CekRego** mark is a bold emerald **falcon head in profile** facing right, with the eye and beak line cut as negative space. It stands for high-speed on-chain radar (DexScreener & Pump.fun) and sharp contract-security scanning (RugCheck & GoPlus). This mark replaced the previous shield identity on 2026-12-31.

- **Master artwork (as uploaded):** `cekrego-falcon.svg` (vector, single-colour `#14F195`, `fill-rule="evenodd"`), `cekrego-falcon-transparent.png` (`1536×1536` transparent), `cekrego-falcon-dark.png` (`1536×1536` on dark background).
- **Small-Size Cut:** `cekrego-symbol-small.svg` is the same falcon scaled up for `16px–24px` favicons.

---

## 2. Colour Palette

| Role | Name | HEX | RGB | Usage |
| :--- | :--- | :--- | :--- | :--- |
| **Primary Accent** | **Electric Solana Emerald** | `#14F195` | `20, 241, 149` | Falcon body & positive momentum indicator |
| **Secondary Accent** | **Cyber Radar Cyan** | `#00D4FF` | `0, 212, 255` | Secondary accent bar, radar rings, links |
| **Primary Background** | **Deep Obsidian** | `#0B0F17` | `11, 15, 23` | App icon tile, Telegram avatar background, dark banners |
| **Light Text / Wordmark** | **Crisp Slate White** | `#F8FAFC` | `248, 250, 252` | Wordmark on dark backgrounds |
| **Dark Ink (Mono)** | **Obsidian Ink** | `#111111` | `17, 17, 17` | One-colour light-mode print/embroidery |

---

## 3. File Inventory (`assets/logo/`)

### Master Files
- `cekrego-falcon.svg`, `cekrego-falcon-transparent.png`, `cekrego-falcon-dark.png` — Master falcon artwork as uploaded.
- `cekrego-telegram-avatar.png` (`1024×1024`) — **Ready to upload to `@BotFather` (`/setuserpic`)** with full-bleed `#0B0F17` background and circular crop guide ring.
- `cekrego-symbol-on-tile.svg` / `.png` (`1024×1024`) — Rounded-square iOS/macOS/Web3 app icon.
- `cekrego-symbol-color.svg` / `.png` (`1024×1024`) — Transparent-background emerald falcon; this is the file the bot cards and chart watermark load (`bot/services/brand_card.py`).
- `cekrego-banner-dark.svg` / `.png` (`1920×560` PNG) — Hero banner used at the top of `README.md`.
- `cekrego-lockup-horizontal.svg` & `cekrego-lockup-on-dark.svg` — Horizontal wordmark lockups.
- `cekrego-lockup-stacked.svg` — Vertical stacked lockup.
- `cekrego-symbol-small.svg` — Small-size cut (`16px–24px`).

### Production Variants (`assets/logo/variants/`)
- `cekrego-symbol-black.svg`, `cekrego-symbol-white.svg`, `cekrego-symbol-mono-14f195.svg`
- `cekrego-lockup-horizontal-black.svg`, `cekrego-lockup-horizontal-white.svg`, `cekrego-lockup-horizontal-mono-14f195.svg` (+ `1200px` PNG renders)
- Web & App Icon Pack: `favicon.ico`, `favicon.svg`, `favicon-16.png`, `favicon-32.png`, `favicon-48.png`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, `maskable-512.png`, `site.webmanifest`, `head-snippet.html`.

---

## 4. Clear Space & Minimum Size
- **Clear Space:** Maintain at least `12.5%` of the mark's width as clear space on all sides.
- **Minimum Size:**
  - Standard symbol: `24px` height.
  - Small-size cut (`cekrego-symbol-small.svg`): `16px` height.
