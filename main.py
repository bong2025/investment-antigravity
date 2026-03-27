import os
import json
import time
import requests
import pandas as pd

import yfinance as yf
import ccxt
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
import threading
from typing import Any, Dict, List, Optional
import math
import numpy as np
import matplotlib
matplotlib.use('Agg') # 서버 환경용 non-interactive 백엔드
import matplotlib.pyplot as plt
import warnings
from urllib3.exceptions import NotOpenSSLWarning
warnings.simplefilter('ignore', category=NotOpenSSLWarning)

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel
import hmac
import hashlib

load_dotenv()

# ==================== 설정 및 환경변수 ====================
BINANCE_API_KEY = os.getenv('BINANCE_API_KEY', '').strip()
BINANCE_SECRET_KEY = os.getenv('BINANCE_SECRET_KEY', '').strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
KIS_URL_BASE = os.getenv('KIS_URL_BASE', 'https://openapivts.koreainvestment.com:29443').strip()
KIS_APP_KEY = os.getenv('KIS_APP_KEY', '').strip()
KIS_APP_SECRET = os.getenv('KIS_APP_SECRET', '').strip()
KIS_ACCOUNT_NUM = os.getenv('KIS_ACCOUNT_NUM', '').strip()
KIS_ACCOUNT_PRDT = os.getenv('KIS_ACCOUNT_PRDT', '01').strip()

access_token = ""
access_token_updated_at = 0

def get_kst_now():
    """UTC 기준 현재 시간에 9시간을 더해 KST를 반환"""
    return datetime.now(timezone.utc) + timedelta(hours=9)

TARGET_STOCKS = {
    '005930.KS': '삼성전자',
    '000660.KS': 'SK하이닉스',
    '035420.KS': '네이버',
    '035720.KS': '카카오',
    'NVDA': '엔비디아',
    'TSLA': '테슬라',
    'AAPL': '애플',
    'MSFT': '마이크로소프트',
    'BTC-USD': '비트코인',
    'ETH-USD': '이더리움',
    'SOL-USD': '솔라나',
    'XRP-USD': '리플'
}

KOREAN_TICKER_MAP = {
    # 국내 주식
    '삼성전자': '005930', '삼성': '005930', '삼전': '005930',
    'SK하이닉스': '000660', '하이닉스': '000660', '하닉': '000660',
    '네이버': '035420', 'NAVER': '035420', '카카오': '035720',
    '현대차': '005380', '현대': '005380', '기아': '000270',
    '셀트리온': '068270', '에코프로': '086520', '에코프로비엠': '247540',
    '포스코': '005490', 'POSCO홀딩스': '005490', 'LG에너지솔루션': '373220',
    '파미셀': '005690', '리파인': '377300',
    
    # 해외 주식
    '엔비디아': 'NVDA', '테슬라': 'TSLA', '애플': 'AAPL', '마이크로소프트': 'MSFT',
    '구글': 'GOOGL', '아마존': 'AMZN', '메타': 'META', '넷플릭스': 'NFLX',
    
    # 암호화폐
    '비트코인': 'BTC-USD', '이더리움': 'ETH-USD', '리플': 'XRP-USD',
    '솔라나': 'SOL-USD', '도지코인': 'DOGE-USD',
    'BTC': 'BTC-USD', 'ETH': 'ETH-USD', 'XRP': 'XRP-USD', 'SOL': 'SOL-USD', 'DOGE': 'DOGE-USD'
}

TICKER_TO_KOR = {
    '005930.KS': '삼성전자', '005930.KQ': '삼성전자', '005930': '삼성전자',
    '000660.KS': 'SK하이닉스', '000660.KQ': 'SK하이닉스', '000660': 'SK하이닉스',
    '035420.KS': '네이버', '035720.KS': '카카오', 'NVDA': '엔비디아', 
    'TSLA': '테슬라', 'AAPL': '애플', 'MSFT': '마이크로소프트',
    'GOOGL': '구글', 'AMZN': '아마존', 'META': '메타', 'NFLX': '넷플릭스',
    '005690.KS': '파미셀', '377300.KS': '리파인', '005690': '파미셀', '377300': '리파인',
    'BTC-USD': '비트코인', 'ETH-USD': '이더리움', 'XRP-USD': '리플',
    'SOL-USD': '솔라나', 'DOGE-USD': '도지코인'
}

# 웹 모니터링을 위한 전역 상태 보관
SYSTEM_LOGS: List[str] = []
data_lock = threading.Lock()

MONITOR_DATA: Dict[str, Any] = {
    "is_market_open": False,
    "last_scanned": "-",
    "token_status": "❌ 대기",
    "stocks": [],
    "balance": {
        "kis_tot": 0,
        "kis_cash": 0,
        "binance_usd": 0.0,
        "binance_cash": 0.0
    },
    "autotrade_config": {
        "is_active": False,
        "assets": [],
        "allocation_pct": 10,
        "take_profit_pct": 5.0,
        "stop_loss_pct": 3.0,
        "strategy": "bollinger",
        "max_positions": 5 # 최대 보유 종목수 제한 추가
    },
    "market_regime": {"kospi": "Good", "btc": "Good"}, # 시장 상태 표시용
    "binance_futures_config": {
        "is_active": False,
        "symbol": "BTC/USDT",
        "timeframe": "15m",
        "leverage": 3,
        "margin_mode": "ISOLATED",   # [추가] 격리/교차 모드
        "order_size_pct": 10,       # [추가] 기본 주문 비중 (%)
        "risk_per_trade": 0.01, # [추가] 1회 거래당 리스크 (1%)
        "risk_reward_ratio": 1.5,
        "status": "시스템 대기 중",
        "last_signal": "NONE",
        "last_check": "-"
    }
}


# 보유 종목의 트레일링 스탑 상태 관리 (In-memory + File Persistence)
# { "SYMBOL": {"name": "..", "entry_price": 1000, "highest_price": 1000, "is_active": False} }
HOLDINGS: Dict[str, Any] = {}
DATA_FILE = "trading_state.json"

