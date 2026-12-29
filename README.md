<div align="center">
  <img src="assets/logo/cekrego-banner-dark.svg" alt="CekRego Crypto Bot" width="100%"/>
</div>

# 🦅 CekRego Crypto Bot

![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)
![Aiogram](https://img.shields.io/badge/Aiogram-3.x-2CA5E0?logo=telegram&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

**CekRego Crypto Bot** adalah bot Telegram *all-in-one* berbasis `aiogram 3.x` untuk analisis pasar kripto real-time, konversi harga multi-mata uang, pemindaian token DEX on-chain (**DexScreener**), audit keamanan kontrak pintar (**RugCheck.xyz** & **GoPlus Security**), radar kelulusan **Pump.fun ➔ Raydium**, *liquidation stream* **Binance Futures**, serta analisis teknikal & fundamental berbantuan AI (**gateway OpenAI-compatible seperti OpenRouter/Hollow / Google Gemini**).

**🚀 Coba langsung:** [Bot Telegram](https://CekRegoCrypt_Bot.t.me) · [Channel](https://cekrego.t.me) · [Grup Diskusi](https://cekrego_id.t.me)

---

## ✨ Fitur Utama

### 🛡️ 1. On-Chain DEX Radar & RugCheck Security Scanner
- **DexScreener Real-Time Card (`/dex` & Auto-Detect Contract Address)**:
  - Otomatis mendeteksi **Contract Address (Solana & EVM)** yang di-*paste* langsung di grup atau *private chat* tanpa perlu mengetik command.
  - Menampilkan harga real-time, *Market Cap*, *FDV*, *Liquidity*, perubahan harga (`5m`, `1h`, `6h`, `24h`), volume & rasio transaksi *Buy/Sell*, serta *Smart Risk Warnings*.
  - Tombol cepat ke **DexScreener**, **Photon**, **BullX**, **Uniswap**, **PancakeSwap**, serta *chain/pair switcher*.
- **Smart Contract & RugCheck Scanner (`/rug`, `/rugcheck`, `/scan`, `/audit`)**:
  - **Solana (`RugCheck.xyz`)**: Menampilkan *Normalized Risk Score* (`0–100`), status *Mint Authority* & *Freeze Authority*, *Mutable Metadata*, persentase *LP Locked/Burned*, deteksi *Insider Networks*, *Creator Balance*, serta distribusi **Top 10 Holders (Non-LP)** dan **Top 5 Wallets** (otomatis memfilter pool AMM/Raydium/Locker).
  - **EVM (`GoPlus Security`)**: Mendukung Ethereum, BSC, Base, Arbitrum, Polygon, Optimism, Avalanche, Blast, dan Fantom. Mengecek *Honeypot*, *Open Source Verification*, *Buy/Sell Tax*, *Ownership Renounced*, *Mintable/Proxy*, dan **Top 10 Holders (Non-LP)**.

### 🎓 2. Pump.fun ➔ Raydium Graduation Radar
- Memantau *stream* WebSocket `pumpportal.fun` secara real-time 24/7.
- Setiap kali koin meme baru lulus (*graduated*) dari *bonding curve* Pump.fun ke Raydium, bot otomatis memindai data pasar + **RugCheck Audit** dan mempublikasikan kartu sinyal ke channel target (`ALPHA_CHANNEL`) serta menyimpannya untuk diakses via `/graduated` (`/alpha`).

### 🧠 3. AI Market Intelligence & Quant Signals
- **AI Technical + Fundamental Signal (`/ai <coin>`)**: Untuk koin yang punya pasangan USDT-perp di OKX, *setup* `LONG / SHORT / WAIT` beserta *Entry*, *Take Profit*, dan *Stop Loss* dihitung mesin day-trade yang sama dengan pipeline `/scan` (opening-range breakout 5m dari candle publik OKX, tanpa API key user); AI memberi konteks, sentimen, *Risk Score*, dan *Confidence* dari indikator teknikal (`RSI`/`EMA`/`MACD`/`Stochastic`/`Bollinger Bands`/`ATR`), Fear & Greed + sentimen komunitas, multi-timeframe 15m/1H/4H dari candle publik OKX, funding/open-interest/long-short, skor confluence deterministik (poin long vs short dihitung kode sebelum LLM menarasikannya; level AI juga divalidasi geometri entry/SL/TP + RRR minimum 1.2), reasoning bertahap terstruktur (struktur pasar → confluence → risiko → verdict), dan berita marketfeed yang diperingkat per koin (relevansi simbol/nama + recency, tanpa API key baru; generik jadi konteks makro). Mesin belum memberi setup valid → `WAIT` dengan alasan mesin; koin tidak ada di OKX → fallback analisa AI penuh.
- **Live Quant Signals (`/signals` / `/x70`)**: Menampilkan sinyal kuantitatif langsung dari `signals.x70.ai` beserta analisis *Whale Flow* dan *Orderbook Imbalance*.
- **Grounded AI Research (`/news`, `/thesis`, `/calendar`, `/ask`)**:
  - `/news <coin>`: Ringkasan berita terbaru beserta sentimen *Bullish/Bearish*.
  - `/thesis <coin>`: Bull case, bear case, katalis, dan *key metrics* koin.
  - `/calendar [days]`: Kalender agenda makro & kripto mendatang dalam zona waktu `UTC` dan `WIB (UTC+7)`.
  - `/ask <pertanyaan>`: Tanya jawab interaktif seputar kripto/makro dengan dukungan *multi-turn reply thread*.

### 💹 4. Market Data, Konversi & Utilitas Cepat
- **Cek Harga & Konversi Instan (`/p`, `1 btc`, `50rb idr sol`, `100 usd idr`)**: Mendukung ratusan mata uang fiat dan ribuan aset kripto via CoinGecko + Open ER-API.
- **Candlestick / Price Chart (`/c <coin> [1|7|30]`)**: Merender grafik harga visual langsung di Telegram, dengan watermark transparan logo Radar Falcon Shield di panel harga dan lockup kecil CEKREGO di pojok chart.
- **Binance Futures Liquidation Stream (`/liq [coin]`)**: Memantau likuidasi posisi *Long* & *Short* secara real-time via WebSocket Binance Futures.
- **Market Listing Explorer (`/market <coin>`)**: Melihat daftar bursa CEX dan DEX tempat suatu koin diperdagangkan beserta volumenya.
- **Trending & Top Movers (`/trend`, `/gnr`, `/lsr`)**: Memantau koin paling *trending*, *Top Gainers*, dan *Top Losers* 24 jam terakhir.
- **Kalkulator Aman & Konverter Waktu (`/calc`, `100*25/4`, `20:00 UTC`)**: Evaluasi ekspresi matematika aman berbasis AST dan konversi jam `UTC` ke `WIB` otomatis.

---

## 📂 Struktur Proyek

```text
├── main.py                 # Entrypoint utama bot, background workers & scheduler
├── config.py               # Konfigurasi environment variables (.env)
├── requirements.txt        # Daftar dependensi Python
├── .env.example            # Template konfigurasi environment
└── bot/
    ├── database/           # SQLite async layer (aiosqlite)
    │   ├── db.py           # Inisialisasi skema tabel & migrasi
    │   └── models.py       # Query helper (subscribers, analytics, market_feed)
    ├── handlers/           # Aiogram 3.x message & callback routers
    │   ├── market_handlers.py  # Harga, konversi, chart, /dex, /rug, /graduated
    │   ├── ai_handlers.py      # /ai, /ask, /signals (/x70)
    │   ├── news_handlers.py    # /liq, /news, /thesis, /calendar
    │   ├── utility_handlers.py # Kalkulator AST & konversi waktu UTC->WIB
    │   └── admin_handlers.py   # Inline mode & analytics admin
    ├── services/           # Integrasi API eksternal & background scanners
    │   ├── coingecko.py        # CoinGecko API + caching & chart generator
    │   ├── dexscreener.py      # DexScreener API client
    │   ├── rugcheck.py         # RugCheck.xyz (Solana) & GoPlus Security (EVM)
    │   ├── pump_scanner.py     # PumpPortal WebSocket graduation scanner
    │   ├── binance_ws.py       # Binance Futures forceOrder WebSocket collector
    │   ├── gemini_ai.py        # AI gateway & Google Gemini AI engine
    │   ├── x70_signals.py      # signals.x70.ai quant signals client
    │   ├── telethon_feed.py    # Optional Telethon marketfeed collector
    │   └── http_session.py     # Shared aiohttp ClientSession pool
    └── utils/              # Formatter teks, parser angka, rate limiter, indikator TA
```

---

## 🚀 Cara Instalasi & Menjalankan Bot

### 1. Clone Repository
```bash
git clone https://github.com/nialthony/cekrego-crypto-bot.git
cd cekrego-crypto-bot
```

### 2. Buat Virtual Environment & Install Dependensi
```bash
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Konfigurasi File `.env`
Salin `.env.example` menjadi `.env` lalu isi token dan API key milikmu:
```bash
cp .env.example .env
```

Minimal variabel yang wajib diisi di `.env`:
- `TELEGRAM_API_TOKEN`: Token bot dari [@BotFather](https://t.me/BotFather)
- `ADMIN_USER_ID`: ID Telegram numerik kamu
- `COINGECKO_API_KEY`: API key dari [CoinGecko Developer Dashboard](https://www.coingecko.com/en/developers/dashboard)
- `AI_API_KEY` (atau `GEMINI_API_KEY`): Untuk fitur AI (`/ai`, `/ask`, `/news`, `/thesis`, `/calendar`); `AI_BASE_URL` menentukan endpoint gateway-nya (default OpenRouter, bisa diganti gateway OpenAI-compatible lain), `AI_MODEL` modelnya. Nama lama `OPENROUTER_*` masih dibaca sebagai fallback
- `AI_REASONING_EFFORT` (opsional): `low|medium|high|xhigh|max` — dikirim sebagai `reasoning_effort` hanya pada analisa `/ai` dan hanya bila diset, untuk gateway OpenAI-compatible yang mendukungnya; provider yang menolak parameternya otomatis di-retry tanpanya

*(Fitur `/dex`, `/rug`, auto-detect Contract Address, `/graduated`, dan `/liq` menggunakan API publik gratis dari DexScreener, RugCheck.xyz, GoPlus Security, PumpPortal, dan Binance tanpa perlu API key berbayar).*

### 4. Jalankan Bot
```bash
python main.py
```

---

## 📋 Daftar Perintah (Commands)

| Command | Deskripsi | Contoh |
| :--- | :--- | :--- |
| `/p <jumlah> <koin>` | Cek harga koin & konversi ke USD/IDR | `/p btc`, `/p 50 sol` |
| `/c <koin> [1\|7\|30]` | Buat grafik harga koin (1, 7, atau 30 hari) | `/c btc`, `/c sol 7` |
| `/dex <koin / CA>` | Pemindaian on-chain DexScreener + ringkasan RugCheck | `/dex bonk`, `/dex 0x6982...` |
| `/rug <CA / koin>` | Audit keamanan kontrak lengkap, LP lock & Top Holders | `/rug bonk`, `/rug DezXAZ...` |
| `Paste CA langsung` | Otomatis menampilkan kartu DEX + RugCheck | `DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263` |
| `/graduated` (`/alpha`) | Lihat token terbaru yang lulus dari Pump.fun ke Raydium | `/graduated` |
| `/ai <koin>` | Setup mesin ORB OKX + multi-TF, funding/OI, skor confluence, reasoning bertahap & berita per koin (Entry/TP/SL) | `/ai btc`, `/ai eth` |
| `/signals` (`/x70`) | Live quant signals & whale flow dari `signals.x70.ai` | `/signals`, `/signals sol` |
| `/liq [koin]` | Pantau likuidasi Binance Futures secara real-time | `/liq`, `/liq btc` |
| `/news <koin>` | Ringkasan berita terbaru & sentimen koin | `/news sol` |
| `/thesis <koin>` | Analisis *Bull/Bear thesis* & katalis koin | `/thesis eth` |
| `/calendar [hari]` | Jadwal event makro & kripto mendatang (`UTC` & `WIB`) | `/calendar`, `/calendar 14` |
| `/market <koin>` | Daftar CEX & DEX tempat koin diperdagangkan | `/market pepe` |
| `/trend` | Daftar koin paling trending di CoinGecko | `/trend` |
| `/gnr` / `/lsr` | Daftar Top Gainers & Top Losers 24 jam | `/gnr`, `/lsr` |
| `/ask <pertanyaan>` | Tanya AI seputar pasar kripto & makroekonomi | `/ask kenapa btc naik hari ini` |
| `/calc <ekspresi>` | Kalkulator matematika aman | `/calc 1250 * 16200` |
| `/daily on\|off` | Berlangganan laporan pasar harian otomatis berupa kartu gambar brand (07:00 & 23:00 WIB); `/daily preview` untuk lihat sekarang | `/daily on`, `/daily preview` |
| `/watch [koin]` | Watchlist per user + harga live (`/unwatch` untuk hapus) | `/watch sol`, `/watch` |
| `/alert <koin> > <harga>` | Price alert, dicek tiap menit lewat cache harga (`/alerts`, `/delalert <id>`) | `/alert sol > 200`, `/alert btc < 90000` |
| Inline mode | Ketik `@bot sol` di chat mana pun untuk kirim harga live + %24h (support jumlah, mis. `2.5 eth`) | `@cekrego_bot sol` |
| `/funding [koin]` | Funding rate, open interest & long/short ratio (OKX, fallback Binance) | `/funding`, `/funding sol` |
| `/heatmap` | Heatmap gambar 30 koin teratas, warna tile = perubahan 24 jam | `/heatmap` |
| `/compare <a> <b>` | Bandingkan harga, %24h, market cap, volume + harga flip market cap | `/compare sol eth` |
| `/adminstats` | Dashboard analitik penggunaan bot (khusus Admin) | `/adminstats` |

---

## 📄 Lisensi

Proyek ini dilisensikan di bawah **MIT License** — lihat file [LICENSE](LICENSE) untuk detail selengkapnya.


## 🎯 Day-Trading Pipeline (OKX Futures)

Port dari [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill), disambungkan ke **OKX USDT-Perpetual** via API v3.

```
/scan -> /plan -> /sim -> /trade -> /positions -> /journal
```

| Command | Fungsi |
| :-- | :-- |
| `/scan` | Scan ORB breakout (confirmed close) di seluruh USDT-perp likuid |
| `/plan <SYM> [short]` | Entry timer + exit plan (stop OR-mid/ATR, target 1R) |
| `/sim <SYM> [short]` | Time Machine: 10.000 replay Monte Carlo + historical replay |
| `/trade <SYM> <long\|short> [max_loss]` | Sizing otomatis + risk gate + konfirmasi 2-langkah |
| `/positions` | Posisi terbuka OKX |
| `/close <SYM>` | Market close posisi (reduce-only) |
| `/journal` | Statistik win rate, PnL, daily loss |

**Keamanan bertingkat:**
- Default **testnet** (`OKX_TESTNET=1`). Live butuh dua flag disengaja: `OKX_TESTNET=0` **dan** `TRADING_LIVE_ENABLED=1`.
- Order live **tidak pernah** terkirim tanpa risk gate PASS (`MAX_LOSS_PER_TRADE`, `DAILY_LOSS_LIMIT`, `MAX_TRADES_PER_DAY`, `MAX_LEVERAGE`, `MIN_REWARD_RISK`) **dan** tombol konfirmasi ✅ di Telegram.
- Bracket order: satu call dengan SL/TP attached (`stopLoss`/`takeProfit` native OKX).
- Semua trade tercatat di SQLite (`trades`) via modul journal.

**Bukan nasihat keuangan.** Futures + leverage = risiko likuidasi. Time Machine adalah simulasi dari riwayat, bukan prediksi. Mulai dari testnet dulu.

### 🤖 Full-auto mode

`AUTO_TRADING_ENABLED=1` menyalakan loop otomatis (tiap candle 5m close):

```
fresh ORB break → Time Machine gate (edge ≥ 8%, replay ≥ 3) → sizer ($9-tuned)
→ risk gate → set_leverage → bracket order (SL/TP native) → journal → notifikasi
```

Safety yang gak bisa dimatikan: satu entry per symbol/hari, max 1 posisi terbuka,
max hold 90 menit (auto-flat, hindari funding fee), daily halt otomatis, loop
kebal crash (error → lanjut tick berikutnya). Default risk: $0.50/trade,
daily stop $2 — disetel untuk modal kecil. `AUTO_SYMBOLS=SOLUSDT,ETHUSDT`
(BTC min qty 0.001 = ~$47 notional, gak muat di saldo kecil).

## 👥 Multi-User + Encrypted Vault

Bot dipake bareng di grup? Tiap user bisa trading pakai **API key OKX sendiri**:

| Command | Fungsi |
| :-- | :-- |
| `/setkeys` | Simpan API key OKX (cuma di DM; pesan langsung di-delete) |
| `/unlock` | Buka vault setelah bot restart (masukin passphrase OKX) |
| `/lock` | Tutup sesi — plaintext dibersihkan dari RAM |
| `/delkeys` | Hapus permanen keys dari vault |
| `/mykeys` | Lihat fingerprint + status unlock |

**Perintah trading di grup otomatis diarahkan ke chat pribadi** (deep-link
`t.me/<bot>?start=trade`) — API key gak pernah lewat grup.

### Kenapa pemilik bot gak bisa lihat key user?
- Key dienkripsi **AES-256-GCM**; kunci enkripsinya = `scrypt(passphrase OKX user,
  salt acak)`. Passphrase **tidak pernah disimpan** di disk — cuma di RAM selama
  sesi unlock.
- File DB (SQLite) cuma berisi salt + nonce + ciphertext. Dibuka pakai sqlite3
  pun, isinya hex gak karuan — tanpa passphrase user, gak ada yang bisa membaca,
  termasuk pemilik VPS.
- Bukti otomatis: `python -m unittest tests.test_vault` — 5 test yang gagal
  kalau ada plaintext bocor ke DB, log, atau tebakan passphrase berhasil.
- Batas jujur: key yang **sedang di-unlock** ada di RAM proses (kebutuhan
  signing). User wajib set permission **Trade-only + IP whitelist** di OKX
  supaya key bocor pun gak terpakai & gak bisa withdraw.

Run the proof: `python scripts/probe_okx.py` lalu lihat `tests/test_vault.py`.

## 🖼 Kartu Sinyal Gambar (Signal Cards)

Semua sinyal sekarang dikirim sebagai **kartu identitas CekRego** (gambar), bukan teks:

- `/ai <coin>` → kartu **AI MARKET SNIPER**: logo resmi Radar Falcon Shield,
  harga + 24h, band sinyal (LONG emerald / SHORT merah / WAIT cyan),
  entry/TP/SL, meter confidence & setup quality, grid bias/RSI/risk/RRR/tech,
  reasoning + news, timestamp UTC. Caption gambar membawa link sumber berita
  (tetap bisa diklik).
- `/signals` atau `/signals <COIN>` → kartu **X70 QUANT SIGNAL** (satu gambar
  per sinyal, max 2), memakai renderer dan identitas visual yang sama.
- Tombol **Share PnL** di `/panel` → kartu **TRADE JOURNAL** dengan total PnL,
  PnL hari ini, ring win-rate, statistik trade, dan recent trades, memakai
  identitas visual yang sama.
- Tombol Chart 1H/4H/1D dan Refresh AI tetap nempel di gambar.
- **Fallback otomatis ke format teks lama** kalau matplotlib error/absen.

Kartu memakai file logo resmi `assets/logo/cekrego-symbol-color.png` dan
palet brand dari `assets/logo/BRAND-GUIDELINES.md`: Electric Solana Emerald
`#14F195`, Cyber Radar Cyan `#00D4FF`, Deep Obsidian `#0B0F17`, dan Crisp
Slate White `#F8FAFC`. Watermark falcon-shield tipis, radar ring di header,
serta gradient emerald→cyan menjadi penanda identitasnya.
