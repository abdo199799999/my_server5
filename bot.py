# -----------------------------------------------------------------------------
# bot.py - بوت الصقر (النسخة النهائية ذات الهيكلة الصحيحة)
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
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- إعدادات استراتيجية التداول ---
RSI_PERIOD = 14
RSI_OVERSOLD = 30
TIMEFRAME = Client.KLINE_INTERVAL_15MINUTE
SCAN_INTERVAL_SECONDS = 15 * 60 # الفحص كل 15 دقيقة

# --- دوال الاستراتيجية والتحليل ---
# (هذه الدوال لا تتغير)
def calculate_rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi

def get_top_usdt_pairs(client, limit=100):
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
    client = context.job.data['binance_client']
    chat_id = context.job.data['chat_id']
    
    symbols_to_scan = get_top_usdt_pairs(client, limit=150)
    if not symbols_to_scan:
        logger.warning("لم يتم العثور على عملات لفحصها.")
        return

    found_signals = []
    for symbol in symbols_to_scan:
        if check_strategy(client, symbol):
            found_signals.append(symbol)
        await asyncio.sleep(0.2)

    if found_signals:
        message = "🚨 **إشارة شراء قوية (RSI + ابتلاعية)** 🚨\n\n"
        for symbol in found_signals:
            binance_url = f"https://www.binance.com/en/trade/{symbol}"
            message += f"• <a href='{binance_url}'>{symbol}</a>\n"
        
        await context.bot.send_message(
            chat_id=chat_id,
            text=message,
            parse_mode='HTML',
            disable_web_page_preview=True
        )
    logger.info(f"--- انتهاء جولة الفحص. تم العثور على {len(found_signals)} إشارة. ---")

# --- دوال الأوامر للتحكم في البوت ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    welcome_message = (
        f"أهلاً بك يا {user.mention_html()}!\n\n"
        "أنا **بوت الصقر** وجاهز للعمل.\n\n"
        "سيتم إرسال الإشعارات إلى صاحب البوت فقط.\n\n"
        f"الـ `Chat ID` الخاص بك هو: `{update.effective_chat.id}` (احتفظ به إذا احتجته مستقبلًا)."
    )
    await update.message.reply_html(welcome_message)

# --- الدالة الرئيسية لتشغيل البوت ---
def main() -> None:
    """الدالة الرئيسية التي تبدأ كل شيء."""
    
    logger.info("--- بدء تشغيل البوت ---")
    
    # الخطوة 1: قراءة وفحص متغيرات البيئة
    TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
    BINANCE_API_KEY = os.environ.get("BINANCE_API_KEY")
    BINANCE_SECRET_KEY = os.environ.get("BINANCE_SECRET_KEY")

    if not all([TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, BINANCE_API_KEY, BINANCE_SECRET_KEY]):
        logger.critical("!!! فشل: واحد أو أكثر من متغيرات البيئة مفقود. يرجى مراجعة الإعدادات في Render.")
        # طباعة حالة كل متغير للمساعدة في التشخيص
        logger.info(f"TELEGRAM_TOKEN: {'موجود' if TELEGRAM_TOKEN else '!!! مفقود !!!'}")
        logger.info(f"TELEGRAM_CHAT_ID: {'موجود' if TELEGRAM_CHAT_ID else '!!! مفقود !!!'}")
        logger.info(f"BINANCE_API_KEY: {'موجود' if BINANCE_API_KEY else '!!! مفقود !!!'}")
        logger.info(f"BINANCE_SECRET_KEY: {'موجود' if BINANCE_SECRET_KEY else '!!! مفقود !!!'}")
        return # إيقاف التشغيل

    logger.info("--- جميع متغيرات البيئة موجودة. ---")

    # الخطوة 2: الاتصال بالخدمات
    try:
        binance_client = Client(BINANCE_API_KEY, BINANCE_SECRET_KEY)
        # اختبار الاتصال ببينانس
        binance_client.ping()
        logger.info("تم الاتصال والتحقق من واجهة بينانس بنجاح.")
    except Exception as e:
        logger.critical(f"فشل الاتصال ببينانس: {e}")
        return

    # الخطوة 3: إعداد وتكوين البوت
    application = Application.builder().token(TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    
    job_data = {'binance_client': binance_client, 'chat_id': TELEGRAM_CHAT_ID}
    job_queue = application.job_queue
    job_queue.run_repeating(scan_market, interval=SCAN_INTERVAL_SECONDS, first=10, data=job_data)

    logger.info("--- البوت جاهز ويعمل. جدولة فحص السوق كل 15 دقيقة. ---")
    
    # الخطوة 4: تشغيل البوت
    application.run_polling()

if __name__ == "__main__":
    main()