class BinanceFuturesBot:
    def __init__(self):
        self.exchange = None
        
    def setup_exchange(self, symbol, leverage, margin_mode="ISOLATED"):
        if not BINANCE_API_KEY or not BINANCE_SECRET_KEY: return
        try:
            self.exchange = ccxt.binance({
                'apiKey': BINANCE_API_KEY,
                'secret': BINANCE_SECRET_KEY,
                'options': {'defaultType': 'future'}
            })
            # 레버리지 및 모드 설정
            try:
                self.exchange.fapiPrivatePostMarginType({
                    'symbol': symbol.replace('/', '').upper(),
                    'marginType': margin_mode.upper()
                })
            except Exception as e: 
                # 이미 설정된 경우 에러나면 무시
                pass
            
            self.exchange.set_leverage(leverage, symbol.replace('/', '').upper())
            add_log(f"⚡ [선물 시스템] 마진:{margin_mode}, 레버리지:{leverage}x 설정 완료")
        except Exception as e:
            add_log(f"❌ [선물 시스템] 설정 오류: {str(e)}")
            add_log(f"⚠️ 선물 초기 설정 오류: {e}")

    def get_ohlcv(self, symbol, timeframe, limit=300):
        if not self.exchange: return None
        try:
            bars = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
            
            # 순수 pandas 로직으로 지표 연산 수행 (pandas_ta 대체)
            df['ema9'] = df['close'].ewm(span=9, adjust=False).mean()
            df['ema21'] = df['close'].ewm(span=21, adjust=False).mean()
            df['ema200'] = df['close'].ewm(span=200, adjust=False).mean()
            
            high_low = df['high'] - df['low']
            high_close = (df['high'] - df['close'].shift()).abs()
            low_close = (df['low'] - df['close'].shift()).abs()
            tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
            df['atr'] = tr.rolling(window=14).mean()
            
            df['vol_sma10'] = df['volume'].rolling(window=10).mean()
            
            return df
        except Exception as e:
            add_log(f"⚠️ 선물 데이터 수집 실패: {e}")
            return None

    def check_signals(self, df):
        if df is None or len(df) < 200: return 'NONE'
        last = df.iloc[-2]
        prev = df.iloc[-3]
        current = df.iloc[-1]

        # 1. 대추세 (EMA200 상단=롱, 하단=숏)
        trend_long = current['close'] > last['ema200']
        trend_short = current['close'] < last['ema200']

        # 2. 거래량 비정상 폭증 (평균의 1.5배)
        volume_surge = last['volume'] > (last['vol_sma10'] * 1.5)

        # 3. 골든/데드 크로스
        golden_cross = (prev['ema9'] <= prev['ema21']) and (last['ema9'] > last['ema21'])
        dead_cross = (prev['ema9'] >= prev['ema21']) and (last['ema9'] < last['ema21'])

        if trend_long and golden_cross and volume_surge: return 'LONG'
        if trend_short and dead_cross and volume_surge: return 'SHORT'
        return 'NONE'

    def run_strategy_round(self):
        config = MONITOR_DATA["binance_futures_config"]
        if not config["is_active"] or not self.exchange: return
        
        symbol = config["symbol"]
        tf = config["timeframe"]
        
        try:
            # 1. 현재 포지션 존재 시 대기
            positions = self.exchange.fetch_positions(symbols=[symbol])
            curr_pos = next((p for p in positions if float(p['positionAmt']) != 0), None)
            
            if curr_pos:
                amt = float(curr_pos['positionAmt'])
                pnl = float(curr_pos['unrealizedProfit'])
                roe = (pnl / float(curr_pos['initialMargin'])) * 100 if float(curr_pos['initialMargin']) > 0 else 0
                MONITOR_DATA["binance_futures_config"]["status"] = f"보유 중 ({'LONG' if amt > 0 else 'SHORT'}) / ROE {roe:+.2f}%"
                return

            # 2. 신호 대기 및 분석
            df = self.get_ohlcv(symbol, tf)
            signal = self.check_signals(df)
            MONITOR_DATA["binance_futures_config"]["last_signal"] = signal
            MONITOR_DATA["binance_futures_config"]["last_check"] = get_kst_now().strftime('%H:%M:%S')

            if signal != 'NONE':
                last_candle = df.iloc[-2]
                current_price = float(self.exchange.fetch_ticker(symbol)['last'])
                atr = float(last_candle['atr'])
                
                # ATR 기반 손절/익절가 계산
                if signal == 'LONG':
                    sl = current_price - (atr * 2)
                    tp = current_price + (abs(current_price - sl) * config["risk_reward_ratio"])
                    side, sl_tp_side = 'buy', 'sell'
                else:
                    sl = current_price + (atr * 2)
                    tp = current_price - (abs(sl - current_price) * config["risk_reward_ratio"])
                    side, sl_tp_side = 'sell', 'buy'

                # 소수점 정밀도 처리
                market = self.exchange.market(symbol)
                p_prec = market['precision']['price']
                sl = round(sl / p_prec) * p_prec
                tp = round(tp / p_prec) * p_prec

                # 3. 리스크 기반 수량 계산 (총 자산의 1% 손실 기준)
                balance = self.exchange.fetch_balance()
                usdt_balance = balance['total'].get('USDT', 0)
                risk_amount = usdt_balance * config.get("risk_per_trade", 0.01)
                
                loss_per_coin = abs(current_price - sl)
                qty = risk_amount / loss_per_coin if loss_per_coin > 0 else 0
                
                # 수량 정밀도 적용
                if qty <= 0: 
                    add_log(f"⚠️ 주문 수량이 너무 적습니다. (Qty: {qty:.4f})")
                    return

                msg = f"📡 [선물 포착] {signal} 진입 | 가격:{current_price} | 수량:{qty:.4f} | SL:{sl:.1f} | TP:{tp:.1f}"
                add_log(msg)
                send_telegram_message(msg)

                self.exchange.create_order(symbol, 'market', side, qty)
                self.exchange.create_order(symbol, 'STOP_MARKET', sl_tp_side, qty, params={'stopPrice': sl, 'reduceOnly': True})
                self.exchange.create_order(symbol, 'TAKE_PROFIT_MARKET', sl_tp_side, qty, params={'stopPrice': tp, 'reduceOnly': True})
                MONITOR_DATA["binance_futures_config"]["status"] = f"주문 실행됨 ({signal})"
            else:
                MONITOR_DATA["binance_futures_config"]["status"] = "신호 대기 중"
        except Exception as e:
            add_log(f"⚠️ 선물 루프 오류: {e}")

    def execute_manual_trade(self, symbol, side, order_type='MARKET', qty=None, amount=0, price=0, percentage=0, use_tp_sl=False, tp_pct=0, sl_pct=0, margin_mode='ISOLATED', leverage=10):
        """대시보드에서 수동 롱/숏 클릭 시 실행 (시장가/지정가 + TP/SL 지원)"""
        if not self.exchange: return {"status": "error", "msg": "선물 API 미연결 (API키 확인)"}
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            curr_price = float(ticker['last'])
            
            # 0. 마진 모드 및 레버리지 설정
            try:
                if margin_mode.upper() == 'ISOLATED':
                    self.exchange.fapiPrivatePostMarginType({
                        'symbol': symbol.replace('/', ''),
                        'marginType': 'ISOLATED'
                    })
                else:
                    self.exchange.fapiPrivatePostMarginType({
                        'symbol': symbol.replace('/', ''),
                        'marginType': 'CROSSED' # Binance CROSS is 'CROSSED' in API
                    })
            except Exception as e:
                # 이미 설정되어 있으면 에러나므로 무시
                pass
                
            try:
                self.exchange.set_leverage(leverage, symbol)
            except Exception as e:
                add_log(f"⚠️ 레버리지 설정 오류: {e}")
            
            # 수량 계산 로직
            if qty is None or qty <= 0:
                if percentage > 0:
                    bal_info = self.exchange.fetch_balance()
                    avail = float(bal_info['total'].get('USDT', 0))
                    # 파라미터로 받은 레버리지 사용 (없으면 설정값 사용)
                    lev = leverage if leverage > 0 else MONITOR_DATA["binance_futures_config"].get("leverage", 1)
                    target_price = price if order_type == 'LIMIT' and price > 0 else curr_price
                    qty = (avail * (percentage / 100.0) * lev) / target_price
                elif amount > 0:
                    target_price = price if order_type == 'LIMIT' and price > 0 else curr_price
                    qty = amount / target_price

            if not qty or qty <= 0:
                return {"status": "error", "msg": "주문 수량을 계산할 수 없습니다. (잔고 부족)"}

            # 정밀도 처리
            try:
                qty = float(self.exchange.amount_to_precision(symbol, qty))
            except:
                qty = round(qty, 3)

            order_side = 'buy' if side == 'LONG' else 'sell'
            exit_side = 'sell' if side == 'LONG' else 'buy'
            
            # 1. 진입 주문
            if order_type == 'LIMIT':
                if price <= 0: return {"status": "error", "msg": "지정가 주문에는 가격이 필요합니다."}
                self.exchange.create_order(symbol, 'limit', order_side, qty, price)
            else:
                self.exchange.create_order(symbol, 'market', order_side, qty)

            # 2. TP/SL 주문 (옵션)
            if use_tp_sl:
                entry_p = price if order_type == 'LIMIT' else curr_price
                if side == 'LONG':
                    sl_p = entry_p * (1 - sl_pct/100) if sl_pct > 0 else 0
                    tp_p = entry_p * (1 + tp_pct/100) if tp_pct > 0 else 0
                else:
                    sl_p = entry_p * (1 + sl_pct/100) if sl_pct > 0 else 0
                    tp_p = entry_p * (1 - tp_pct/100) if tp_pct > 0 else 0
                
                if sl_p > 0:
                    try: self.exchange.create_order(symbol, 'STOP_MARKET', exit_side, qty, params={'stopPrice': sl_p, 'reduceOnly': True})
                    except Exception as e: add_log(f"⚠️ SL 주문 실패: {e}")
                if tp_p > 0:
                    try: self.exchange.create_order(symbol, 'TAKE_PROFIT_MARKET', exit_side, qty, params={'stopPrice': tp_p, 'reduceOnly': True})
                    except Exception as e: add_log(f"⚠️ TP 주문 실패: {e}")

            msg = f"🚀 [선물 수동] {side} {order_type} 진입완료 (Qty: {qty})"
            add_log(msg)
            return {"status": "success", "msg": msg}
        except Exception as e:
            return {"status": "error", "msg": str(e)}
            
            side_lower = side.lower()
            res = self.exchange.create_order(symbol, 'market', side_lower, qty)
            msg = f"🚀 [수동 선물] {side} 완료 | 수량:{qty} ({symbol})"
            add_log(msg)
            send_telegram_message(msg)
            return {"status": "success", "data": res}
        except Exception as e:
            add_log(f"⚠️ 수동 선물 주문 실패: {e}")
            return {"status": "error", "msg": str(e)}

F_BOT = BinanceFuturesBot()

def save_state():
    """현재 거래 상태(보유 종목, 설정, 모니터링 목록)를 파일에 저장"""
    try:
        with data_lock:
            state = {
                "holdings": HOLDINGS,
                "config": MONITOR_DATA["autotrade_config"],
                "target_stocks": TARGET_STOCKS,
                "futures_config": {k: v for k, v in MONITOR_DATA["binance_futures_config"].items() if k not in ['status', 'last_signal', 'last_check']}
            }
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=4)
    except Exception as e:
        add_log(f"⚠️ 상태 저장 실패: {e}")

def load_state():
    """파일에서 이전 거래 상태 복구"""
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
            with data_lock:
                HOLDINGS.clear()
                HOLDINGS.update(state.get("holdings", {}))
                MONITOR_DATA["autotrade_config"].update(state.get("config", {}))
                
                if "futures_config" in state:
                    MONITOR_DATA["binance_futures_config"].update(state["futures_config"])
                    f_conf = MONITOR_DATA["binance_futures_config"]
                    if f_conf.get("symbol"):
                        F_BOT.setup_exchange(f_conf["symbol"], f_conf.get("leverage", 10))
                
                if "target_stocks" in state:
                    TARGET_STOCKS.clear()
                    TARGET_STOCKS.update(state["target_stocks"])
            add_log("💾 [데이터 복구] 이전 거래 상태를 성공적으로 불러왔습니다.")
        except Exception as e:
            add_log(f"⚠️ 상태 로드 실패: {e}")

def add_log(msg):
    now_str = get_kst_now().strftime('%Y-%m-%d %H:%M:%S')
    log_text = f"[{now_str}] {msg}"
    print(log_text)
    SYSTEM_LOGS.insert(0, log_text)
    if len(SYSTEM_LOGS) > 100:
        SYSTEM_LOGS.pop()

def safe_api_call(func, max_retries=3):
    """
    API 호출이 실패해도 봇이 죽지 않고 최대 3번까지 재시도하는 방어 래퍼(Wrapper)
    """
    for attempt in range(max_retries):
        try:
            # API 실행 시도
            result = func()
            return result
        except requests.exceptions.Timeout:
            add_log(f"⚠️ [경고] 서버 응답 없음 (Timeout). {attempt + 1}차 재시도 대기 중...")
            time.sleep(2) # 2초 대기 후 재시도
        except Exception as e:
            error_msg = str(e)
            if "429" in error_msg or "Too Many Requests" in error_msg:
                add_log("🚫 [차단 방지] API 호출 한도 초과. 10초간 강제 휴식합니다.")
                time.sleep(10)
            else:
                add_log(f"❌ [에러] API 호출 중 오류 발생: {error_msg}")
                # 치명적 오류 시 텔레그램 알림 루프에서 처리
                time.sleep(1) # 일반 오류 시 잠시 대기
    
    add_log("🚨 최대 재시도 횟수 초과. 작업을 중단합니다.")
    return None

