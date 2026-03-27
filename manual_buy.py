import os
import sys
import yfinance as yf
from main import submit_binance_order, get_current_price
from dotenv import load_dotenv

load_dotenv()

def buy_btc_krw(krw_amount):
    # 1. 환율 가져오기
    try:
        df = yf.download("USDKRW=X", period="1d", progress=False)
        usd_krw = float(df['Close'].iloc[-1])
    except:
        usd_krw = 1500.0
        
    usd_amount = krw_amount / usd_krw
    print(f"Target: {krw_amount} KRW ≈ {usd_amount:.2f} USD (Rate: {usd_krw:.2f})")
    
    # 2. BTC 현재가 $ 조회
    btc_price = get_current_price("BTC-USD")
    if not btc_price:
        print("Error: Could not get BTC price")
        return
    
    # 소수점 5자리로 반올림 (BTCUSDT stepSize 0.00001 대응)
    qty = round(usd_amount / btc_price, 5)
    print(f"BTC Price: ${btc_price:,.2f}, Qty: {qty:.5f}")
    
    if qty <= 0:
        print("Error: Qty is 0")
        return

    # 3. 주문 제출
    success = submit_binance_order("BTC-USD", "BUY", qty)
    if success:
        print("Success: order submitted.")
    else:
        print("Failed.")

if __name__ == "__main__":
    buy_btc_krw(20000)
