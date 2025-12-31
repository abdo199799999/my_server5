# -----------------------------------------------------------------------------
# bot.py - بوت الصقر (النسخة النهائية مع وضع التشخيص)
# -----------------------------------------------------------------------------

import os
import logging
import asyncio
import pandas as pd
import numpy as np
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, ContextTypes
from binance.client import Client
from binance.exceptions import BinanceAPIException

# --- إعدادات التسجيل (Logging) ---
# هذا الإعداد يساعدنا على رؤية الرسائل في سجلات Render
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- قراءة متغيرات البيئة ---
# الكود سيقرأ هذه المتغيرات من إعدادات Render
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
BINANCE_API_KEY = os.environ.get("BINANCE_API_KEY")
BINANCE_SECRET_KEY = os.environ.get("BINANCE_SECRET_KEY")

# --- إعدادات استراتيجية التداول ---
RSI_PERIOD = 14
RSI_OVERSOLD = 30
TIMEFRAME = Client.KLINE_INTERVAL_15MINUTE
SCAN_INTERVAL_SECONDS = 15 * 60 # الفحص كل 15 دقيقة

# --- دوال الاستراتيجية والتحليل ---

def calculate_rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """
    دالة مخصصة لحساب مؤشر القوة النسبية (RSI) بدون الاعتماد على مكتبات خارجية.
    """
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def get_top_usdt_pairs(client, limit=100):
    """تجلب قائمة بأفضل عملات USDT من حيث حجم التداول."""
    try:
        all_tickers = client.get_ticker()
        usdt_pairs = [
            t for t in all_tickers 
            if t['symbol'].endswith('USDT') and 'UP' not in t['symbol'] and 'DOWN' not in t['symbol']
        ]
        sorted_pairs = sorted(usdt_pairs, key=lambda x: float(x['quoteVolume']), reverse=True)
        return [p['symbol'] for p in sorted_pairs[:limit]]
    except Exception as e:
        logger.error(f"فشل في جلب قائمة العملات: {e}")
        return []

def check_strategy(client, symbol: str) -> bool:
    """تطبق الاستراتيجية على عملة معينة."""
    try:
        klines = client.get_klines(symbol=symbol, interval=TIMEFRAME, limit=RSI_PERIOD + 50)
        if len(klines) < RSI_PERIOD + 2:
            return False

        df = pd.DataFrame(klines, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume', 'close_time', 'quote_av', 'trades', 'tb_base_av', 'tb_quote_av', 'ignore'])
        df['close'] = pd.to_numeric(df['close'])
        df['open'] = pd.to_numeric(df['open'])

        df['RSI'] = calculate_rsi(df, RSI_PERIOD)
        
        last_candle = df.iloc[-1]
        prev_candle = df.iloc[-2]

        rsi_is_oversold = last_candle['RSI'] < RSI_OVERSOLD
        
        is_bullish_engulfing = (
            last_candle['close'] > last_candle['open'] and
            prev_candle['close'] < prev_candle['open'] and
            last_candle['close'] > prev_candle['open'] and
            last_candle['open'] < prev_candle['close']
        )

        if rsi_is_oversold and is_bullish_engulfing:
            logger.info(f"🎯 تم العثور على فرصة! العملة: {symbol}, RSI: {last_candle['RSI']:.2f}")
            return True

    except Exception as e:
        logger.error(f"خطأ غير متوقع أثناء فحص العملة {symbol}: {e}")
    
    return False

# --- المهمة الرئيسية للمسح الدوري ---
async def scan_market(context: ContextTypes.DEFAULT_TYPE):
    logger.info("--- بدء جولة فحص السوق ---")
    
    # يجب تمرير client إلى الدالة
    client = context.job.data['binance_client']
    
    symbols_to_scan = get_top_usdt_pairs(client, limit=150)
    if not symbols_to_scan:
        logger.warning("لم يتم العثور على عملات لفحصها.")
        return

    found_signals = []
    for symbol in symbols_to_scan:
        if check_strategy(client, symbol):
            found_signals.append(symbol)
        await asyncio.sleep(0.2)

