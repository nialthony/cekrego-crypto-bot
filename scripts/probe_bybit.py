#!/usr/bin/env python3
"""Probe koneksi & filter instrumen Bybit — jalanin SEKALI di VPS lo.

Cek: (1) region ke-blok CloudFront gak (403?), (2) kline/ticker jalan,
(3) min qty + min notional tiap symbol AUTO_SYMBOLS buat modal kecil,
(4) saldo wallet kalau keys diisi.

Pake: python scripts/probe_bybit.py [--live]
Default testnet. --live buat mainnet (read-only, gak ada order).
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.services.bybit import BybitClient, BybitError  # noqa: E402

SYMBOLS = os.getenv("AUTO_SYMBOLS", "SOLUSDT,ETHUSDT,DOGEUSDT,XRPUSDT").split(",")


async def main():
    live = "--live" in sys.argv
    zx = BybitClient(
        os.getenv("BYBIT_API_KEY", ""),
        os.getenv("BYBIT_SECRET_KEY", ""),
        testnet=not live,
        dot_dns_host=os.getenv("DOT_DNS_HOST", ""),
    )
    if os.getenv("DOT_DNS_HOST"):
        print(f"[DNS] resolve via DNS-over-TLS: {os.getenv('DOT_DNS_HOST')}")
    env = "MAINNET" if live else "TESTNET"
    print(f"=== Bybit probe ({env}) — {zx.base_url} ===")
    try:
        t = await zx.get_tickers("BTCUSDT")
        print(f"[OK] tickers: BTCUSDT last={t[0].get('lastPrice') if t else '?'}")
        kl = await zx.get_klines("BTCUSDT", interval="5", limit=5)
        print(f"[OK] klines: {len(kl)} candles, last close={kl[-1][4]}")
        for s in SYMBOLS:
            s = s.strip().upper()
            info = await zx.get_instruments(s)
            i = info[0] if info else {}
            lot = i.get("lotSizeFilter") or {}
            tick = await zx.get_tickers(s)
            last = float(tick[0].get("lastPrice") or 0) if tick else 0
            min_qty = float(lot.get("minOrderQty") or 0)
            print(f"  {s}: minQty={lot.get('minOrderQty')} qtyStep={lot.get('qtyStep')} "
                  f"minNotional={lot.get('minNotionalValue')} "
                  f"-> posisi minimum ≈ ${min_qty * last:.2f}")
        if zx.api_key:
            wallets = await zx.get_wallet_balance()
            for w in wallets:
                for c in (w.get("coin") or []):
                    print(f"  saldo {c.get('coin')}: {c.get('walletBalance')} "
                          f"(equity {c.get('equity')})")
        print("\nKalau minQty*harga > buying power lo (saldo x leverage), "
              "symbol itu GAK BISA ditrade — sesuaikan AUTO_SYMBOLS.")
    except BybitError as e:
        if "403" in str(e):
            print(f"[BLOKIR] Region VPS lo di-block Bybit (CloudFront 403). "
                  f"Pindah region VPS atau pakai CEX lain.")
        raise
    finally:
        await zx.close()


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    asyncio.run(main())
