import requests
import os
import json
import time
import hmac
import hashlib
from dotenv import load_dotenv

load_dotenv()

# KIS Balance Mock
KIS_APP_KEY = os.getenv('KIS_APP_KEY')
KIS_APP_SECRET = os.getenv('KIS_APP_SECRET')
KIS_URL_BASE = os.getenv('KIS_URL_BASE')
KIS_ACCOUNT_NUM = os.getenv('KIS_ACCOUNT_NUM')
KIS_ACCOUNT_PRDT = os.getenv('KIS_ACCOUNT_PRDT', '01')

def get_binance_balance():
    api_key = os.getenv('BINANCE_API_KEY')
    api_secret = os.getenv('BINANCE_SECRET_KEY')
    if not api_key or not api_secret: return None
    timestamp = int(time.time() * 1000)
    query_string = f"timestamp={timestamp}"
    signature = hmac.new(api_secret.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
    url = f"https://api.binance.com/api/v3/account?{query_string}&signature={signature}"
    res = requests.get(url, headers={'X-MBX-APIKEY': api_key})
    return res.json()

print(get_binance_balance())
