import os
import json
import time
import requests
import pandas as pd
import yfinance as yf
from dotenv import load_dotenv
from datetime import datetime
import threading
from typing import Any, Dict, List
import math
import numpy as np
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
BINANCE_API_KEY = os.getenv('BINANCE_API_KEY')
BINANCE_SECRET_KEY = os.getenv('BINANCE_SECRET_KEY')
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
KIS_URL_BASE = os.getenv('KIS_URL_BASE', 'https://openapivts.koreainvestment.com:29443')
KIS_APP_KEY = os.getenv('KIS_APP_KEY')
KIS_APP_SECRET = os.getenv('KIS_APP_SECRET')
KIS_ACCOUNT_NUM = os.getenv('KIS_ACCOUNT_NUM')
KIS_ACCOUNT_PRDT = os.getenv('KIS_ACCOUNT_PRDT', '01')

access_token = ""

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
    
    # 해외 주식
    '엔비디아': 'NVDA', '테슬라': 'TSLA', '애플': 'AAPL', '마이크로소프트': 'MSFT',
    '구글': 'GOOGL', '아마존': 'AMZN', '메타': 'META', '넷플릭스': 'NFLX',
    
    # 암호화폐
    '비트코인': 'BTC-USD', '이더리움': 'ETH-USD', '리플': 'XRP-USD',
    '솔라나': 'SOL-USD', '도지코인': 'DOGE-USD'
}

TICKER_TO_KOR = {
    '005930.KS': '삼성전자', '005930.KQ': '삼성전자', '005930': '삼성전자',
    '000660.KS': 'SK하이닉스', '000660.KQ': 'SK하이닉스', '000660': 'SK하이닉스',
    '035420.KS': '네이버', '035720.KS': '카카오', 'NVDA': '엔비디아', 
    'TSLA': '테슬라', 'AAPL': '애플', 'MSFT': '마이크로소프트',
    'GOOGL': '구글', 'AMZN': '아마존', 'META': '메타', 'NFLX': '넷플릭스',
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
    "market_regime": {"kospi": "Good", "btc": "Good"} # 시장 상태 표시용
}


# 보유 종목의 트레일링 스탑 상태 관리 (In-memory + File Persistence)
# { "SYMBOL": {"name": "..", "entry_price": 1000, "highest_price": 1000, "is_active": False} }
HOLDINGS: Dict[str, Any] = {}
DATA_FILE = "trading_state.json"

