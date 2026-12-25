# bot/handlers/ai_helpers.py
import time
import re
from bot.utils import escape_md, _safe_float, _fit_cell, _fmt_ago_short

ASK_THREAD_CACHE = {}
ASK_THREAD_MSG_INDEX = {}
ASK_THREAD_TTL = 7200  # detik
ASK_THREAD_MAX_TURNS = 16

def _cleanup_ask_thread_cache():
    now = time.time()
    expired_roots = [
        root_key for root_key, item in ASK_THREAD_CACHE.items()
        if now - float(item.get("updated", item.get("time", 0)) or 0) > ASK_THREAD_TTL
    ]
    if not expired_roots:
        return

    expired_set = set(expired_roots)
    for root_key in expired_roots:
        ASK_THREAD_CACHE.pop(root_key, None)

    stale_msg_keys = [k for k, v in ASK_THREAD_MSG_INDEX.items() if v in expired_set]
    for k in stale_msg_keys:
        ASK_THREAD_MSG_INDEX.pop(k, None)

def _ask_speaker_label(user):
    if not user:
        return "user"
    username = getattr(user, "username", None)
    if username:
        return f"@{username}"
    full_name = getattr(user, "full_name", None)
    if full_name:
        return str(full_name)
    return str(getattr(user, "id", "user"))

def _create_ask_thread(chat_id: int, bot_message_id: int, user, user_text: str, bot_text: str):
    _cleanup_ask_thread_cache()
    now = time.time()
    root_key = (int(chat_id), int(bot_message_id))
    history = []
    if user_text:
        history.append({"role": "user", "text": str(user_text), "speaker": _ask_speaker_label(user)})
    if bot_text:
        history.append({"role": "assistant", "text": str(bot_text), "speaker": "bot"})

    ASK_THREAD_CACHE[root_key] = {
        "time": now,
        "updated": now,
        "owner_user_id": getattr(user, "id", None),
        "history": history[-ASK_THREAD_MAX_TURNS:],
    }
    ASK_THREAD_MSG_INDEX[root_key] = root_key
    return root_key

def _get_ask_thread_by_reply(chat_id: int, replied_bot_message_id: int):
    _cleanup_ask_thread_cache()
    idx_key = (int(chat_id), int(replied_bot_message_id))
    root_key = ASK_THREAD_MSG_INDEX.get(idx_key)
    if not root_key:
        return None, None
    thread = ASK_THREAD_CACHE.get(root_key)
    return root_key, thread

def _append_ask_thread_turn(
    chat_id: int,
    replied_bot_message_id: int = None,
    new_bot_message_id: int = 0,
    user = None,
    user_text: str = "",
    bot_text: str = "",
    reply_to_id: int = None,
):
    target_reply_id = replied_bot_message_id if replied_bot_message_id is not None else reply_to_id
    root_key, thread = _get_ask_thread_by_reply(chat_id, target_reply_id)
    if not root_key or not thread:
        return False
    if user_text:
        thread["history"].append({"role": "user", "text": str(user_text), "speaker": _ask_speaker_label(user)})
    if bot_text:
        thread["history"].append({"role": "assistant", "text": str(bot_text), "speaker": "bot"})
    thread["history"] = thread["history"][-ASK_THREAD_MAX_TURNS:]
    thread["updated"] = time.time()
    ASK_THREAD_MSG_INDEX[(int(chat_id), int(new_bot_message_id))] = root_key
    return True

# --- Konversi markdown AI -> Telegram MarkdownV2 (/ask) -------------------
# Jawaban AI memakai markdown umum (heading, ---, *italic*, tabel, link),
# sedangkan Telegram hanya menerima MarkdownV2 dengan aturan escape ketat.
# Converter ini menerjemahkan struktur markdown-nya, bukan meng-escape
# mentah-mentah, supaya tidak tampil "### Judul" / "---" apa adanya.

_MD_SPECIALS = r"\_*[]()~`>#+-=|{}.!"


def _escape_md_text(text: str) -> str:
    """Escape semua karakter khusus MarkdownV2 di teks biasa."""
    return re.sub(f"([{re.escape(_MD_SPECIALS)}])", r"\\\1", str(text or ""))


def _escape_md_code(text: str) -> str:
    """Di dalam code/pre Telegram hanya backslash dan backtick yang di-escape."""
    return str(text or "").replace("\\", "\\\\").replace("`", "\\`")


def _escape_md_url(url: str) -> str:
    """Di dalam target link Telegram hanya backslash dan ) yang di-escape."""
    return str(url or "").replace("\\", "\\\\").replace(")", "\\)")