def send_telegram_message(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID or "봇파더" in str(TELEGRAM_BOT_TOKEN):
        add_log(f"⚠️ [알림 건너뜀] 텔레그램 설정이 비어있거나 올바르지 않습니다. (TOKEN: {'비어있음' if not TELEGRAM_BOT_TOKEN else '입력됨'}, ID: {'비어있음' if not TELEGRAM_CHAT_ID else '입력됨'})")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {'chat_id': TELEGRAM_CHAT_ID, 'text': text}
        res = requests.post(url, data=payload)
        if res.status_code == 200:
            add_log(f"✅ 텔레그램 알림 성공: {text[:20]}...")
        else:
            add_log(f"❌ 텔레그램 전송 실패: {res.status_code} - {res.text}")
    except Exception as e:
        add_log(f"❌ 텔레그램 네트워크 에러: {e}")

def send_telegram_photo(photo_path, caption=""):
    """텔레그램으로 이미지와 캡션을 함께 전송"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID or "봇파더" in str(TELEGRAM_BOT_TOKEN):
        add_log("⚠️ [알림 건너뜀] 텔레그램 설정이 올바르지 않습니다.")
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
        with open(photo_path, 'rb') as photo:
            payload = {'chat_id': TELEGRAM_CHAT_ID, 'caption': caption}
            files = {'photo': photo}
            res = requests.post(url, data=payload, files=files)
            if res.status_code == 200:
                add_log(f"✅ 텔레그램 이미지 전송 성공")
            else:
                add_log(f"❌ 텔레그램 이미지 전송 실패: {res.status_code}")
    except Exception as e:
        add_log(f"❌ 텔레그램 이미지 전송 에러: {e}")

def send_portfolio_chart():
    """현재 보유 종목 비중을 차트로 그려 텔레그램 전송"""
    try:
        with data_lock:
            holdings = list(HOLDINGS.items())
            balance = MONITOR_DATA.get("balance", {})
            binance_usd = balance.get("binance_usd", 0)
            kis_tot = balance.get("kis_tot", 0)

        if not holdings and kis_tot == 0 and binance_usd == 0:
            return

        labels = []
        sizes = []
        
        # 1. 개별 보유 종목 추가
        for sym, data in holdings:
            labels.append(data['name'])
            # 대략적인 가치 계산 (현재가 가용 시)
            curr_px = get_current_price(sym) or data['entry_price']
            sizes.append(data['safe_qty'] * curr_px)
            
        # 2. 현금(환산) 추가
        total_holdings_val = sum(sizes)
        # 단순화를 위해 총 자산에서 보유 가치를 뺀 나머지를 현금으로 표시
        # (실제 로직에 따라 정교화 가능)
        labels.append("Cash/Others")
        cash_val = max(0, (kis_tot/1400.0 + binance_usd) - total_holdings_val) if "-USD" in str(holdings) else max(0, kis_tot - total_holdings_val) 
        # 여기서는 간단하게 표시
        sizes.append(max(1, cash_val))

        plt.figure(figsize=(8, 6))
        plt.pie(sizes, labels=labels, autopct='%1.1f%%', startangle=140, colors=plt.cm.Paired.colors)
        plt.title("Current Portfolio Allocation")
        
        chart_path = "portfolio_chart.png"
        plt.savefig(chart_path)
        plt.close()
        
        send_telegram_photo(chart_path, "📊 [아를로(Arlo)의 시각화 리포트] 현재 자산 배분 현황입니다.")
        
        if os.path.exists(chart_path):
            os.remove(chart_path)
            
    except Exception as e:
        add_log(f"❌ 차트 생성/전송 오류: {e}")

def get_access_token():
    global access_token, access_token_updated_at
    path = "/oauth2/tokenP"
    url = f"{KIS_URL_BASE}{path}"
    headers = {"content-type": "application/json"}
    body = {
        "grant_type": "client_credentials",
        "appkey": KIS_APP_KEY,
        "appsecret": KIS_APP_SECRET
    }
    
    def _do_auth():
        return requests.post(url, headers=headers, data=json.dumps(body), timeout=10)

    try:
        res = safe_api_call(_do_auth, max_retries=2)
        if res and res.status_code == 200:
            access_token = res.json().get('access_token')
            access_token_updated_at = time.time()
            add_log("✅ [API 인증 성공] 한국투자증권 접속 토큰 발급 완료")
            send_telegram_message("✅ [API 인증 성공] 한국투자증권 접속 완료!")
            MONITOR_DATA["token_status"] = "✅ 정상"
            return True
        else:
            if res is None:
                err_msg = "응답 없음 (Timeout 가능성)"
            else:
                try:
                    data = res.json()
                    err_msg = data.get('msg1') or data.get('error_description') or f"HTTP {res.status_code}"
                except:
                    err_msg = f"HTTP {res.status_code}"
            
            error_detail = f"⚠️ [인증 실패] {err_msg}. 현재 주소: {KIS_URL_BASE}"
            add_log(error_detail)
            MONITOR_DATA["token_status"] = f"❌ 오류 ({err_msg})"
            # 인증 실패 시 기본적으로 우회 토큰 설정 (테스트용)
            access_token = "MOCK_TOKEN"
            access_token_updated_at = time.time()
            return True
    except Exception as e:
        add_log(f"❌ [인증 요청 오류] {e}")
        MONITOR_DATA["token_status"] = "⚠️ 우회 진행"
        access_token = "MOCK_TOKEN"
        access_token_updated_at = time.time()
        return True

def get_current_price(symbol):
    try:
        sym_str = str(symbol).upper().strip()
        # 1. 기호/접미사 정규화
        clean_sym = sym_str.replace('$', '').replace('-USD', '').replace('USDT', '')
        
        # 2. 암호화폐 여부 (전환된 심볼이 BTC, ETH 등인 경우)
        try:
            url = f"https://api.binance.com/api/v3/ticker/price?symbol={clean_sym}USDT"
            res = requests.get(url, timeout=3)
            if res.status_code == 200:
                return float(res.json()['price'])
        except:
            pass

        # 3. 국내주식 (6자리 숫자) - KIS API
        if len(clean_sym) == 6 and clean_sym.isdigit():
            if access_token and access_token != "MOCK_TOKEN":
                url = f"{KIS_URL_BASE}/uapi/domestic-stock/v1/quotations/inquire-price"
                headers = {
                    "content-type": "application/json",
                    "authorization": f"Bearer {access_token}",
                    "appkey": KIS_APP_KEY,
                    "appsecret": KIS_APP_SECRET,
                    "tr_id": "FHKST01010100"
                }
                params = {"fid_cond_mrkt_div_code": "J", "fid_input_iscd": clean_sym}
                res = requests.get(url, headers=headers, params=params)
                if res.status_code == 200:
                    data = res.json()
                    if data.get('rt_cd') == '0':
                        return int(data['output']['stck_prpr'])
            
            # KIS 실패 시 yfinance (.KS)
            try:
                ticker = yf.Ticker(f"{clean_sym}.KS")
                df = ticker.history(period="1d")
                if not df.empty:
                    return float(df['Close'].iloc[-1])
            except: pass

        # 4. 해외주식 또는 기타 (yfinance 최후의 보루)
        try:
            # 먼저 주식으로 시도
            ticker = yf.Ticker(clean_sym)
            df = ticker.history(period="1d")
            if not df.empty:
                val = float(df['Close'].iloc[-1])
                if not math.isnan(val): return val
            
            # 주식 실패 시 코인 포맷(-USD)으로 시도
            ticker = yf.Ticker(f"{clean_sym}-USD")
            df = ticker.history(period="1d")
            if not df.empty:
                val = float(df['Close'].iloc[-1])
                if not math.isnan(val): return val
        except:
            pass

        return None
    except Exception as e:
        add_log(f"⚠️ [{symbol}] 가격 조회 중 오류: {e}")
        return None

def get_kis_balance():
    if not access_token:
        return 0, 0, []
    path = "/uapi/domestic-stock/v1/trading/inquire-balance"
    url = f"{KIS_URL_BASE}{path}"
    headers = {
        "content-type": "application/json; charset=utf-8",
        "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY,
        "appsecret": KIS_APP_SECRET,
        "tr_id": "VTTC8434R" if "vts" in (KIS_URL_BASE or "") else "TTTC8434R"
    }
    params = {
        "CANO": KIS_ACCOUNT_NUM,
        "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT,
        "AFHR_FLPR_YN": "N",
        "OFL_YN": "",
        "INQR_DVSN": "02",
        "UNPR_DVSN": "01",
        "FUND_STTL_ICLD_YN": "N",
        "FNCG_AMT_AUTO_RDPT_YN": "N",
        "PRCS_DVSN": "01",
        "CTX_AREA_FK100": "",
        "CTX_AREA_NK100": ""
    }
    try:
        res = requests.get(url, headers=headers, params=params)
        if res.status_code == 200:
            data = res.json()
            holdings = data.get('output1', [])
            if 'output2' in data and len(data['output2']) > 0:
                tot_evlu_amt = int(data['output2'][0].get('tot_evlu_amt', 0))
                dnca_tot_amt = int(data['output2'][0].get('dnca_tot_amt', 0)) # 예수금
                return tot_evlu_amt, dnca_tot_amt, holdings
        else:
            add_log(f"❌ KIS 잔고 조회 실패: {res.status_code} - {res.text}")
    except Exception as e:
        add_log(f"🚨 KIS 잔고 조회 에러: {e}")
    return 0, 0, []

def get_binance_balances():
    """바이낸스 전체 잔액 조회 (스테이블코인 + 보유 코인 USD 환산)
    반환: (total_usd, stable_usd, holdings_dict)
    """
    if not BINANCE_API_KEY or not BINANCE_SECRET_KEY:
        return 0.0, 0.0, {}

    timestamp = int(time.time() * 1000)
    query_string = f"timestamp={timestamp}"
    signature = hmac.new(str(BINANCE_SECRET_KEY).encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
    
    # 바이낸스 차단 우회를 위해 여러 엔드포인트 번갈아 시도
    binance_hosts = [
        "https://api.binance.me",      # 아시아 미러
        "https://api.binance.vision",  # 데이터 전용
        "https://api1.binance.com",
        "https://api2.binance.com",
        "https://api3.binance.com",
        "https://api.binance.com"
    ]
    
    headers = {
        'X-MBX-APIKEY': BINANCE_API_KEY,
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7',
        'Referer': 'https://www.binance.com/'
    }

    try:
        res = None
        for host in binance_hosts:
            try:
                account_url = f"{host}/api/v3/account?{query_string}&signature={signature}"
                res = requests.get(account_url, headers=headers, timeout=5)
                if res and res.status_code == 200:
                    break
            except:
                continue

        if res is None or res.status_code != 200:
            err_msg = res.text if res else "Connection Error"
            add_log(f"⚠️ 바이낸스 지갑 조회 실패: {err_msg}")
            return 0.0, 0.0, {}
        
        balances = res.json().get('balances', [])
        total_usd = 0.0
        stable_usd = 0.0
        holdings = {}
        stable_coins = {'USDT', 'USDC', 'FDUSD', 'USD', 'BUSD'}

        # 시세 조회 (Ticker)
        prices = {}
        for host in binance_hosts:
            try:
                price_res = requests.get(f"{host}/api/v3/ticker/price", headers=headers, timeout=5)
                if price_res and price_res.status_code == 200:
                    for p in price_res.json():
                        prices[p['symbol']] = float(p['price'])
                    break
            except:
                continue

        for b in balances:
            asset = str(b['asset'])
            qty = float(b['free']) + float(b['locked'])
            if qty <= 0.00000001:
                continue

            if asset in stable_coins:
                total_usd += qty
                stable_usd += qty
                continue

            # 비 스테이블 코인 가격 환산
            symbol = f"{asset}USDT"
            price_usd = prices.get(symbol)
            
            # 바이낸스 시세 없으면 get_current_price 활용
            if price_usd is None:
                price_usd = get_current_price(asset)

            if price_usd:
                usd_val = qty * price_usd
                if usd_val >= 0.1: 
                    total_usd += usd_val
                    holdings[asset] = {
                        'qty': qty,
                        'usd': usd_val,
                        'price': price_usd,
                        'symbol': f"{asset}-USD"
                    }
            else:
                 # 가격은 몰라도 수량은 기록
                 holdings[asset] = {'qty': qty, 'usd': 0, 'price': 0, 'symbol': f"{asset}-USD"}

        add_log(f"✅ 바이낸스 스팟 조회 성공: 총 ${total_usd:.2f}")
        return total_usd, stable_usd, holdings

    except Exception as e:
        add_log(f"⚠️ 바이낸스 잔액 조회 중 오류 발생: {e}")
        return 0.0, 0.0, {}

# 하위 호환성 유지용 래퍼
def get_binance_balance():
    total, _, _ = get_binance_balances()
    return total


def get_binance_futures_balances():
    """바이낸스 선물(USDT-M) 잔액 및 포지션 가치 조회
    반환: (total_futures_usd, available_usdt, holdings_dict)
    """
    if not BINANCE_API_KEY or not BINANCE_SECRET_KEY:
        return 0.0, 0.0, {}

    timestamp = int(time.time() * 1000)
    query_string = f"timestamp={timestamp}"
    signature = hmac.new(str(BINANCE_SECRET_KEY).encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
    
    # 선물 API용 호스트
    fapi_hosts = [
        "https://fapi.binance.com",
        "https://fapi.binance.me",
        "https://fapi.binance.vision"
    ]
    
    headers = {'X-MBX-APIKEY': BINANCE_API_KEY}
    
    try:
        res = None
        for host in fapi_hosts:
            try:
                account_url = f"{host}/fapi/v2/account?{query_string}&signature={signature}"
                res = requests.get(account_url, headers=headers, timeout=5)
                if res and res.status_code == 200:
                    break
            except:
                continue

        if res is None or res.status_code != 200:
            err_msg = res.text if res else "Connection Error"
            add_log(f"⚠️ 바이낸스 선물 API 조회 실패: {err_msg}")
            return 0.0, 0.0, {}
            
        data = res.json()
        total_margin_balance = float(data.get('totalMarginBalance', 0))
        
        available_usdt = 0.0
        for asset in data.get('assets', []):
            if asset['asset'] == 'USDT':
                available_usdt = float(asset['availableBalance'])
                break
                
        holdings = {}
        for pos in data.get('positions', []):
            amt = float(pos['positionAmt'])
            if amt != 0:
                symbol = pos['symbol']
                if symbol.endswith('USDT'):
                    base_asset = symbol.replace('USDT', '')
                    avg_price = float(pos['entryPrice'])
                    pnl = float(pos['unrealizedProfit'])
                    # 현재가(Mark Price) 역산: pnl = amt * (mark - entry) => mark = pnl/amt + entry
                    mark_price = (pnl / amt) + avg_price if amt != 0 else avg_price
                    
                    holdings[base_asset] = {
                        'qty': abs(amt),
                        'pnl': pnl,
                        'price': avg_price,
                        'mark_price': mark_price,
                        'usd': abs(amt) * mark_price,
                        'side': 'LONG' if amt > 0 else 'SHORT',
                        'leverage': int(pos.get('leverage', 1)),
                        'symbol': f"{base_asset}-USD"
                    }
        
        add_log(f"✅ 바이낸스 선물 조회 성공: 자본 ${total_margin_balance:.2f}")
        return total_margin_balance, available_usdt, holdings
    except Exception as e:
        add_log(f"⚠️ 바이낸스 선물 잔액 조회 중 오류: {e}")
        return 0.0, 0.0, {}
# ==================== 주문 실행 함수 (Trading Commands) ====================

def submit_binance_order(symbol, side, qty, is_futures=False):
    """바이낸스 주문 실행 (현물/선물 통합)"""
    if not BINANCE_API_KEY or not BINANCE_SECRET_KEY:
        add_log("❌ 바이낸스 API 키가 설정되지 않았습니다.")
        return False

    if is_futures:
        try:
            # F_BOT.execute_manual_trade 내부에서 상세 로그를 남기도록 구현되어 있다고 가정
            result = F_BOT.execute_manual_trade(symbol, side)
            if result:
                add_log(f"💸 [바이낸스 선물 {side} 성공] {symbol} {qty} 완료!")
            else:
                add_log(f"❌ [바이낸스 선물 {side} 실패] {symbol}")
            return result
        except Exception as e:
            add_log(f"⚠️ 선물 주문 실패: {e}")
            return False

    # 현물 로직
    clean_symbol = symbol.replace("-USD", "").replace("-", "").upper()
    if not clean_symbol.endswith("USDT") and len(clean_symbol) < 10:
        clean_symbol += "USDT"

    base_url = "https://api.binance.com/api/v3/order"
    timestamp = int(time.time() * 1000)

    if qty <= 0: return False
    qty_str = f"{qty:.8f}".rstrip('0').rstrip('.')

    params = {
        "symbol": clean_symbol,
        "side": side.upper(),
        "type": "MARKET",
        "quantity": qty_str,
        "timestamp": timestamp
    }

    query_string = "&".join([f"{k}={v}" for k, v in sorted(params.items())])
    signature = hmac.new(str(BINANCE_SECRET_KEY).encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()

    url = f"{base_url}?{query_string}&signature={signature}"
    headers = {'X-MBX-APIKEY': BINANCE_API_KEY}

    try:
        res = requests.post(url, headers=headers, timeout=10)
        if res.status_code == 200:
            msg = f"💸 [바이낸스 {side} 성공] {clean_symbol} {qty_str} 완료!"
            add_log(msg)
            send_telegram_message(msg)
            return True
        else:
            add_log(f"❌ [바이낸스 {side} 실패] {clean_symbol}: {res.text}")
            return False
    except Exception as e:
        add_log(f"🚨 [바이낸스 주문 에러] {clean_symbol}: {e}")
        return False

def submit_market_buy_order(symbol, qty):
    """국내 주식 시장가 매수 주문"""
    ticker = symbol.split('.')[0] if '.' in symbol else symbol
    is_vts = "openapivts" in KIS_URL_BASE
    tr_id = "VTTC0802U" if is_vts else "TTTC0802U"
    
    path = "/uapi/domestic-stock/v1/trading/order-cash"
    url = f"{KIS_URL_BASE}{path}"
    headers = {
        "content-type": "application/json",
        "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY, "appsecret": KIS_APP_SECRET,
        "tr_id": tr_id, "custtype": "P"
    }
    body = {
        "CANO": KIS_ACCOUNT_NUM, "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT,
        "PDNO": ticker, "ORD_DVSN": "01", "ORD_QTY": str(int(qty)), "ORD_UNPR": "0"
    }
    try:
        res = requests.post(url, headers=headers, data=json.dumps(body), timeout=10)
        if res.json().get('rt_cd') == '0':
            add_log(f"💸 [국내 매수 성공] {symbol} {int(qty)}주")
            return True
        return False
    except: return False

def submit_market_sell_order(symbol, qty):
    """국내 주식 시장가 매도 주문"""
    ticker = symbol.split('.')[0] if '.' in symbol else symbol
    is_vts = "openapivts" in KIS_URL_BASE
    tr_id = "VTTC0801U" if is_vts else "TTTC0801U"
    
    path = "/uapi/domestic-stock/v1/trading/order-cash"
    url = f"{KIS_URL_BASE}{path}"
    headers = {
        "content-type": "application/json",
        "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY, "appsecret": KIS_APP_SECRET,
        "tr_id": tr_id, "custtype": "P"
    }
    body = {
        "CANO": KIS_ACCOUNT_NUM, "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT,
        "PDNO": ticker, "ORD_DVSN": "01", "ORD_QTY": str(int(qty)), "ORD_UNPR": "0"
    }
    try:
        res = requests.post(url, headers=headers, data=json.dumps(body), timeout=10)
        return res.json().get('rt_cd') == '0'
    except: return False

def submit_overseas_order(symbol, side, qty):
    """해외 주식(미국) 시장가 주문"""
    qty = int(float(qty))
    if qty <= 0: return False
    
    is_vts = "openapivts" in KIS_URL_BASE
    tr_id = "VTTT1002U" if side == "BUY" else "VTTT1001U"
    if not is_vts:
        tr_id = "JTTT1002U" if side == "BUY" else "JTTT1006U"

    path = "/uapi/overseas-stock/v1/trading/order"
    url = f"{KIS_URL_BASE}{path}"
    headers = {
        "Content-Type": "application/json",
        "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY, "appsecret": KIS_APP_SECRET,
        "tr_id": tr_id
    }
    data = {
        "CANO": KIS_ACCOUNT_NUM, "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT,
        "OVRS_EXCG_CD": "NASD", "PDNO": symbol.upper(),
        "ORD_QTY": str(qty), "ORD_DVSN": "00", "ORD_UNPR": "0"
    }
    try:
        res = requests.post(url, headers=headers, data=json.dumps(data), timeout=10)
        if res.status_code == 200:
            add_log(f"🌎 [해외 {side} 성공] {symbol}: {qty}주")
            return True
        return False
    except: return False

 # ==================== 선물 루프 및 API 엔드포인트 ====================

def futures_worker():
    while True:
        try:
            F_BOT.run_strategy_round()
        except: pass
        time.sleep(15)

 # [보충] 선물 루프는 이미 위에서 정의됨



# --- 보조 지표 계산 함수 ---
def get_yf_ticker(sym_str):
    sym_str = str(sym_str)
    if '-' in sym_str or 'USD' in sym_str:
        return sym_str
    if len(sym_str) == 6 and sym_str.isdigit():
        return f"{sym_str}.KS"
    return sym_str

def calculate_rsi(series, period=14):
    """Pandas를 이용한 RSI 계산"""
    try:
        delta = series.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss
        return 100 - (100 / (1 + rs))
    except:
        return series * 0 + 50 # 오류 시 중립값

def calculate_atr(df, period=14):
    """Average True Range 계산 (변동성 측정)"""
    df = df.copy()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    
    high = df['High']
    low = df['Low']
    close = df['Close']
    
    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(window=period).mean()
    return atr

def get_safe_qty(total_assets, current_price, atr_value, is_crypto=False):
    """
    [2% 룰 기반 수량 계산]
    손절가 = 현재가 - (ATR * 2)
    위험금액 = 총자산 * 0.02
    수량 = 위험금액 / (현재가 - 손절가)
    """
    risk_amount = total_assets * 0.02
    stop_loss_dist = atr_value * 2.0
    
    if stop_loss_dist <= 0:
        return 0
        
    qty = risk_amount / stop_loss_dist
    
    # [방어 로직] 바이낸스 최소 주문 금액 ($10) 및 주식 1주 미만 체크
    if is_crypto:
        if qty * current_price < 10:
            return 0
        return round(float(qty), 6)
    
    return int(qty) if qty >= 1 else 0


def calculate_bollinger_bands(series, window=20, num_std=2):
    """볼린저 밴드 계산"""
    try:
        sma = series.rolling(window=window).mean()
        std = series.rolling(window=window).std()
        upper = sma + (num_std * std)
        lower = sma - (num_std * std)
        return upper, lower
    except:
        return series, series

def analyze_advanced_strategy(symbol):
    """
    사용자 요청: 15분봉 기반 RSI, 볼린저 밴드, 거래량 돌파 전략
    - RSI <= 30
    - 가격 <= 볼린저 하단
    - 거래량 > 직전 5개 평균 * 2
    """
    try:
        yf_symbol = get_yf_ticker(symbol)
        # 최근 3일치 15분봉 데이터 (기간은 지표 계산에 충분하도록 설정)
        df = yf.download(yf_symbol, period="5d", interval="15m", progress=False)
        if df is None or df.empty or len(df) < 20:
            return False, 50, 0

        # 데이터 정리 (다중 인덱스 제거 등)
        if hasattr(df, 'columns') and isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        if 'Close' not in df.columns or 'Volume' not in df.columns:
            return False, 50, 0

        close = df['Close']
        volume = df['Volume']

        # 지표 계산
        rsi_series = calculate_rsi(close, 14)
        _, lower_series = calculate_bollinger_bands(close, 20, 2)

        if rsi_series.empty or lower_series.empty:
            return False, 50, 0

        curr_p = float(close.iloc[-1])
        curr_rsi = float(rsi_series.iloc[-1])
        curr_low = float(lower_series.iloc[-1])
        
        # 거래량 급증 확인 (직전 5개 캔들 평균 대조)
        avg_v_series = volume.rolling(window=5).mean()
        if len(avg_v_series) < 2:
            return False, 50, 0
            
        avg_v = avg_v_series.iloc[-2]
        curr_v = volume.iloc[-1]
        v_spike = curr_v > (avg_v * 2) if avg_v > 0 else False

        is_buy = curr_p <= curr_low and curr_rsi <= 30 and v_spike
        return is_buy, curr_rsi, curr_low
    except Exception as e:
        add_log(f"⚠️ [Advanced Strategy Error] {symbol}: {e}")
        return False, 50, 0
    except Exception as e:
        print(f"[{symbol}] Advanced Strategy Error: {e}")
        return False, 50, 0

def analyze_strategy_with_yfinance(symbol):
    ticker_name = get_yf_ticker(symbol)

    try:
        df = yf.download(ticker_name, period="6mo", interval="1d", progress=False)
        if df is None or df.empty:
            add_log(f"⚠️ [yfinance] {ticker_name} 데이터 비어있음")
            return False, 0, 0
    except Exception as e:
        add_log(f"⚠️ [yfinance] {ticker_name} 다운로드 오류: {e}")
        return False, 0, 0
    
    # [Fix] MultiIndex 컬럼 처리
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    
    # 디버깅: 마지막 5줄 확인
    # print(f"DEBUG {ticker_name} Columns: {df.columns.tolist()}")
    # print(f"DEBUG {ticker_name} Tail:\n{df['Close'].tail()}")

    df['SMA_20'] = df['Close'].rolling(window=20).mean()
    df['SMA_60'] = df['Close'].rolling(window=60).mean()
    
    # NaN 정화 (최신 데이터가 NaN인 경우를 대비해 ffill 시도)
    df = df.ffill().dropna(subset=['Close'])
    
    if len(df) < 60:
        # 데이터가 부족하면 60일선 계산 불가하므로 스킵 가능하나, 일단 진행
        pass

    latest = df.iloc[-1]
    
    # 타입 안정성을 위해 float 캐스팅 보강
    try:
        sma20 = float(latest['SMA_20'])
        sma60 = float(latest['SMA_60'])
        current_px = float(latest['Close'])
        
        # NaN 체크
        if math.isnan(sma20) or math.isnan(sma60) or math.isnan(current_px):
            return False, 0, 0
            
    except (IndexError, TypeError, KeyError):
        return False, 0, 0
    
    is_buy_signal = sma20 > sma60 and current_px < sma20
    return is_buy_signal, sma20, sma60

def is_market_open(symbol):
    """종목별(한국/미국/코인)로 현재 장이 열려있는지 판단"""
    now = get_kst_now()
    sym = str(symbol).upper()
    
    # 1. 코인은 24시간
    is_crypto = '-' in sym or 'USD' in sym
    if is_crypto:
        return True
        
    # 2. 한국 주식 (6자리 숫자 혹은 .KS/.KQ)
    is_kr_stock = (sym.isdigit() and len(sym) == 6) or '.KS' in sym or '.KQ' in sym
    
    if is_kr_stock:
        if now.weekday() >= 5: # 토, 일 휴장
            return False
        market_start = now.replace(hour=9, minute=0, second=0, microsecond=0)
        market_end = now.replace(hour=15, minute=30, second=0, microsecond=0)
        return market_start <= now <= market_end

    # 3. 미국 주식 (기타 알파벳 티커)
    # 서머타임/윈터타임 및 뉴욕 현지 시간(09:30 ~ 16:00)을 정확히 연동하기 위해 pytz 사용
    try:
        import pytz
        ny_tz = pytz.timezone('America/New_York')
        ny_time = now.astimezone(ny_tz)
        
        # 뉴욕 기준 토요일, 일요일은 휴장
        if ny_time.weekday() >= 5:
            return False
            
        # 뉴욕 기준 정규장 시간: 09:30 ~ 16:00
        market_start = ny_time.replace(hour=9, minute=30, second=0, microsecond=0)
        market_end = ny_time.replace(hour=16, minute=0, second=0, microsecond=0)
        return market_start <= ny_time <= market_end
    except Exception as e:
        # pytz가 없거나 문제 발생 시 기존 대략적 KST 오프셋 방식 폴백 (22:30 ~ 05:00)
        if now.weekday() >= 5 and now.hour >= 6: 
            return False
        current_time_val = now.hour * 100 + now.minute
        if (current_time_val >= 2230) or (current_time_val <= 500):
            if now.weekday() == 6 and current_time_val < 2230:
                return False
            return True
        return False

def check_market_regimes():
    """시장 전체의 건강 상태 체크 (60일 이평선 기반) - 안전 장치 강화"""
    try:
        # 코스피와 비트코인을 시장 지표로 사용
        kospi = None
        btc = None
        
        # 1. 코스피 데이터 수집 (최대 2번 시도)
        for _ in range(2):
            try:
                temp_df = yf.Ticker("^KS11").history(period="100d")
                if temp_df is not None and not temp_df.empty:
                    kospi = temp_df
                    break
            except:
                time.sleep(1)
            
        # 2. 비트코인 데이터 수집 (최대 2번 시도)
        for _ in range(2):
            try:
                temp_df = yf.Ticker("BTC-USD").history(period="100d")
                if temp_df is not None and not temp_df.empty:
                    btc = temp_df
                    break
            except:
                time.sleep(1)

        
        # 데이터가 있고, 필요한 컬럼('Close')이 존재하는지 엄격히 체크
        if kospi is not None and not kospi.empty and 'Close' in kospi.columns and \
           btc is not None and not btc.empty and 'Close' in btc.columns:
            
            # 이평선 계산 시 충분한 데이터(60일분 이상)가 있는지 확인
            if len(kospi) >= 60 and len(btc) >= 60:
                k_sma60 = kospi['Close'].rolling(window=60).mean().iloc[-1]
                k_curr = kospi['Close'].iloc[-1]
                b_sma60 = btc['Close'].rolling(window=60).mean().iloc[-1]
                b_curr = btc['Close'].iloc[-1]
                
                # 계산된 결과가 숫자인지(NaN이 아닌지) 체크
                if not (math.isnan(k_sma60) or math.isnan(b_sma60) or math.isnan(k_curr) or math.isnan(b_curr)):
                    is_k_good = k_curr > k_sma60
                    is_b_good = b_curr > b_sma60
                    
                    with data_lock:
                        MONITOR_DATA["market_regime"] = {
                            "kospi": "Good ☀️" if is_k_good else "Bad ⛈️",
                            "btc": "Good ☀️" if is_b_good else "Bad ⛈️"
                        }
                    return is_k_good, is_b_good
        
        add_log("⚠️ 시장 지표 분석 데이터 부족 또는 수집 실패. 보수적 모드로 전환합니다.")
    except Exception as e:
        add_log(f"⚠️ 시장지수 체크 중 시스템 오류: {e}")
    
    # 데이터 조회 실패 시 '안전하지 않음(False)'으로 반환하여 무리한 매수 방지
    return False, False


def run_trading_bot(is_stock_open=True):
    add_log("🤖 데이터 스캔 시작" + (" (주미/코인 포함)" if is_stock_open else " (코인 전용)"))
    with data_lock:
        MONITOR_DATA["last_scanned"] = datetime.now().strftime('%H:%M:%S')
    
    new_stocks_data: List[Dict[str, Any]] = []
    
    # iteration 시 딕셔너리 변경 오류 방지용 copy
    with data_lock:
        stocks_to_scan = list(TARGET_STOCKS.items())

    # 1. 시장 환경 필터링 (Market Regime Filter) - ⛈️ 비 올 땐 쉰다!
    is_k_good, is_b_good = check_market_regimes()

    for symbol, name in stocks_to_scan:
        sym_str = str(symbol).upper()
        # 코인 판별 로직 (더 엄격하게: -USD가 있거나, KOREAN_TICKER_MAP의 암호화폐 섹션 결과물인 경우)
        is_crypto = '-' in sym_str or 'USD' in sym_str
        
        # 1. 종목별 장 오픈 여부 체크
        is_open = is_market_open(sym_str)
        market_ok = is_b_good if is_crypto else is_k_good
        
        # 주식 시장이 닫힌 경우에도 대시보드 표시를 위해 가격은 항상 가져옵니다 (주문만 제한)
        market_suffix = " (휴장)" if not is_open else ""

        try:
            current_price = get_current_price(sym_str)
            if not current_price:
                new_stocks_data.append({"symbol": sym_str, "name": name, "price": "-", "sma20": "-", "signal": "조회 실패", "desc": "API/토큰오류", "held_qty": 0, "held_val": 0, "type": "coin" if is_crypto else "stock"})
                continue

            # 전략 분석 (일봉 기준)
            daily_signal, sma20, sma60 = analyze_strategy_with_yfinance(sym_str)
            
            # ATR 및 자금 관리용 데이터 취득
            yf_ticker = get_yf_ticker(sym_str)
            df_hist = yf.download(yf_ticker, period="1mo", interval="1d", progress=False)
            if not df_hist.empty:
                atr_series = calculate_atr(df_hist)
                curr_atr = float(atr_series.iloc[-1])
            else:
                curr_atr = 0

            # 고급 전략 (15분봉 단기 과매도) 추가 분석
            adv_signal, curr_rsi, curr_low = analyze_advanced_strategy(sym_str)
            
            # 2. 다중 시간프레임 교차 검증 (HTF Trend Confirmation)
            # 일봉이 상승 추세(daily_signal)이면서 15분봉이 과매도(adv_signal)를 탈출할 때만 매수
            signal = False
            if daily_signal and adv_signal:
                signal = True
                add_log(f"🎯 [{name}] 다중 시간프레임(일봉+15분봉) 동시 상방 합치! 확률 높은 자리입니다.")
            elif adv_signal:
                add_log(f"⚖️ [{name}] 15분봉 과매도이나 일봉 추세가 불분명하여 매수 대기합니다.")

            status_text = "매수 타점✅" if signal else "관망"
            if adv_signal:
                status_text = "🔥과매도반등(15m)✅"
            elif curr_rsi < 35:
                status_text += f" (RSI:{curr_rsi:.0f} 저평가)"
            
            # 통화 단위 결정
            # 1. 코인 -> $
            # 2. 미국 주식 (숫자가 아니고6자리가 아님) -> $
            # 3. 한국 주식 (숫자 6자리) -> 원
            is_us_stock = not is_crypto and not (sym_str.isdigit() and len(sym_str) == 6) and not ('.KS' in sym_str or '.KQ' in sym_str)
            p_unit = "$" if (is_crypto or is_us_stock) else "원"
            
            # NaN 체크 후 로깅
            if is_crypto:
                price_log = f"{current_price:,.2f}" if not math.isnan(current_price) else "-"
                sma_log = f"{sma20:,.2f}" if not math.isnan(sma20) else "-"
            else:
                price_log = f"{int(current_price):,}" if not math.isnan(current_price) else "-"
                sma_log = f"{int(sma20):,}" if not math.isnan(sma20) else "-"
            
            add_log(f"[{name}] 현재가:{price_log}{p_unit} | 20일선:{sma_log}{p_unit} | 타점여부: {status_text}")
            
            # --- 트레일링 스탑 로직 (매도 감시) ---
            holding = None
            with data_lock:
                holding = HOLDINGS.get(sym_str)

            if holding:
                entry_px = holding["entry_price"]
                # 최고가 갱신
                if current_price > holding["highest_price"]:
                    with data_lock:
                        holding["highest_price"] = current_price
                    save_state() # 최고가 갱신 시 상태 저장
                
                h_price = holding["highest_price"]
                profit_rate = (h_price - entry_px) / entry_px
                
                # [수정] 대시보드 설정값 연동
                config = MONITOR_DATA["autotrade_config"]
                # 3% 대신 설정된 익절값의 60% 지점에서 트레일링 활성 (예시 전략)
                # 혹은 익절값 자체를 타겟으로 사용 가능. 여기서는 설정된 take_profit_pct 활용
                activation_rate = config["take_profit_pct"] / 100.0  
                # 고점 대비 하락 허용치 (손절값의 절반 정도로 동적 설정 가능 혹은 고정)
                trailing_rate = 0.015   
                
                # 1. 활성화 여부 체크
                if not holding["is_active"] and profit_rate >= activation_rate:
                    holding["is_active"] = True
                    act_msg = f"🔥 [{name}] 트레일링 스탑 활성화! (목표 {config['take_profit_pct']}% 돌파)"
                    add_log(act_msg)
                    send_telegram_message(act_msg)
                
                # [새 기능] 3. 분할 기술 (Scaling Out) - 5% 수익 시 절반 익절!
                profit_pct = (current_price - entry_px) / entry_px
                if profit_pct >= 0.05 and not holding.get("half_sold", False):
                    original_qty = holding.get("safe_qty", 0)
                    half_qty = original_qty * 0.5
                    if half_qty > 0:
                        add_log(f"💰 [{name}] 수익률 5% 돌파! 절반 익절을 실행합니다. (심리적 안정)")
                        if not is_crypto:
                            submit_market_sell_order(sym_str, half_qty)
                        else:
                            submit_binance_order(sym_str, "SELL", half_qty)
                        
                        with data_lock:
                            HOLDINGS[sym_str]["half_sold"] = True
                            HOLDINGS[sym_str]["safe_qty"] -= half_qty # 남은 수량 갱신
                        save_state() # 절반 익절 상태 저장

                # 2. 매도 트리거 체크
                if holding["is_active"]:
                    stop_price = h_price * (1 - trailing_rate)
                    if current_price <= stop_price:
                        final_profit = (current_price - entry_px) / entry_px
                        sell_msg = (f"🚨 [{name}] 트레일링 스탑 매도 트리거!\n"
                                   f"기록 고점: {h_price:,.0f}{p_unit}\n"
                                   f"현재 가격: {current_price:,.0f}{p_unit}\n"
                                   f"최종 수익: {final_profit*100:.2f}%")
                        add_log(sell_msg)
                        send_telegram_message(sell_msg)
                        # 실제 실전 매도 주문 실행
                        if config["is_active"]:
                            qty_to_sell = holding.get("safe_qty", 0)
                            if qty_to_sell > 0:
                                if is_crypto:
                                    submit_binance_order(sym_str, "SELL", qty_to_sell)
                                elif (sym_str.isdigit() and len(sym_str) == 6) or ('.KS' in sym_str) or ('.KQ' in sym_str):
                                    submit_market_sell_order(sym_str, qty_to_sell)
                                else:
                                    # 해외 주식 매도
                                    submit_overseas_order(sym_str, "SELL", qty_to_sell)
                            else:
                                add_log(f"⚠️ [{name}] 매도 시그널이나 기록된 수량이 없습니다.")
                        
                        with data_lock:
                            HOLDINGS.pop(sym_str, None)
                        save_state() # 전량 매매 후 상태 저장

                
                # 보조 지표 등에 상태 추가 표시 가능
                status_text += f" (보유 중: {((current_price-entry_px)/entry_px)*100:+.1f}%)"

            # [수정] 보유 수량 및 금액 계산 로직 추가
            h_qty = 0
            h_val = 0
            with data_lock:
                balance = MONITOR_DATA.get("balance", {})
                if is_crypto:
                    clean_asset = sym_str.replace("-USD","").replace("USDT","")
                    coin_info = balance.get("coin_holdings", {}).get(clean_asset, {})
                    h_qty = float(coin_info.get("qty", 0)) if coin_info else 0
                    h_val = float(coin_info.get("usd", 0)) if coin_info else 0
                else:
                    kis_holdings = balance.get("kis_holdings", [])
                    clean_pdno = sym_str.replace(".KS", "").replace(".KQ", "")
                    # pdno(종목번호)로 찾기
                    kis_info = next((h for h in kis_holdings if h.get("pdno") == clean_pdno), None)
                    if kis_info:
                        h_qty = int(kis_info.get("hldg_qty", 0))
                        h_val = int(kis_info.get("evlu_amt", 0))

            new_stocks_data.append({
                "symbol": sym_str,
                "name": name,
                "price": f"{price_log}{p_unit}",
                "sma20": f"{sma_log}{p_unit}",
                "signal": status_text,
                "desc": "🔥강력 신호" if (signal and adv_signal) else ("상승장눌림목" if signal else ("과매도반등" if adv_signal else ("홀딩 중" if holding else "일반"))),
                "held_qty": h_qty,
                "held_val": h_val,
                "type": "coin" if is_crypto else "stock"
            })
            
            # 4. 종목수 제한 및 시장 필터 적용 후 매수 실행
            if signal and not holding:
                # 시장 필터 체크
                if not market_ok:
                    add_log(f"⛈️ [{name}] 매수 시그널이나 시장 인덱스가 하락장(60일선 아래)이므로 패스합니다.")
                    continue
                    
                # 보유 종목수 체크
                max_pos = MONITOR_DATA["autotrade_config"].get("max_positions", 5)
                if len(HOLDINGS) >= max_pos:
                    add_log(f"🚫 [비중 조절] 현재 {len(HOLDINGS)}개 종목 보유 중으로 신규 진입을 제한합니다.")
                    continue

                # [자금 관리 적용] 총 자산 대비 2% 리스크 계산
                kis_tot = MONITOR_DATA["balance"].get("kis_tot", 0)
                binance_usd = MONITOR_DATA["balance"].get("binance_usd", 0)
                total_krw = kis_tot + (binance_usd * 1400)
                
                ref_balance = total_krw / 1400.0 if is_crypto else total_krw
                safe_qty = get_safe_qty(ref_balance, current_price, curr_atr, is_crypto=is_crypto)
                
                if safe_qty <= 0:
                    add_log(f"⚠️ [{name}] 매수 신호이나 리스크 대비 수량이 너무 적습니다.")
                    continue

                # [새 기능] 3. 분할 기술 (Scaling In) - 일단 절반(50%)만 진입
                first_qty = safe_qty * 0.5 if not is_crypto else round(safe_qty * 0.5, 6)
                
                alert_msg = (f"🚀 [전략적 자동매수]\n종목명: {name}\n"
                             f"가격: {price_log}{p_unit}\n"
                             f"비중: 리스크 2% 중 1% 우선 진입 (분할 매수)\n"
                             f"수량: {first_qty}{'주' if not is_crypto else '개'}")
                add_log(alert_msg)
                send_telegram_message(alert_msg)
                
                # 보유 관리 등록 (분할 매수 상태 기록)
                with data_lock:
                    HOLDINGS[sym_str] = {
                        "name": name,
                        "entry_price": current_price,
                        "highest_price": current_price,
                        "is_active": False,
                        "atr": curr_atr,
                        "safe_qty": first_qty,
                        "half_sold": False
                    }

                # 실제 주문 실행 (장이 열려있을 때만)
                if not is_open:
                    add_log(f"💤 [{name}] 매수 타이밍이나 현재 장이 닫혀있습니다. ({sym_str})")
                    continue

                config = MONITOR_DATA["autotrade_config"]
                is_target = (sym_str in config["assets"]) or (name in config["assets"])
                
                if config["is_active"] and is_target:
                    if is_crypto:
                        submit_binance_order(sym_str, "BUY", first_qty)
                    elif (sym_str.isdigit() and len(sym_str) == 6) or ('.KS' in sym_str) or ('.KQ' in sym_str):
                        submit_market_buy_order(sym_str, first_qty)
                    else:
                        # 해외 주식 매수
                        submit_overseas_order(sym_str, "BUY", first_qty)
                else:
                    add_log(f"📢 [{name}] 매수 포착 (자동매매 비활성)")
                
                save_state() # 신규 매수 데이터 저장
                
        except Exception as e:
            add_log(f"❌ {name} 분석 오류: {e}")
        time.sleep(1)
        
    with data_lock:
        MONITOR_DATA["stocks"] = new_stocks_data

def bot_loop():
    """백그라운드로 돌아가는 주식 자동매매 스레드"""
    time.sleep(2) # 서버 부팅 대기
    add_log("🚀 주식 퀀트 자동화 봇 시스템 부팅 시작")
    add_log("====================================")
    
    # 🎨 마스코트 '아를로'와 함께 시작 인사 및 로드 시각화 리포트
    if os.path.exists("assets/arlo_mascot.png"):
        send_telegram_photo("assets/arlo_mascot.png", "🚀 안티그래비티 클라우드 봇이 업데이트 및 재가동되었습니다!\n안녕하세요! 저는 여러분의 트레이딩 도우미 '아를로(Arlo)'예요. 🤖✨")
    else:
        send_telegram_message("🚀 안티그래비티 클라우드 봇이 업데이트 및 재가동되었습니다! (Arlo 마스코트 로드 실패)")

    get_access_token()
    load_state() # 🚀 저장된 이전 거래 상태(보유 종목 등) 복구
    send_portfolio_chart() # 📊 시작 시 시각화 리포트 전송
    
    while True:
        try:
            # 🔄 KIS 토큰 만료 갱신 (20시간마다)
            if time.time() - access_token_updated_at > 20 * 3600:
                add_log("🔄 KIS 보안 토큰이 만료되어 자동 갱신을 진행합니다.")
                get_access_token()

            is_k_open = is_market_open("005930") # 한국 대표 종목으로 오픈 여부 체크
            MONITOR_DATA["is_market_open"] = is_k_open
            
            run_trading_bot(is_k_open)
            
            # [수정] 선물 전략은 이제 전용 futures_worker에서 15초마다 실행되므로 여기서는 제거합니다.
            
            if is_k_open:
                add_log("✅ 라운드 종료, 15초 대기")
            else:
                add_log("💤 주식 휴장 중 (코인/미국주식 스캔 지속), 15초 대기")
                
            # 매 라운드 잔고 업데이트
            kis_data = safe_api_call(get_kis_balance, max_retries=2)
            spot_data = safe_api_call(get_binance_balances, max_retries=2)
            futures_data = safe_api_call(get_binance_futures_balances, max_retries=2)

            coin_holdings = {}
            with data_lock:
                if kis_data:
                    kis_tot, kis_cash, kis_holdings = kis_data
                    MONITOR_DATA["balance"].update({
                        "kis_tot": kis_tot,
                        "kis_cash": kis_cash,
                        "kis_holdings": kis_holdings
                    })
                
                # 바이낸스 현물 + 선물 통합
                b_total_usd = 0.0
                b_cash = 0.0
                
                if spot_data:
                    b_total_usd += spot_data[0]
                    b_cash += spot_data[1]
                    coin_holdings.update(spot_data[2])
                
                if futures_data:
                    b_total_usd += futures_data[0]
                    b_cash += futures_data[1]
                    # 선물 포지션도 코인 홀딩스에 병합
                    for asset, info in futures_data[2].items():
                        if asset in coin_holdings:
                            # 이미 현물이 있다면 수량 합산 (사이드 무시하고 일단 가치 합산)
                            coin_holdings[asset]['qty'] += info['qty']
                            coin_holdings[asset]['usd'] += info['usd']
                        else:
                            coin_holdings[asset] = info
                
                if spot_data or futures_data:
                    MONITOR_DATA["balance"].update({
                        "binance_usd": b_total_usd,
                        "binance_cash": b_cash,
                        "coin_holdings": coin_holdings
                    })

            # 보유 코인을 TARGET_STOCKS 및 MONITOR_DATA 에 자동 등록
            has_new_target = False
            for asset, info in coin_holdings.items():
                yf_sym = info.get('symbol', f'{asset}-USD')
                if yf_sym not in TARGET_STOCKS:
                    TARGET_STOCKS[yf_sym] = asset
                    add_log(f"📌 [자동 등록] 보유 코인 {asset} ({yf_sym}) 모니터링 추가")
                    has_new_target = True

            if has_new_target:
                save_state() # 신규 종목 추가 시 즉각 상태 저장

            time.sleep(15)
        except Exception as e:
            add_log(f"⚠️ 봇 루프 오류: {e}")
            time.sleep(10)

# ==================== FastAPI 및 API 엔드포인트 ====================
app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


class AddStockRequest(BaseModel):
    symbol: str

class AutoTradeSettingsRequest(BaseModel):
    is_active: bool
    assets: List[str]
    allocation_pct: int
    take_profit_pct: float
    stop_loss_pct: float
    strategy: str

class FuturesSettingsRequest(BaseModel):
    is_active: bool
    symbol: str
    leverage: int
    margin_mode: str
    order_size_pct: int
    risk_reward_ratio: float
    timeframe: str

class TradeRequest(BaseModel):
    symbol: str
    action: str
    qty: float = 0
    amount: float = 0
    percentage: int = 0
    price: float = 0

class FuturesTradeRequest(BaseModel):
    side: str
    symbol: str
    type: str = 'MARKET'
    qty: float = 0
    amount: float = 0
    price: float = 0
    percentage: int = 0
    use_tp_sl: bool = False
    tp_pct: float = 0
    sl_pct: float = 0
    margin_mode: str = 'ISOLATED'
    leverage: int = 10

@app.get("/", response_class=HTMLResponse)
def index():
    return FileResponse("static/index.html")

@app.get("/api/logs")
def get_logs():
    return {"logs": SYSTEM_LOGS}

@app.get("/api/data")
def get_data():
    return {
        "status": MONITOR_DATA,
        "logs": SYSTEM_LOGS
    }

@app.get("/api/test_telegram")
def test_telegram():
    send_telegram_message("📢 [테스트] 트레이딩 봇 텔레그램 연결 확인!")
    return {"status": "sent", "msg": "Check logs/telegram"}

@app.post("/api/add_stock")
def add_new_stock(req: AddStockRequest):
    raw_s = req.symbol.strip()
    
    # 1. 한글 매핑 및 티커 결정 (대소문자 무시 + 부분 일치 지원)
    yf_sym = None
    
    # 1-1. 정확히 일치하는 경우 (우선순위 높음)
    matched_ticker = KOREAN_TICKER_MAP.get(raw_s) or KOREAN_TICKER_MAP.get(raw_s.upper())
    
    # 1-2. 부분 일치 검색 (정확한 일치가 없을 경우)
    if not matched_ticker:
        for k, v in KOREAN_TICKER_MAP.items():
            if raw_s in k or (raw_s.upper() in k.upper()):
                matched_ticker = v
                break
    
    if matched_ticker:
        yf_sym = matched_ticker.upper()
    else:
        yf_sym = raw_s.upper()

    # 초기 이름 설정 (TICKER_TO_KOR에 등록되어 있으면 사용)
    name = TICKER_TO_KOR.get(yf_sym, raw_s)
    
    if not yf_sym:
        return {"status": "error", "msg": "Empty symbol"}

    price_str = "조회 대기"
    exchange_info = ""

    # 2. 한국 주식 (6자리 숫자) 처리
    if yf_sym.isdigit() and len(yf_sym) == 6:
        found_korean = False
        for suffix in [".KS", ".KQ"]:
            candidate = yf_sym + suffix
            try:
                tk = yf.Ticker(candidate)
                hp = tk.history(period="1d")
                if not hp.empty:
                    yf_sym = candidate
                    # 최종 티커 결정 후 한글 이름 재확인
                    name = TICKER_TO_KOR.get(yf_sym, TICKER_TO_KOR.get(yf_sym.split('.')[0], name))
                    exchange_info = "KOSPI" if suffix == ".KS" else "KOSDAQ"
                    price_val = float(hp['Close'].iloc[-1])
                    price_str = f"₩{int(price_val):,}" 
                    found_korean = True
                    break
            except Exception:
                continue
        if not found_korean:
            return {"status": "error", "msg": f"[{yf_sym}] 존재하지 않는 종목입니다."}

    # 3. 코인 혹은 해외주식 처리
    if not yf_sym.endswith(".KS") and not yf_sym.endswith(".KQ"):
        # 코인이거나 일반 티커인 경우
        if '-' not in yf_sym and len(yf_sym) <= 5:
            candidate = f"{yf_sym}-USD"
            try:
                tk = yf.Ticker(candidate)
                hp = tk.history(period="1d")
                if not hp.empty:
                    yf_sym = candidate
                    exchange_info = "CRYPTO"
                    price_val = float(hp['Close'].iloc[-1])
                    price_str = f"${price_val:,.2f}"
                else:
                    # 해외 주식 시도
                    tk = yf.Ticker(yf_sym)
                    hp = tk.history(period="1d")
                    if not hp.empty:
                        exchange_info = "US STOCK"
                        price_val = float(hp['Close'].iloc[-1])
                        price_str = f"${price_val:,.2f}"
                    else:
                        return {"status": "error", "msg": "종목을 찾을 수 없습니다."}
            except Exception:
                return {"status": "error", "msg": "조회 중 오류 발생"}
        else:
            # 직접 입력한 티커 (BTC-USD 등)
            try:
                tk = yf.Ticker(yf_sym)
                hp = tk.history(period="1d")
                if not hp.empty:
                    exchange_info = "EXTERNAL"
                    price_val = float(hp['Close'].iloc[-1])
                    price_str = f"${price_val:,.2f}"
                else:
                    return {"status": "error", "msg": "종목 정보 없음"}
            except Exception:
                return {"status": "error", "msg": "조회 실패"}

    # 최종 이름 재확인 (TICKER_TO_KOR에 최종 결정된 yf_sym이 있을 수 있음)
    name = TICKER_TO_KOR.get(yf_sym, name)

    # 4. 최종적으로 등록
    with data_lock:
        TARGET_STOCKS[yf_sym] = name
        new_stock_data = {
            "name": name,
            "symbol": yf_sym,
            "price": price_str,
            "sma20": "-",
            "signal": "분석 대기",
            "desc": f"{exchange_info} 스캔 대기",
            "type": "coin" if exchange_info == "CRYPTO" or "-USD" in yf_sym else "stock"
        }
        stocks_list = MONITOR_DATA.get("stocks", [])
        # 중복 제거 후 추가
        MONITOR_DATA["stocks"] = [s for s in stocks_list if s.get("symbol") != yf_sym]
        MONITOR_DATA["stocks"].append(new_stock_data)

    add_log(f"✅ [종목 추가] {name} ({yf_sym}) 등록 완료!")
    save_state() # 종목 추가 시 상태 저장
    return {"status": "success", "name": name, "symbol": yf_sym}

class RemoveStockRequest(BaseModel):
    symbol: str

@app.post("/api/remove_stock")
def remove_stock(req: RemoveStockRequest):
    sym = req.symbol.strip().upper()
    removed = False
    with data_lock:
        if sym in TARGET_STOCKS:
            name = TARGET_STOCKS.pop(sym)
            add_log(f"🗑️ [종목 삭제] {name} ({sym}) 모니터링 목록에서 제거")
            removed = True
        stocks_list = MONITOR_DATA.get("stocks", [])
        MONITOR_DATA["stocks"] = [s for s in stocks_list if s.get("symbol") != sym]
    
    save_state() # 종목 삭제 시 상태 저장
    return {"status": "success", "symbol": sym}

@app.post("/api/settings/autotrade")
def save_autotrade_settings(req: AutoTradeSettingsRequest):
    with data_lock:
        MONITOR_DATA["autotrade_config"] = {
            "is_active": req.is_active,
            "assets": req.assets,
            "allocation_pct": req.allocation_pct,
            "take_profit_pct": req.take_profit_pct,
            "stop_loss_pct": req.stop_loss_pct,
            "strategy": req.strategy
        }
    status_str = "활성" if req.is_active else "비활성"
    add_log(f"⚙️ [설정 저장] 자동매매 {status_str} | 타겟: {len(req.assets)}개 | 비중: {req.allocation_pct}%")
    save_state() # 설정 값 변경 시 상태 저장
    return {"status": "success"}

@app.post("/api/settings/futures")
def save_futures_settings_api(req: FuturesSettingsRequest):
    with data_lock:
        MONITOR_DATA["binance_futures_config"].update({
            "is_active": req.is_active,
            "symbol": req.symbol,
            "leverage": req.leverage,
            "margin_mode": req.margin_mode,
            "order_size_pct": req.order_size_pct,
            "risk_reward_ratio": req.risk_reward_ratio,
            "timeframe": req.timeframe
        })
    F_BOT.setup_exchange(req.symbol, req.leverage, req.margin_mode)
    status_str = "활성" if req.is_active else "비활성"
    add_log(f"⚙️ [선물 설정 저장] {req.symbol} | {status_str} | {req.leverage}x | {req.margin_mode}")
    save_state()
    return {"status": "success"}

@app.post("/api/trade")
def manual_trade_api(req: TradeRequest):
    symbol = req.symbol.strip().upper()
    action = "BUY" if "매수" in req.action else "SELL"
    qty = req.qty or 0
    amount = req.amount or 0
    percentage = req.percentage or 0
    
    try:
        current_price = get_current_price(symbol)
        if not current_price:
            return {"status": "error", "msg": "가격을 가져올 수 없습니다."}

        # 수량 계산 (금액 또는 퍼센트 기반)
        if qty <= 0:
            if percentage > 0:
                is_crypto = '-' in symbol or 'USD' in symbol
                if is_crypto:
                    _, avail, _ = get_binance_balances()
                    qty = (avail * (percentage / 100.0)) / current_price
                else:
                    _, avail, _ = get_kis_balance()
                    qty = (avail * (percentage / 100.0)) / current_price
            elif amount > 0:
                qty = amount / current_price

        if qty <= 0:
            return {"status": "error", "msg": "수량이 0입니다. (잔고 부족 또는 입력 오류)"}

        # 주문 실행
        res = False
        is_crypto = '-' in symbol or 'USD' in symbol
        if is_crypto:
            res = submit_binance_order(symbol, action, qty)
        elif (symbol.isdigit() and len(symbol) == 6) or ('.KS' in symbol) or ('.KQ' in symbol):
            if action == "BUY":
                res = submit_market_buy_order(symbol, qty)
            else:
                res = submit_market_sell_order(symbol, qty)
        else:
            # 해외 주식
            res = submit_overseas_order(symbol, action, qty)

        if res:
            return {"status": "success", "msg": f"{symbol} {action} 주문 성공"}
        else:
            return {"status": "error", "msg": "주문 처리에 실패했습니다. (장마감 또는 권한문제)"}
            
    except Exception as e:
        return {"status": "error", "msg": str(e)}

@app.post("/api/trade/futures")
def manual_futures_trade_api(req: FuturesTradeRequest):
    side = req.side.upper() # LONG or SHORT
    symbol = req.symbol.strip().upper()
    try:
        res = F_BOT.execute_manual_trade(
            symbol, 
            side, 
            order_type=req.type,
            qty=req.qty, 
            amount=req.amount, 
            price=req.price,
            percentage=req.percentage,
            use_tp_sl=req.use_tp_sl,
            tp_pct=req.tp_pct,
            sl_pct=req.sl_pct,
            margin_mode=req.margin_mode,
            leverage=req.leverage
        )
        return res
    except Exception as e:
        return {"status": "error", "msg": str(e)}

# --- [추가] 트레일링 스탑 백테스트 엔진 (사용자 제안 로직 통합) ---
class TrailingStopBotBacktest:
    def __init__(self, entry_price, activation_rate=0.03, trailing_rate=0.015):
        self.entry_price = entry_price                  # 매수가
        self.highest_price = entry_price                # 최고점 (초기값은 매수가)
        self.activation_rate = activation_rate          # 트레일링 스탑 발동 조건 (예: 3% = 0.03)
        self.trailing_rate = trailing_rate              # 고점 대비 하락 허용치 (예: 1.5% = 0.015)
        self.stop_price = 0                             # 계산된 매도 기준선
        self.is_active = False                          # 트레일링 스탑 발동 여부

def run_trailing_stop_backtest(df, entry_price, activation_rate, trailing_rate):
    """
    df: yfinance에서 가져온 데이터프레임 (High, Low, Close 컬럼 포함)
    """
    bot = TrailingStopBotBacktest(entry_price=entry_price, 
                                 activation_rate=activation_rate, 
                                 trailing_rate=trailing_rate)
    
    sell_price = 0
    is_sold = False
    sell_time = None

    # 데이터를 시간 순서대로 한 줄씩 시뮬레이션
    for index, row in df.iterrows():
        current_high = float(row['High'])
        current_low = float(row['Low'])
        
        # 1. 고점 갱신 (해당 봉의 고가 기준)
        if current_high > bot.highest_price:
            bot.highest_price = current_high

        # 2. 발동 조건 확인
        profit_rate = (bot.highest_price - bot.entry_price) / bot.entry_price
        if not bot.is_active and profit_rate >= bot.activation_rate:
            bot.is_active = True

        # 3. 매도 감시 (저가가 손절선을 터치했는지 확인)
        if bot.is_active:
            bot.stop_price = bot.highest_price * (1 - bot.trailing_rate)
            if current_low <= bot.stop_price:
                sell_price = bot.stop_price 
                is_sold = True
                sell_time = index.strftime('%Y-%m-%d %H:%M')
                break

    fee_rate = 0.001 # 0.1% 수수료 가정
    if is_sold:
        net_return = ((sell_price - entry_price) / entry_price) - (fee_rate * 2)
        return {"status": "SOLD ✅", "time": sell_time, "sell_price": sell_price, "return": round(net_return * 100, 2)}
    else:
        final_price = float(df['Close'].iloc[-1])
        net_return = ((final_price - entry_price) / entry_price) - fee_rate
        return {"status": "HOLD (진행중)", "time": "N/A", "sell_price": final_price, "return": round(net_return * 100, 2)}

@app.get("/api/backtest")
def api_backtest(symbol: str, days: int = 1, activation: float = 0.03, trailing: float = 0.015):
    """최근 n일간의 1분봉 데이터를 가져와 트레일링 스탑 시뮬레이션 실행"""
    try:
        sym = symbol.strip().upper()
        # 코인의 경우 -USD 추가
        if len(sym) <= 5 and sym.isalpha() and "-" not in sym:
            sym += "-USD"
            
        tk = yf.Ticker(sym)
        # 1분봉 데이터 가져오기 (기간 : 1d, 5d, 7d 가능)
        period_str = f"{days}d" if days in [1, 5, 7] else "1d"
        df = tk.history(period=period_str, interval="1m")
        
        if df.empty:
            return {"status": "error", "msg": "데이터를 불러올 수 없습니다. 심볼을 확인하세요."}
            
        entry_price = float(df['Open'].iloc[0])
        test_result = run_trailing_stop_backtest(df, entry_price, activation, trailing)
        
        return {
            "symbol": sym,
            "period": period_str,
            "entry_price": entry_price,
            "activation": activation,
            "trailing": trailing,
            "result": test_result
        }
    except Exception as e:
        return {"status": "error", "msg": str(e)}

@app.get("/api/stocks")
def list_stocks():
    return {"stocks": MONITOR_DATA.get("stocks", []), "total": len(TARGET_STOCKS)}

CHART_CACHE = {}

@app.get("/api/chart_data")
def chart_data(symbol: str, period: str = "3mo", interval: str = "1d"):
    """yfinance로 OHLCV 캔들봉 데이터 반환 (캐싱 적용으로 속도 대폭 개선)"""
    cache_key = f"{symbol}_{period}_{interval}"
    now = time.time()
    if cache_key in CHART_CACHE:
        entry = CHART_CACHE[cache_key]
        if now - entry['ts'] < 180: # 3분 캐시
            return entry['data']

    try:
        yf_sym = symbol
        # 1. TradingView 형식 접두사 처리
        if ":" in symbol:
            prefix, code = symbol.split(":", 1)
            if prefix == "KRX":
                yf_sym = f"{code}.KS"
            elif prefix == "KOSDAQ":
                yf_sym = f"{code}.KQ"
            elif prefix == "BINANCE":
                clean = code.replace("USDT", "").replace("BTC", "")
                yf_sym = f"{clean}-USD"
            else:
                yf_sym = code
        
        # 2. 한국 주식 숫자로만 된 경우
        if yf_sym.isdigit() and len(yf_sym) == 6:
            yf_sym += ".KS"

        ticker = yf.Ticker(yf_sym)
        df = ticker.history(period=period, interval=interval)
        
        if df.empty and yf_sym.endswith(".KS"):
            yf_sym = yf_sym.replace(".KS", ".KQ")
            ticker = yf.Ticker(yf_sym)
            df = ticker.history(period=period, interval=interval)

        if df.empty:
            return {"error": f"데이터 없음: {yf_sym}", "candles": [], "volumes": []}

        df.index = pd.to_datetime(df.index)
        candles = []
        volumes = []
        for idx, row in df.iterrows():
            ts = int(idx.timestamp())
            
            # NaN 체크
            o = float(row["Open"])
            h = float(row["High"])
            l = float(row["Low"])
            c = float(row["Close"])
            v = float(row["Volume"])
            
            if math.isnan(o) or math.isnan(c): continue

            candles.append({
                "time": ts,
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
            })
            volumes.append({
                "time": ts,
                "value": round(v, 0),
                "color": "#26a69a" if c >= o else "#ef5350"
            })

        # ticker.info는 매우 느리므로 이름 추측으로 대체 (속도 최우선)
        name = yf_sym.split(".")[0]
        result = {
            "symbol": yf_sym,
            "name": name,
            "currency": "USD" if "-" in yf_sym else "KRW",
            "candles": candles,
            "volumes": volumes
        }
        
        # 캐시에 저장
        CHART_CACHE[cache_key] = {"ts": now, "data": result}
        return result
    except Exception as e:
        return {"error": str(e), "candles": [], "volumes": []}

if __name__ == "__main__":
    # 봇 루프를 백그라운드 스레드로 시작
    threading.Thread(target=bot_loop, daemon=True).start()
    
    # [추가] 선물 루프 별도 스레드로 시작
    threading.Thread(target=futures_worker, daemon=True).start()
    
    # FastAPI 서버 실행 (Railway 등 클라우드 할당 포트 지원)
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
