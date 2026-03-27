import os
import yfinance as yf
import math
from main import submit_binance_order, add_log, load_state, get_current_price

def buy_btc_krw(amount_krw):
    try:
        # 1. 환율 정보 가져오기 (매우 보수적으로 혹은 yfinance 활용)
        ticker_krw = yf.Ticker('USDKRW=X')
        df_krw = ticker_krw.history(period='1d')
        if not df_krw.empty:
            exchange_rate = float(df_krw['Close'].iloc[-1])
        else:
            exchange_rate = 1500.0 # 기본값 (보수적)
            
        amount_usd = amount_krw / exchange_rate
        
        # 2. BTC 현재가 가져오기
        btc_price = get_current_price("BTC-USD")
        if not btc_price:
            add_log("❌ BTC-USD 가격 정보를 가져오지 못했습니다.")
            return False
            
        # 3. 수량 계산 (바이낸스 현물 BTCUSDT)
        qty = amount_usd / btc_price
        
        # 바이낸스 수량 소수점 정밀도 처리 (8자리)
        qty = round(qty, 8)
        
        add_log(f"💰 [주문 실행] 한화 {amount_krw:,}원 (약 ${amount_usd:.2f}) 상당의 BTC를 매수합니다.")
        add_log(f"   현재 BTC 가격: ${btc_price:,.2f} | 예상 수량: {qty:.8f}")
        
        # 4. 주문 실행
        result = submit_binance_order("BTC-USD", "BUY", qty)
        if result:
            add_log(f"✅ [주문 성공] 한화 {amount_krw:,}원어치 비트코인 매수가 완료되었습니다.")
            return True
        else:
            add_log("❌ [주문 실패] 바이낸스 API 주문 요청에 실패했습니다.")
            return False
            
    except Exception as e:
        add_log(f"🚨 [에러 발생] BTC 매수 중 오류: {e}")
        return False

if __name__ == "__main__":
    load_state() 
    buy_btc_krw(20000)