_INLINE_PATTERNS = [
    # (jenis, pola) — dicoba berurutan di setiap posisi, yang spesifik dulu.
    ("code", re.compile(r"(`{1,2})(.+?)\1", re.DOTALL)),
    ("link", re.compile(
        r"!?\[([^\]]+)\]\(\s*(<[^>\s]+>|[^\s)]+)(?:\s+\"[^\"]*\")?\s*\)")),
    ("autolink", re.compile(r"<(https?://[^>\s]+)>")),
    ("url", re.compile(r"https?://[^\s<>\[\]]+")),
    ("bold", re.compile(r"\*\*(.+?)\*\*", re.DOTALL)),
    ("bold", re.compile(r"__(.+?)__", re.DOTALL)),
    ("strike", re.compile(r"~~(.+?)~~", re.DOTALL)),
    ("italic", re.compile(r"\*(?!\*|\s)(.+?)(?<!\s|\*)\*(?!\*)", re.DOTALL)),
    ("italic", re.compile(r"(?<![A-Za-z0-9])_(?!_|\s)(.+?)(?<!\s|_)_(?![A-Za-z0-9_])", re.DOTALL)),
]


def _convert_inline_md(text: str) -> str:
    """Terjemahkan format inline markdown AI ke MarkdownV2 Telegram."""
    s = str(text or "")
    out = []
    i = 0
    while i < len(s):
        # Escape eksplisit dari AI (\*, \_, ...) -> tampil literal.
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] in _MD_SPECIALS:
            out.append(_escape_md_text(s[i + 1]))
            i += 2
            continue
        matched = False
        for kind, pattern in _INLINE_PATTERNS:
            m = pattern.match(s, i)
            if not m:
                continue
            if kind == "code":
                out.append(f"`{_escape_md_code(m.group(2))}`")
            elif kind == "link":
                label, url = m.group(1).strip(), m.group(2).strip().strip("<>")
                if url:
                    out.append(f"[{_convert_inline_md(label)}]({_escape_md_url(url)})")
                else:
                    out.append(_convert_inline_md(label))
            elif kind in ("autolink", "url"):
                url = m.group(1) if kind == "autolink" else m.group(0)
                # Tanda baca penutup kalimat bukan bagian URL.
                trail = ""
                while url and url[-1] in ".,!?;:":
                    trail = url[-1] + trail
                    url = url[:-1]
                while url.endswith(")") and url.count(")") > url.count("("):
                    trail = ")" + trail
                    url = url[:-1]
                out.append(f"[{_escape_md_text(url)}]({_escape_md_url(url)})")
                out.append(_escape_md_text(trail))
            elif kind == "bold":
                inner = m.group(1).strip()
                if inner:
                    out.append(f"*{_convert_inline_md(inner)}*")
            elif kind == "strike":
                inner = m.group(1).strip()
                if inner:
                    out.append(f"~{_convert_inline_md(inner)}~")
            elif kind == "italic":
                inner = m.group(1).strip()
                if inner:
                    out.append(f"_{_convert_inline_md(inner)}_")
            i = m.end()
            matched = True
            break
        if not matched:
            out.append(_escape_md_text(s[i]))
            i += 1
    return "".join(out)


def _split_table_row(line: str):
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def _is_table_separator(line: str) -> bool:
    stripped = line.strip()
    return bool(
        "|" in stripped
        and re.fullmatch(r"\|?[\s:|-]+\|?", stripped)
        and "---" in stripped
    )


def _render_table_md(rows) -> str:
    """Tabel markdown -> blok monospace sejajar (Telegram tidak punya tabel)."""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    col_w = [max(len(r[c]) for r in rows) for c in range(width)]
    body = "\n".join(
        " | ".join(cell.ljust(col_w[c]) for c, cell in enumerate(r)).rstrip()
        for r in rows
    )
    return f"```\n{_escape_md_code(body)}\n```"


