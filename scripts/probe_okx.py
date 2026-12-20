#!/usr/bin/env python3
"""Probe koneksi & filter instrumen OKX — jalanin SEKALI di VPS lo.

Cek: (1) API ke-reach dari region lo, (2) kline/ticker jalan, (3) min
posisi tiap symbol AUTO_SYMBOLS buat modal kecil (OKX pake kontrak:
min posisi = minSz × ctVal × harga), (4) saldo kalau keys diisi.

Pake: python scripts/probe_okx.py [--live]
Default demo trading (x-simulated-trading). --live buat mainnet
(read-only, gak ada order).
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.services.okx import OKXClient, OKXError, sym2inst  # noqa: E402

SYMBOLS = os.getenv("AUTO_SYMBOLS", "SOLUSDT,ETHUSDT,DOGEUSDT,XRPUSDT").split(",")


async def main():
    live = "--live" in sys.argv
    zx = OKXClient(
        os.getenv("OKX_API_KEY", ""),
        os.getenv("OKX_SECRET_KEY", ""),
        passphrase=os.getenv("OKX_PASSPHRASE", ""),
        testnet=not live,
        dot_dns_host=os.getenv("DOT_DNS_HOST", ""),
    )
    env = "MAINNET" if live else "DEMO (simulated)"
    print(f"=== OKX probe ({env}) — {zx.base_url if hasattr(zx, 'base_url') else 'https://www.okx.com'} ===")
    if os.getenv("DOT_DNS_HOST"):
        print(f"[DNS] resolve via: {os.getenv('DOT_DNS_HOST')}")
    try:
        t = await zx.get_tickers("BTCUSDT")
        print(f"[OK] tickers: BTCUSDT last={t[0].get('lastPrice') if t else '?'}")
        kl = await zx.get_klines("BTCUSDT", interval="5", limit=300)
        print(f"[OK] klines: {len(kl)} candles, last close={kl[-1][4]}")
        for s in SYMBOLS:
            s = s.strip().upper()
            info = await zx.get_instruments(s)
            i = info[0] if info else {}
            tick = await zx.get_tickers(s)
            last = float(tick[0].get("lastPrice") or 0) if tick else 0
            lot = i.get("lotSizeFilter") or {}
            min_coin = float(lot.get("minOrderQty") or 0)
            print(f"  {s} ({sym2inst(s)}): minQty={lot.get('minOrderQty')} "
                  f"qtyStep={lot.get('qtyStep')} ctVal={i.get('ctVal')} "
                  f"maxLev={(i.get('leverageFilter') or {}).get('maxLeverage')} "
                  f"-> posisi minimum ≈ ${min_coin * last:.3f}")
        if zx.api_key:
            wallets = await zx.get_wallet_balance()
            for w in wallets:
                for c in (w.get("coin") or []):
                    print(f"  saldo {c.get('coin')}: {c.get('walletBalance')} "
                          f"(equity {c.get('equity')})")
        print("\nKalau minQty*harga > buying power lo (saldo × leverage), "
              "symbol itu GAK BISA ditrade — sesuaikan AUTO_SYMBOLS.")
    except OKXError as e:
        if "403" in str(e) or "451" in str(e):
            print(f"[BLOKIR] Region VPS lo di-block OKX. Coba DOT_DNS_HOST "
                  f"(kalau DNS-poisoning) atau pindah region VPS.")
        raise
    finally:
        await zx.close()


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    asyncio.run(main())