def save_state():
    """현재 거래 상태(보유 종목, 설정, 모니터링 목록)를 파일에 저장"""
    try:
        with data_lock:
            state = {
                "holdings": HOLDINGS,
                "config": MONITOR_DATA["autotrade_config"],
                "target_stocks": TARGET_STOCKS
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
                # 딕셔너리 업데이트로 기존 값 복원
                HOLDINGS.clear()
                HOLDINGS.update(state.get("holdings", {}))
                
                MONITOR_DATA["autotrade_config"].update(state.get("config", {}))
                
                # 모니터링 리스트 복구
                if "target_stocks" in state:
                    TARGET_STOCKS.clear()
                    TARGET_STOCKS.update(state["target_stocks"])
            add_log("💾 [데이터 복구] 이전 거래 상태를 성공적으로 불러왔습니다.")
        except Exception as e:
            add_log(f"⚠️ 상태 로드 실패: {e}")

def add_log(msg):
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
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

def get_access_token():
    global access_token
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
            add_log("✅ [API 인증 성공] 한국투자증권 접속 토큰 발급 완료")
            send_telegram_message("✅ [API 인증 성공] 한국투자증권 접속 완료!")
            MONITOR_DATA["token_status"] = "✅ 정상"
            return True
        else:
            if res is None:
                err_msg = "응답 없음 (Timeout 가능성)"
            else:
                try:
                    err_msg = res.json().get('msg1', f"HTTP {res.status_code}")
                except:
                    err_msg = f"HTTP {res.status_code}"
            
            add_log(f"⚠️ [인증 실패] KIS 토큰 발급 불가 ({err_msg}). 테스트를 위해 모의 모드로 우회합니다.")
            MONITOR_DATA["token_status"] = "✅ 우회됨"
            access_token = "MOCK_TOKEN"
            return True
    except Exception as e:
        add_log(f"❌ [인증 요청 오류] {e}")
        MONITOR_DATA["token_status"] = "⚠️ 우회 진행"
        access_token = "MOCK_TOKEN"
        return True

def get_current_price(symbol):
    try:
        sym_str = str(symbol).upper()
        # 1. 코인/해외주식 판별 로직 강화
        is_crypto = '-' in sym_str or 'USD' in sym_str
        # 숫자가 섞이지 않은 3~5자 대문자(XRP, BTC 등)도 코인으로 간주 시도
        if not is_crypto and len(sym_str) >= 3 and len(sym_str) <= 5 and sym_str.isalpha():
            is_crypto = True

        if is_crypto:
            # 1-1. 바이낸스 시도 (직접 시세 API 사용)
            try:
                # 심볼 정규화 (XRP -> XRPUSDT)
                clean_sym = sym_str.replace('-USD', '').replace('USDT', '')
                url = f"https://api.binance.com/api/v3/ticker/price?symbol={clean_sym}USDT"
                res = requests.get(url, timeout=5)
                if res.status_code == 200:
                    return float(res.json()['price'])
            except:
                pass

            # 1-2. yfinance 시도 (예비)
            try:
                yf_sym = sym_str if '-' in sym_str else f"{sym_str}-USD"
                ticker = yf.Ticker(yf_sym)
                df = ticker.history(period="1d", interval="1m")
                if not df.empty:
                    val = float(df['Close'].iloc[-1])
                    return val if not math.isnan(val) else None
            except:
                pass

        # 2. 국내주식 (KIS API) 시도
        if access_token and access_token != "MOCK_TOKEN":
            url = f"{KIS_URL_BASE}/uapi/domestic-stock/v1/quotations/inquire-price"
            headers = {
                "content-type": "application/json",
                "authorization": f"Bearer {access_token}",
                "appkey": KIS_APP_KEY,
                "appsecret": KIS_APP_SECRET,
                "tr_id": "FHKST01010100"
            }
            params = {"fid_cond_mrkt_div_code": "J", "fid_input_iscd": sym_str}
            res = requests.get(url, headers=headers, params=params)
            if res.status_code == 200:
                data = res.json()
                if data.get('rt_cd') == '0':
                    return int(data['output']['stck_prpr'])
        
        # 3. yfinance 해외주식 최후 수단 (AAPL 등)
        try:
            # 국내주식 코드인데 KIS 실패한 경우 .KS 붙여서 시도
            if len(sym_str) == 6 and sym_str.isdigit():
                ticker_name = f"{sym_str}.KS"
            else:
                ticker_name = sym_str
                
            ticker = yf.Ticker(ticker_name)
            df = ticker.history(period="1d")
            if not df.empty:
                val = float(df['Close'].iloc[-1])
                return val if not math.isnan(val) else None
        except:
            pass

    except Exception as e:
        print(f"Price Error {symbol}: {e}")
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
    except Exception as e:
        pass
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
    
    account_url = f"https://api.binance.com/api/v3/account?{query_string}&signature={signature}"
    price_url = "https://api.binance.com/api/v3/ticker/price"

    try:
        # 1. 지갑 잔고 조회
        res = requests.get(account_url, headers={'X-MBX-APIKEY': BINANCE_API_KEY}, timeout=10)
        if res.status_code != 200:
            add_log(f"⚠️ 바이낸스 지갑 조회 실패: HTTP {res.status_code} - {res.text}")
            return 0.0, 0.0, {}
        
        balances = res.json().get('balances', [])
        total_usd: float = 0.0
        stable_usd: float = 0.0
        holdings = {}
        stable_coins = {'USDT', 'USDC', 'FDUSD', 'USD', 'BUSD'}

        # 2. 모든 코인 현재가 미리 조회 (한 번에 가져오기)
        prices = {}
        try:
            price_res = requests.get(price_url, timeout=5)
            if price_res.status_code == 200:
                for p in price_res.json():
                    prices[p['symbol']] = float(p['price'])
        except Exception as pe:
            add_log(f"⚠️ 바이낸스 시세 조회 지연: {pe}")

        # 3. 잔고 계산
        for b in balances:
            asset = str(b['asset'])
            qty = float(b['free']) + float(b['locked'])
            if qty <= 0:
                continue

            if asset in stable_coins:
                total_usd += float(qty)
                stable_usd += float(qty)
                continue

            # 비 스테이블 코인 가격 환산
            symbol = f"{asset}USDT"
            price_usd = prices.get(symbol)
            
            # 바이낸스 시세 없으면 yfinance 시도 (최소화)
            if price_usd is None:
                try:
                    yf_sym = f"{asset}-USD"
                    yt = yf.Ticker(yf_sym)
                    df = yt.history(period="1d")
                    if not df.empty:
                        price_usd = float(df['Close'].iloc[-1])
                except:
                    pass

            if price_usd:
                usd_val = qty * price_usd
                if usd_val >= 0.5: # 0.5달러 미만 먼지 코인 제외
                    total_usd += float(usd_val)
                    holdings[asset] = {
                        'qty': qty,
                        'usd': usd_val,
                        'price': price_usd,
                        'symbol': f"{asset}-USD"
                    }

        return total_usd, stable_usd, holdings

    except Exception as e:
        add_log(f"⚠️ 바이낸스 잔액 조회 중 오류 발생: {e}")
    return 0.0, 0.0, {}

# 하위 호환성 유지용 래퍼
def get_binance_balance():
    total, _, _ = get_binance_balances()
    return total


def submit_market_buy_order(symbol, qty=1):
    # KIS API는 6자리 숫자 종목코드만 받으므로 접미사(.KS, .KQ 등) 제거
    ticker = symbol.split('.')[0] if '.' in symbol else symbol
    
    path = "/uapi/domestic-stock/v1/trading/order-cash"
    url = f"{KIS_URL_BASE}{path}"
    tr_id = "VTTC0802U" if "openapivts" in KIS_URL_BASE else "TTTC0802U"
    
    headers = {
        "content-type": "application/json; charset=utf-8",
        "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY,
        "appsecret": KIS_APP_SECRET,
        "tr_id": tr_id,
        "custtype": "P"
    }
    
    body = {
        "CANO": KIS_ACCOUNT_NUM,
        "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT,
        "PDNO": ticker,
        "ORD_DVSN": "01", # 시장가
        "ORD_QTY": str(int(qty)),
        "ORD_UNPR": "0"
    }
    
    try:
        res = requests.post(url, headers=headers, data=json.dumps(body), timeout=10)
        data = res.json()
        if data.get('rt_cd') == '0':
            msg = f"💸 [주식 매수 성공] {symbol}({ticker}) {qty}주 주문 완료!"
            add_log(msg)
            send_telegram_message(msg)
            return True
        else:
            msg = f"❌ [주식 매수 실패] {symbol} 오류: {data.get('msg1')}"
            add_log(msg)
            return False
    except Exception as e:
        add_log(f"🚨 [주식 주문 에러] {symbol}: {str(e)}")
        return False

def submit_market_sell_order(symbol, qty=1):
    """한국투자증권(KIS) 코스피/코스닥 시장가 매도 주문"""
    ticker = symbol.split('.')[0] if '.' in symbol else symbol
    if not (ticker.isdigit() and len(ticker) == 6):
        return False
        
    path = "/uapi/domestic-stock/v1/trading/order-cash"
    url = f"{KIS_URL_BASE}{path}"
    tr_id = "VTTC0801U" if "openapivts" in KIS_URL_BASE else "TTTC0801U"
    
    headers = {
        "content-type": "application/json; charset=utf-8", "authorization": f"Bearer {access_token}",
        "appkey": KIS_APP_KEY, "appsecret": KIS_APP_SECRET, "tr_id": tr_id, "custtype": "P"
    }
    
    body = {
        "CANO": KIS_ACCOUNT_NUM, "ACNT_PRDT_CD": KIS_ACCOUNT_PRDT, "PDNO": ticker,
        "ORD_DVSN": "01", "ORD_QTY": str(int(qty)), "ORD_UNPR": "0"
    }
    
    try:
        res = requests.post(url, headers=headers, data=json.dumps(body), timeout=10)
        data = res.json()
        if data.get('rt_cd') == '0':
            msg = f"📉 [주식 매도 성공] {symbol} {qty}주 매도 완료!"
            add_log(msg)
            send_telegram_message(msg)
            return True
        else:
            msg = f"❌ [주식 매도 실패] {symbol}: {data.get('msg1')}"
            add_log(msg)
            return False
    except Exception as e:
        add_log(f"🚨 [주식 매도 에러] {symbol}: {str(e)}")
        return False

def submit_binance_order(symbol, side, qty):
    """바이낸스 현물 시장가 주문 (Buy/Sell)"""
    if not BINANCE_API_KEY or not BINANCE_SECRET_KEY:
        add_log("❌ 바이낸스 API 키가 설정되지 않았습니다.")
        return False
    
    # 심볼 정리 (BTC-USD -> BTCUSDT)
    clean_symbol = symbol.replace("-USD", "").replace("-", "").upper()
    if not clean_symbol.endswith("USDT") and len(clean_symbol) < 10:
        clean_symbol += "USDT"
    
    base_url = "https://api.binance.com/api/v3/order"
    timestamp = int(time.time() * 1000)
    
    # 정밀도 포맷팅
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
        data = res.json()
        if res.status_code == 200:
            msg = f"💸 [바이낸스 {side} 성공] {clean_symbol} {qty_str} 완료!"
            add_log(msg)
            send_telegram_message(msg)
            return True
        else:
            msg = f"❌ [바이낸스 {side} 실패] {clean_symbol}: {data.get('msg')}"
            add_log(msg)
            return False
    except Exception as e:
        add_log(f"🚨 [바이낸스 주문 에러] {clean_symbol}: {str(e)}")
        return False


# --- 보조 지표 계산 함수 ---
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
    if is_crypto:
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
        # 최근 3일치 15분봉 데이터 (기간은 지표 계산에 충분하도록 설정)
        df = yf.download(symbol, period="5d", interval="15m", progress=False)
        if df.empty or len(df) < 20:
            return False, 50, 0

        # 데이터 정리 (다중 인덱스 제거 등)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        close = df['Close']
        volume = df['Volume']

        # 지표 계산
        rsi_series = calculate_rsi(close, 14)
        _, lower_series = calculate_bollinger_bands(close, 20, 2)

        curr_p = float(close.iloc[-1])
        curr_rsi = float(rsi_series.iloc[-1])
        curr_low = float(lower_series.iloc[-1])
        
        # 거래량 급증 확인 (직전 5개 캔들 평균 대조)
        avg_v = volume.rolling(window=5).mean().iloc[-2]
        curr_v = volume.iloc[-1]
        v_spike = curr_v > (avg_v * 2)

        is_buy = curr_p <= curr_low and curr_rsi <= 30 and v_spike
        return is_buy, curr_rsi, curr_low
    except Exception as e:
        print(f"[{symbol}] Advanced Strategy Error: {e}")
        return False, 50, 0

def analyze_strategy_with_yfinance(symbol):
    sym_str = str(symbol)
    # 코인인 경우 (이미 -USD 또는 USDT 포함) 그대로 사용, 아니면 .KS(코스피) 붙임
    if '-' in sym_str or 'USD' in sym_str:
        ticker_name = sym_str
    else:
        # 6자리 숫자인 경우 한국 주식으로 간주 (.KS 시도 후 안되면 .KQ 등 가능하나 일단 .KS)
        ticker_name = f"{sym_str}.KS" if len(sym_str) == 6 and sym_str.isdigit() else sym_str

    df = yf.download(ticker_name, period="3mo", interval="1d", progress=False)
    if df.empty:
        return False, 0, 0
    
    df['SMA_20'] = df['Close'].rolling(window=20).mean()
    df['SMA_60'] = df['Close'].rolling(window=60).mean()
    
    latest = df.iloc[-1]
    
    # 타입 안정성을 위해 float 캐스팅 보강
    try:
        sma20 = float(latest['SMA_20'].iloc[0] if hasattr(latest['SMA_20'], 'iloc') else latest['SMA_20'])
        sma60 = float(latest['SMA_60'].iloc[0] if hasattr(latest['SMA_60'], 'iloc') else latest['SMA_60'])
        current_px = float(latest['Close'].iloc[0] if hasattr(latest['Close'], 'iloc') else latest['Close'])
        
        # NaN 체크
        if math.isnan(sma20) or math.isnan(sma60) or math.isnan(current_px):
            return False, 0, 0
            
    except (IndexError, TypeError, KeyError):
        return False, 0, 0
    
    is_buy_signal = sma20 > sma60 and current_px < sma20
    return is_buy_signal, sma20, sma60

def is_market_open():
    now = datetime.now()
    # 암호화폐 타겟이 있다면 (여기서는 전역적으로 True 반환 가능성 고려)
    # 일단 한국 주식 시장 기준 (월-금 09:00~15:30)
    if now.weekday() >= 5: # 토(5), 일(6)
        return False
    market_start = now.replace(hour=9, minute=0, second=0, microsecond=0)
    market_end = now.replace(hour=15, minute=30, second=0, microsecond=0)
    return market_start <= now <= market_end

def check_market_regimes():
    """시장 전체의 건강 상태 체크 (60일 이평선 기반)"""
    try:
        # 코스피와 비트코인을 시장 지표로 사용
        kospi = yf.Ticker("^KS11").history(period="100d")
        btc = yf.Ticker("BTC-USD").history(period="100d")
        
        if not kospi.empty and not btc.empty:
            k_sma60 = kospi['Close'].rolling(window=60).mean().iloc[-1]
            k_curr = kospi['Close'].iloc[-1]
            b_sma60 = btc['Close'].rolling(window=60).mean().iloc[-1]
            b_curr = btc['Close'].iloc[-1]
            
            is_k_good = k_curr > k_sma60
            is_b_good = b_curr > b_sma60
            
            with data_lock:
                MONITOR_DATA["market_regime"] = {
                    "kospi": "Good ☀️" if is_k_good else "Bad ⛈️",
                    "btc": "Good ☀️" if is_b_good else "Bad ⛈️"
                }
            return is_k_good, is_b_good
    except Exception as e:
        add_log(f"⚠️ 시장지수 체크 오류: {e}")
    return True, True

def run_trading_bot(is_stock_open=True):
    add_log("🤖 데이터 스캔 시작" + (" (주미/코인 포함)" if is_stock_open else " (코인 전용)"))
    with data_lock:
        MONITOR_DATA["last_scanned"] = datetime.now().strftime('%H:%M:%S')
    
    new_stocks_data = []
    
    # iteration 시 딕셔너리 변경 오류 방지용 copy
    with data_lock:
        stocks_to_scan = list(TARGET_STOCKS.items())

    # 1. 시장 환경 필터링 (Market Regime Filter) - ⛈️ 비 올 땐 쉰다!
    is_k_good, is_b_good = check_market_regimes()

    for symbol, name in stocks_to_scan:
        sym_str = str(symbol).upper()
        # 코인 판별 로직 (get_current_price와 동일하게)
        is_crypto = '-' in sym_str or 'USD' in sym_str or (len(sym_str) <= 5 and sym_str.isalpha())
        
        # 1. 종목별 시장 환경 필터 체크 (Market Regime 필터용)
        market_ok = is_b_good if is_crypto else is_k_good
        
        # 주식 시장이 닫힌 경우 코인이 아니면 이전 데이터 유지 혹은 상태 표시
        if not is_crypto and not is_stock_open:
            new_stocks_data.append({
                "symbol": sym_str,
                "name": name,
                "price": "휴장 중",
                "sma20": "-",
                "signal": "대기",
                "desc": "주식 시장 개장 시 분석 재개"
            })
            continue

        try:
            current_price = get_current_price(sym_str)
            if not current_price:
                new_stocks_data.append({"symbol": sym_str, "name": name, "price": "-", "sma20": "-", "signal": "조회 실패", "desc": "API/토큰오류"})
                continue

            # 전략 분석 (일봉 기준)
            daily_signal, sma20, sma60 = analyze_strategy_with_yfinance(sym_str)
            
            # ATR 및 자금 관리용 데이터 취득
            df_hist = yf.download(sym_str, period="1mo", interval="1d", progress=False)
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
            
            p_unit = "원" if not is_crypto else "$"
            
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
                                if not is_crypto:
                                    submit_market_sell_order(sym_str, qty_to_sell)
                                else:
                                    submit_binance_order(sym_str, "SELL", qty_to_sell)
                            else:
                                add_log(f"⚠️ [{name}] 매도 시그널이나 기록된 수량이 없습니다.")
                        
                        with data_lock:
                            HOLDINGS.pop(sym_str, None)
                        save_state() # 전량 매매 후 상태 저장

                
                # 보조 지표 등에 상태 추가 표시 가능
                status_text += f" (보유 중: {((current_price-entry_px)/entry_px)*100:+.1f}%)"

            new_stocks_data.append({
                "symbol": sym_str,
                "name": name,
                "price": f"{price_log}{p_unit}",
                "sma20": f"{sma_log}{p_unit}",
                "signal": status_text,
                "desc": "🔥강력 신호" if (signal and adv_signal) else ("상승장눌림목" if signal else ("과매도반등" if adv_signal else ("홀딩 중" if holding else "일반")))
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

                # 실제 주문 실행
                config = MONITOR_DATA["autotrade_config"]
                is_target = (sym_str in config["assets"]) or (name in config["assets"])
                
                if config["is_active"] and is_target:
                    if not is_crypto:
                        submit_market_buy_order(sym_str, first_qty)
                    else:
                        submit_binance_order(sym_str, "BUY", first_qty)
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
    add_log("====================================")
    add_log("🚀 주식 퀀트 자동화 봇 시스템 부팅 시작")
    add_log("====================================")
    get_access_token()
    load_state() # 🚀 저장된 이전 거래 상태(보유 종목 등) 복구
    
    while True:
        try:
            is_stock_open = is_market_open()
            MONITOR_DATA["is_market_open"] = is_stock_open
            
            # 주식 시장이 닫혀있어도 코인 분석을 위해 무조건 진입
            run_trading_bot(is_stock_open)
            
            if is_stock_open:
                add_log("✅ 라운드 종료, 1분 대기")
            else:
                add_log("💤 주식 휴장 중 (코인 스캔 지속), 1분 대기")
                
            # 매 라운드 잔고 업데이트
            kis_data = safe_api_call(get_kis_balance, max_retries=2)
            binance_data = safe_api_call(get_binance_balances, max_retries=2)

            coin_holdings = {}
            with data_lock:
                if kis_data:
                    kis_tot, kis_cash, kis_holdings = kis_data
                    MONITOR_DATA["balance"].update({
                        "kis_tot": kis_tot,
                        "kis_cash": kis_cash,
                        "kis_holdings": kis_holdings
                    })
                
                if binance_data:
                    binance_usd, binance_cash, coin_holdings = binance_data
                    MONITOR_DATA["balance"].update({
                        "binance_usd": binance_usd,
                        "binance_cash": binance_cash,
                        "coin_holdings": coin_holdings
                    })

            # 보유 코인을 TARGET_STOCKS 및 MONITOR_DATA 에 자동 등록
            for asset, info in coin_holdings.items():
                yf_sym = info.get('symbol', f'{asset}-USD')
                if yf_sym not in TARGET_STOCKS:
                    TARGET_STOCKS[yf_sym] = asset
                    add_log(f"📌 [자동 등록] 보유 코인 {asset} ({yf_sym}) 모니터링 추가")

            time.sleep(60)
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
    
    # 1. 한글 매핑 및 티커 결정 (대소문자 무시)
    sym_from_map = KOREAN_TICKER_MAP.get(raw_s) or KOREAN_TICKER_MAP.get(raw_s.upper())
    
    if sym_from_map:
        yf_sym = sym_from_map.upper()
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
            "desc": f"{exchange_info} 스캔 대기"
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
    
    # FastAPI 서버 실행
    uvicorn.run(app, host="0.0.0.0", port=8000)