def _convert_ai_markdown(raw_text: str) -> str:
    """Terjemahkan markdown blok AI (heading/hr/list/tabel/kode) ke MarkdownV2."""
    lines = str(raw_text or "").splitlines()
    lines_out = []
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            lines_out.append("")
            i += 1
            continue

        # Blok kode berpagar: pertahankan apa adanya.
        fence = re.match(r"^```([A-Za-z0-9_+-]*)\s*$", stripped)
        if fence:
            code_lines = []
            i += 1
            while i < len(lines) and not re.match(r"^```\s*$", lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            i += 1  # lewati pagar penutup (atau EOF)
            lang = fence.group(1)
            body = _escape_md_code("\n".join(code_lines))
            lines_out.append(f"```{lang}\n{body}\n```" if body else f"```{lang}\n```")
            continue

        # Tabel: baris pipa diikuti baris pemisah |---|.
        if "|" in stripped and i + 1 < len(lines) and _is_table_separator(lines[i + 1]):
            rows = [_split_table_row(stripped)]
            i += 2
            while i < len(lines) and "|" in lines[i].strip() and lines[i].strip():
                rows.append(_split_table_row(lines[i]))
                i += 1
            lines_out.append(_render_table_md(rows))
            continue

        # Heading -> baris bold tanpa tanda #.
        heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", stripped)
        if heading:
            lines_out.append(f"*{_convert_inline_md(heading.group(1).strip())}*")
            i += 1
            continue

        # Garis pemisah horizontal -> garis unicode (valid MarkdownV2).
        if re.fullmatch(r"([-*_])(?:\s*\1){2,}", stripped):
            lines_out.append("─" * 12)
            i += 1
            continue

        # Blockquote bawaan AI.
        quote = re.match(r"^>\s?(.*)$", stripped)
        if quote:
            inner = quote.group(1).strip()
            lines_out.append(f"> {_convert_inline_md(inner)}" if inner else ">")
            i += 1
            continue

        # Bullet dengan judul bold: perilaku lama (blockquote dua baris).
        m = re.match(r"^[\*\-\+]\s+\*\*(.+?)\*\*:\s*(.+)$", stripped)
        if m:
            title = _convert_inline_md(m.group(1).strip())
            body = _convert_inline_md(m.group(2).strip())
            lines_out.append(f"> *{title}*")
            if body:
                lines_out.append(f"> {body}")
            i += 1
            continue

        # Bullet biasa (termasuk checkbox) -> blockquote seperti perilaku lama.
        m2 = re.match(r"^[\*\-\+]\s+(.+)$", stripped)
        if m2:
            content = m2.group(1).strip()
            checkbox = re.match(r"^\[([ xX])\]\s+(.+)$", content)
            if checkbox:
                mark = "☑" if checkbox.group(1).lower() == "x" else "☐"
                content = f"{mark} {checkbox.group(2).strip()}"
                lines_out.append(f"> {mark} {_convert_inline_md(checkbox.group(2).strip())}")
            else:
                lines_out.append(f"> {_convert_inline_md(content)}")
            i += 1
            continue

        # List bernomor: titik harus di-escape di MarkdownV2.
        numbered = re.match(r"^(\d{1,3})[.)]\s+(.+)$", stripped)
        if numbered:
            lines_out.append(
                f"{numbered.group(1)}\\. {_convert_inline_md(numbered.group(2).strip())}")
            i += 1
            continue

        lines_out.append(_convert_inline_md(stripped))
        i += 1

    return "\n".join(lines_out).strip()


def _build_ask_response_markdown(response: dict):
    raw_text = str((response or {}).get("text") or "")
    sources = (response or {}).get("sources", []) or []
    final_answer = _convert_ai_markdown(raw_text)
    sources_text = ""
    if sources:
        sources_text = "\n\n>📚 *Sumber:*\n"
        seen_urls = set()
        count = 0
        for src in sources:
            url = (src or {}).get("url", "")
            if not url or url in seen_urls:
                continue
            title = _escape_md_text((src or {}).get("title", "Source"))
            sources_text += f"> • [{title}]({_escape_md_url(url)})\n"
            seen_urls.add(url)
            count += 1
            if count >= 3:
                break

    return f"{final_answer}{sources_text}"

def _calc_rrr(entry, tp, sl, action):
    try:
        e = float(entry)
        t = float(tp)
        s = float(sl)
        risk = abs(e - s)
        reward = abs(t - e)
        if risk <= 0:
            return None
        return reward / risk
    except:
        return None

def _infer_tech_action(tech: dict):
    """Verdict dari skor confluence deterministik (ai_reasoning).

    tech.summary sekarang benar-benar diproduksi get_market_analysis;
    threshold sama dengan score_confluence: pemimpin >=5, selisih >=3.
    """
    if not tech:
        return "WAIT", "L0/S0"
    summary = tech.get("summary", {}) or {}
    l_pts = int(summary.get("long_points", 0) or 0)
    s_pts = int(summary.get("short_points", 0) or 0)
    tag = f"L{l_pts}/S{s_pts}"
    if l_pts >= 5 and l_pts - s_pts >= 3:
        return "LONG", tag
    elif s_pts >= 5 and s_pts - l_pts >= 3:
        return "SHORT", tag
    return "WAIT", tag

def _build_fallback_trade_levels(price: float, action: str):
    if not price or price <= 0:
        return None, None, None
    if action == "LONG":
        return price, price * 1.05, price * 0.97
    elif action == "SHORT":
        return price, price * 0.95, price * 1.03
    return None, None, None

def _geometry_ok(action: str, entry, tp, sl) -> bool:
    try:
        e, t, s = float(entry), float(tp), float(sl)
    except (TypeError, ValueError):
        return False
    if e <= 0 or t <= 0 or s <= 0:
        return False
    if action == "LONG":
        return s < e < t
    if action == "SHORT":
        return t < e < s
    return False


def _force_wait(ai_json: dict, note: str) -> dict:
    ai_json.update({
        "action": "WAIT",
        "entry": "N/A", "stopLoss": "N/A", "takeProfit": "N/A",
        "rrr": "N/A", "position_risk_pct": "N/A",
        "risk_score": 0, "risk_label": "N/A",
    })
    reasoning = str(ai_json.get("reasoning") or "").strip()
    ai_json["reasoning"] = f"{note} {reasoning}".strip()
    return ai_json


def _refine_ai_signal(ai_json: dict, tech: dict, coin: dict) -> dict:
    """Validasi output LLM sebelum ditampilkan / digabung mesin ORB.

    - Geometri wajib: LONG sl<entry<tp, SHORT tp<entry<sl. TP/SL yang
      tertukar diperbaiki dengan swap; selain itu -> WAIT.
    - RRR selalu dihitung ulang dari level (angka LLM tidak dipercaya);
      RRR < 1.2 -> WAIT.
    - Entry yang melenceng jauh dari harga sekarang (>2.5x ATR dan
      >3%) di-snap ke harga sekarang lalu geometri dicek ulang.
    - Level kosong -> fallback persentase lama, tetap divalidasi.
    Mesin ORB (merge_ai_with_engine) sesudah ini tetap yang menentukan
    angka final bila setup triggered.
    """
    if not isinstance(ai_json, dict):
        ai_json = {"action": "WAIT", "reasoning": "Invalid signal"}
    ai_json = dict(ai_json)

    action = str(ai_json.get("action", "WAIT")).upper()
    if action not in ("LONG", "SHORT", "WAIT"):
        action = "WAIT"
    ai_json["action"] = action
    tech_act, tech_tag = _infer_tech_action(tech)

    current_price = None
    if isinstance(coin, dict):
        current_price = coin.get("current_price")
        if not current_price:
            market_data = coin.get("market_data") or {}
            price_obj = market_data.get("current_price")
            if isinstance(price_obj, dict):
                current_price = price_obj.get("usd")
    if not current_price and isinstance(tech, dict):
        current_price = tech.get("last_price") or tech.get("close")
    try:
        current_price = float(current_price) if current_price else None
    except (TypeError, ValueError):
        current_price = None

    if action == "WAIT":
        ai_json = _force_wait(ai_json, "") if ai_json.get("entry") not in (None, "N/A") else ai_json
        return {"signal": ai_json, "tech_action": tech_act,
                "tech_points": tech_tag}

    entry = ai_json.get("entry")
    tp = ai_json.get("takeProfit")
    sl = ai_json.get("stopLoss")
    if not entry or not tp or not sl or entry == "N/A" or tp == "N/A" or sl == "N/A":
        fb_e, fb_tp, fb_sl = _build_fallback_trade_levels(current_price, action)
        entry = entry if entry not in (None, "", "N/A") else fb_e
        tp = tp if tp not in (None, "", "N/A") else fb_tp
        sl = sl if sl not in (None, "", "N/A") else fb_sl

    # TP/SL tertukar (kesalahan LLM paling umum) -> swap bila itu
    # membuat geometri valid.
    if not _geometry_ok(action, entry, tp, sl) and _geometry_ok(action, entry, sl, tp):
        tp, sl = sl, tp

    # Entry melenceng jauh: snap ke harga sekarang, cek ulang.
    atr = _safe_float((tech or {}).get("atr")) if isinstance(tech, dict) else 0.0
    try:
        entry_f = float(entry)
    except (TypeError, ValueError):
        entry_f = None
    if entry_f and current_price:
        max_dev = max(2.5 * atr, 0.03 * current_price)
        if abs(entry_f - current_price) > max_dev:
            entry = current_price

    if not _geometry_ok(action, entry, tp, sl):
        ai_json = _force_wait(
            ai_json,
            "Level AI tidak valid secara geometri, diubah jadi WAIT.")
        return {"signal": ai_json, "tech_action": tech_act,
                "tech_points": tech_tag}

    ai_json["entry"], ai_json["takeProfit"], ai_json["stopLoss"] = entry, tp, sl
    calculated_rrr = _calc_rrr(entry, tp, sl, action)
    if calculated_rrr is None or calculated_rrr < 1.2:
        ai_json = _force_wait(
            ai_json,
            f"RRR setup AI {calculated_rrr:.2f} di bawah minimum 1.2, "
            "diubah jadi WAIT." if calculated_rrr is not None else
            "RRR setup AI tidak bisa dihitung, diubah jadi WAIT.")
        return {"signal": ai_json, "tech_action": tech_act,
                "tech_points": tech_tag}
    ai_json["rrr"] = round(calculated_rrr, 2)

    return {
        "signal": ai_json,
        "tech_action": tech_act,
        "tech_points": tech_tag
    }

def _build_sources_text(sources, max_items=4):
    if not sources:
        return ""
    seen = set()
    out = ["", ">*Sources:*"]
    count = 0
    for src in sources:
        url = src.get("url", "")
        if not url or url in seen:
            continue
        seen.add(url)
        title = escape_md(src.get("title", "Source"))
        out.append(f"• [{title}]({url})")
        count += 1
        if count >= max_items:
            break
    return "\n".join(out) if count else ""

def _build_thesis_text(data: dict, sources: list):
    coin = data.get("coin", {})
    parsed = data.get("parsed", {})

    coin_name = escape_md(parsed.get("coin") or coin.get("name") or "-")
    symbol = escape_md((parsed.get("symbol") or coin.get("symbol") or "").upper())
    stance = str(parsed.get("stance", "neutral")).lower()
    horizon = escape_md(str(parsed.get("horizon", "-")).upper())
    risk_level = escape_md(str(parsed.get("risk_level", "-")).upper())
    one_liner = escape_md(parsed.get("one_liner", "-"))
    summary = escape_md(parsed.get("summary", "-"))

    stance_icon = "🟢" if stance == "bullish" else "🔴" if stance == "bearish" else "🟡"

    def section(title, items):
        rows = [f"*{title}:*"]
        for item in (items or [])[:5]:
            rows.append(f"• {escape_md(item)}")
        if len(rows) == 1:
            rows.append("• \\-")
        return "\n".join(rows)

    lines = [
        f"🧠 *THESIS: {coin_name} \\({symbol}\\)*",
        f"Stance: {stance_icon} *{escape_md(stance.upper())}* \\| Horizon: *{horizon}* \\| Risk: *{risk_level}*",
        "",
        f">_{one_liner}_",
        "",
        section("Bull Case", parsed.get("bull_case")),
        "",
        section("Bear Case", parsed.get("bear_case")),
        "",
        section("Watch Signals", parsed.get("watch_signals")),
        "",
        section("Invalidation", parsed.get("invalidation")),
        "",
        f"*Summary:*\n_{summary}_",
    ]
    return "\n".join(lines) + _build_sources_text(sources, max_items=4)

def _build_liq_table_text(events: list, status: dict, label: str = "ALL"):
    header = f"{'No':>2} {'SYM':<10} {'Side':<5} {'Notional':>10} {'Price':>12} {'Ago':>5}"
    lines = ["LIQUIDATION FEED", f"FILTER: {label}", header, "-" * len(header)]

    long_total = 0.0
    short_total = 0.0
    for i, ev in enumerate(events[:20], 1):
        side = str(ev.get("side") or "-").upper()
        notion = _safe_float(ev.get("notional_usd"))
        if side == "LONG":
            long_total += notion
        elif side == "SHORT":
            short_total += notion
        sym = _fit_cell(ev.get('symbol', '-'), 10)
        p_str = f"{_safe_float(ev.get('price')):,.2f}"
        not_str = f"${notion:,.0f}"
        ago_str = _fmt_ago_short(ev.get('ts') or 0)
        lines.append(f"{i:>2} {sym} {side:<5} {not_str:>10} {p_str:>12} {ago_str:>5}")

    lines.append("-" * len(header))
    lines.append(f"Long: ${long_total:,.0f} | Short: ${short_total:,.0f}")
    lines.append(
        f"WS: {'ON' if status.get('connected') else 'OFF'} | "
        f"Buffer: {status.get('buffer_size', 0)} | "
        f"Last: {_fmt_ago_short(status.get('last_ws_ts') or 0)}"
    )
    return "```\n" + "\n".join(lines) + "\n```"
