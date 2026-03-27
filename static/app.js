const stockContainer = document.getElementById('stockContainer');
const coinContainer = document.getElementById('coinContainer');
const logContainer = document.getElementById('logContainer');
const valToken = document.getElementById('valToken');
const valMarket = document.getElementById('valMarket');
const valLastScan = document.getElementById('valLastScan');
const chartModal = document.getElementById('chartModal');
const modalTitle = document.getElementById('modalTitle');

// 인라인 폼이 열려있는 카드 인덱스를 추적 (폴링 재렌더 시 보존)
const openForms = new Set();
let GLOBAL_STOCKS = []; // 전역 종목 리스트 보관용

// 1. 보안 로그인 연출 - 누구나 바로 접속 가능하도록 프리패스 설정
function unlockApp() {
    console.log('Unlock App Triggered!'); // 디버깅용 로그 추가
    const overlay = document.getElementById('loginOverlay');
    const dashboard = document.getElementById('mainDashboard');
    
    if (!dashboard) {
        console.error('Dashboard element not found!');
        return;
    }

    // 1. 오버레이 페이드 아웃
    overlay.style.opacity = '0';
    overlay.style.pointerEvents = 'none';

    setTimeout(() => {
        overlay.style.display = 'none';
        
        // 2. 대시보드 페이드 인 (Display -> Opacity 순서 중요)
        dashboard.style.display = 'block';
        
        // 브라우저가 display 변경을 인지한 후 opacity 애니메이션 시작
        setTimeout(() => {
            dashboard.style.opacity = '1';
        }, 10);
        
        // 초기 데이터 로딩 시작
        fetchDashboardData();
    }, 400);
}

// 3. 차트 라이브러리 - TradingView 공식 위젯으로 교체 (속도 최우선)
const tvScript = document.createElement('script');
tvScript.src = 'https://s3.tradingview.com/tv.js';
document.head.appendChild(tvScript);

let _currentTvSymbol = null;

function openChart(targetName, tvSymbol, symbol, currentPrice) {
    // [UX 개선] 뒤로 가기 시 차트만 닫히도록 히스토리 기록 추가
    history.pushState({ modal: 'chart' }, '');

    let finalSymbol = tvSymbol || 'KRX:005930';
    // 심볼 형식 변환
    if (finalSymbol.includes('.KS')) finalSymbol = 'KRX:' + finalSymbol.replace('.KS', '');
    else if (finalSymbol.includes('.KQ')) finalSymbol = 'KOSDAQ:' + finalSymbol.replace('.KQ', '');
    else if (finalSymbol.includes('-USD')) finalSymbol = 'BINANCE:' + finalSymbol.replace('-USD', 'USDT');
    else if (finalSymbol.length === 6 && !isNaN(finalSymbol)) finalSymbol = 'KRX:' + finalSymbol;

    const modal = document.getElementById('chartModal');
    if (!modal) return;

    document.getElementById('modalTitle').textContent = targetName + ' 실시간 차트';
    document.getElementById('chartCurrentPrice').textContent = '현재가: ' + currentPrice;
    modal.classList.add('open');
    
    // 글로벌 상태 저장 (차트 주문용)
    window._currentSymbol = symbol;
    window._currentPrice = currentPrice;
    window._currentName = targetName;
    _currentTvSymbol = finalSymbol;

    // 주문폼 초기화 (매수 모드 기본)
    switchChartAction('매수');

    // 위젯 생성 (모달이 확실히 나타난 후 실행)
    setTimeout(() => {
        const container = document.getElementById('tv_chart_container');
        if (!container) return;
        
        container.innerHTML = ''; // 이전 차트 클리어
        
        if (typeof TradingView !== 'undefined') {
            new TradingView.widget({
                "autosize": true,
                "symbol": finalSymbol,
                "interval": "D",
                "timezone": "Asia/Seoul",
                "theme": "dark",
                "style": "1",
                "locale": "ko",
                "toolbar_bg": "#f1f3f6",
                "enable_publishing": false,
                "withdateranges": true,
                "hide_side_toolbar": false,
                "allow_symbol_change": true,
                "save_image": false,
                "container_id": "tv_chart_container"
            });
        } else {
            container.innerHTML = '<div style="color:#555; text-align:center; padding-top:200px;">차트 라이브러리를 불러오는 중입니다...</div>';
            // 스크립트 재로드 시도
            const script = document.createElement('script');
            script.src = 'https://s3.tradingview.com/tv.js';
            script.onload = () => openChart(targetName, tvSymbol, symbol, currentPrice);
            document.head.appendChild(script);
        }
    }, 400); 
}

// 차트 모달 내 매수/매도 전환
function switchChartAction(action) {
    const isBuy = action === '매수';
    const formId = 'chartTradeForm';
    const qtyLabel = document.getElementById('chartQtyLabel');
    const confirmBtn = document.getElementById('chartConfirmBtn');
    const buyBtn = document.getElementById('chartModeBuy');
    const sellBtn = document.getElementById('chartModeSell');

    if (qtyLabel) {
        qtyLabel.textContent = isBuy ? '매수 수량 (Quantity)' : '매도 수량 (Quantity)';
        qtyLabel.dataset.action = action; // 중요: 주문 실행 시 참조
    }
    
    if (confirmBtn) {
        confirmBtn.textContent = isBuy ? `🚀 매수 주문 확정하기` : `📉 매도 주문 확정하기`;
        confirmBtn.style.background = isBuy ? 'var(--primary)' : '#ff4d4d';
        confirmBtn.style.color = isBuy ? '#000' : '#fff';
        confirmBtn.style.boxShadow = isBuy ? '0 4px 20px rgba(0,240,255,0.3)' : '0 4px 20px rgba(255,77,77,0.3)';
    }

    if (buyBtn) {
        buyBtn.classList.toggle('active', isBuy);
        buyBtn.style.opacity = isBuy ? '1' : '0.5';
    }
    if (sellBtn) {
        sellBtn.classList.toggle('active', !isBuy);
        sellBtn.style.opacity = !isBuy ? '1' : '0.5';
    }

    // 수량 <-> 금액 실시간 동기화 및 예상 금액 업데이트
    const qtyEl = document.getElementById('chartTradeForm_qty');
    const amtEl = document.getElementById('chartTradeForm_amount');
    const estEl = document.getElementById('chartTradeForm_est');
    
    const updateBoth = (source) => {
        if (!window._currentPrice) return;
        const priceNum = parseFloat(window._currentPrice.replace(/[^0-9.]/g,'')) || 0;
        const isUSD = window._currentPrice.includes('$');
        
        if (source === 'qty' && amtEl) {
            const q = parseFloat(qtyEl.value) || 0;
            amtEl.value = (q * priceNum).toFixed(isUSD ? 2 : 0);
        } else if (source === 'amt' && qtyEl) {
            const a = parseFloat(amtEl.value) || 0;
            if (priceNum > 0) {
                qtyEl.value = (a / priceNum).toFixed(isUSD ? 4 : 0);
            }
        }
        
        // 예상금액 라벨 업데이트
        if (estEl) {
            const q = parseFloat(qtyEl.value) || 0;
            const total = (q * priceNum).toLocaleString('ko-KR', {
                maximumFractionDigits: isUSD ? 2 : 0
            });
            estEl.textContent = '예상: ' + (isUSD ? '$' : '₩') + total;
        }
    };

    if (qtyEl && !qtyEl._bound) {
        qtyEl.addEventListener('input', () => updateBoth('qty'));
        qtyEl._bound = true;
    }
    if (amtEl && !amtEl._bound) {
        amtEl.addEventListener('input', () => updateBoth('amt'));
        amtEl._bound = true;
    }
    
    // 버튼 전환 시에도 한 번 계산 업데이트
    updateBoth('qty');
}

function closeChart() {
    const modal = document.getElementById('chartModal');
    if (modal && modal.classList.contains('open')) {
        modal.classList.remove('open');
        document.getElementById('tv_chart_container').innerHTML = '';
        _currentTvSymbol = null;
        
        // 만약 사용자가 X 버튼을 눌러서 닫은 거라면, 
        // 우리가 추가했던 history 기록도 하나 지워줘야 합니다 (뒤로 가기 한 번 수행)
        if (history.state && history.state.modal === 'chart') {
            history.back();
        }
    }
}

// 브라우저 뒤로 가기 버튼 감지 로직
window.onpopstate = function(event) {
    const chartModal = document.getElementById('chartModal');
    const binanceModal = document.getElementById('binanceFuturesModalOverlay');
    
    if (chartModal && chartModal.classList.contains('open')) {
        // 차트만 닫고 이벤트 종료
        chartModal.classList.remove('open');
        document.getElementById('tv_chart_container').innerHTML = '';
        _currentTvSymbol = null;
    }
    
    if (binanceModal && binanceModal.classList.contains('open')) {
        binanceModal.classList.remove('open');
    }
};

let currentBfSymbol = 'BTCUSDT';

function openBinanceFutures(symbol = 'BTCUSDT', price = '') {
    if (typeof event !== 'undefined' && event && event.stopPropagation) {
        event.stopPropagation();
    }
    
    currentBfSymbol = symbol;
    const modal = document.getElementById('binanceFuturesModalOverlay');
    if (modal) {
        // 현재가 세팅
        const priceInput = document.getElementById('bf_price');
        if(priceInput && price) {
            priceInput.value = price.replace(/[^0-9.]/g, '');
        }
        
        modal.classList.add('open');
        // 초기화
        const sizeInput = document.getElementById('bf_size');
        if (sizeInput) sizeInput.value = '';
        setBfSizePct(0);
        setBfOrderType('market'); // 기본값을 시장가로 설정
    }
}

function closeBinanceFutures(event) {
    if (event && event.stopPropagation) {
        event.stopPropagation(); 
    }
    const modal = document.getElementById('binanceFuturesModalOverlay');
    if (modal) {
        modal.classList.remove('open');
    }
}

// 바이낸스 마진 모드 토글
function toggleBfMarginMode() {
    const btn = document.getElementById('bf_margin_mode');
    if (!btn) return;
    btn.innerText = (btn.innerText === 'Isolated') ? 'Cross' : 'Isolated';
}

// 바이낸스 레버리지 변경 (순환 방식: 20x -> 50x -> 100x -> 1x)
function changeBfLeverage() {
    const btn = document.getElementById('bf_leverage');
    if (!btn) return;
    const commonLeverages = [1, 20, 50, 100];
    let current = parseInt(btn.innerText) || 20;
    
    let nextIndex = (commonLeverages.indexOf(current) + 1) % commonLeverages.length;
    let nextLev = commonLeverages[nextIndex];
    
    btn.innerText = nextLev + 'x';
    showToast(`레버리지가 ${nextLev}x로 변경되었습니다.`, 'info');
}

// 주문 타입 전환 (Market / Limit)
function setBfOrderType(type) {
    const types = document.querySelectorAll('.order-types .type-link');
    types.forEach(el => {
        el.classList.remove('active-type');
        const text = el.innerText.toLowerCase().replace('▾', '').trim();
        if (text === type.toLowerCase()) {
            el.classList.add('active-type');
        }
    });
    
    // Limit인 경우 가격 입력창 활성화, Market인 경우 비활성화 등 추가 로직 가능
    const priceInput = document.getElementById('bf_price');
    if (type === 'market') {
        if (priceInput) priceInput.readOnly = true;
    } else {
        if (priceInput) priceInput.readOnly = false;
    }
}

// 슬라이더 조절 (퍼센트 기반)
function setBfSizePct(pct) {
    const sizeInput = document.getElementById('bf_size');
    const handle = document.getElementById('bf_slider_handle');
    const progress = document.getElementById('bf_slider_progress');
    
    if (handle) handle.style.left = pct + '%';
    if (progress) progress.style.width = pct + '%';
    
    // 실제 잔고 기반 계산 (여기서는 $1000 가상 잔고 기준 예시)
    if (sizeInput) {
        const virtualBalance = 1000; 
        const amount = (virtualBalance * (pct / 100)).toFixed(2);
        sizeInput.value = amount > 0 ? amount : '';
    }
}

function updateBfSliderFromSize() {
    const handle = document.getElementById('bf_slider_handle');
    const progress = document.getElementById('bf_slider_progress');
    if (handle) handle.style.left = '0%';
    if (progress) progress.style.width = '0%';
}

// 선물 주문 제출
async function submitBinanceFuturesOrder(side) {
    const sizeInput = document.getElementById('bf_size');
    const size = parseFloat(sizeInput.value);
    const priceInput = document.getElementById('bf_price');
    const price = parseFloat(priceInput.value.replace(/,/g, ''));
    
    const marginMode = document.getElementById('bf_margin_mode').innerText.toUpperCase();
    const leverage = parseInt(document.getElementById('bf_leverage').innerText);
    const useTpSl = document.getElementById('bf_use_tpsl').checked;
    
    if (!size || size <= 0) {
        showToast('주문 수량을 입력해주세요.', 'error');
        sizeInput.focus();
        return;
    }

    const btn = side === 'BUY' ? document.getElementById('bf_btn_buy') : document.getElementById('bf_btn_sell');
    const originalText = btn.innerText;
    btn.disabled = true;
    btn.innerText = '전송 중...';

    try {
        // 바이낸스 선물 규격에 맞게 기호 변환 (BTC-USD -> BTCUSDT 등)
        let tradeSymbol = currentBfSymbol;
        if (tradeSymbol.includes('-USD')) {
            tradeSymbol = tradeSymbol.replace('-USD', 'USDT');
        } else if (!tradeSymbol.endsWith('USDT')) {
            tradeSymbol = tradeSymbol + 'USDT';
        }

        const payload = {
            side: side === 'BUY' ? 'BUY' : 'SELL',
            symbol: tradeSymbol,
            type: 'MARKET', 
            amount: size,   
            margin_mode: marginMode,
            leverage: leverage,
            use_tp_sl: useTpSl
        };

        const response = await fetch('/api/trade/futures', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        const result = await response.json();
        if (result.status === 'success' || result.orderId) {
            showToast(`🚀 [${side}] ${tradeSymbol} 주문 성공!`, 'success');
            setTimeout(closeBinanceFutures, 500);
        } else {
            showToast(`❌ 주문 실패: ${result.msg || '서버 오류'}`, 'error');
        }
    } catch (e) {
        console.error(e);
        showToast('백엔드 통신 오류가 발생했습니다.', 'error');
    } finally {
        btn.disabled = false;
        btn.innerText = originalText;
    }
}


// 백테스트 실행
async function runBacktest(symbol) {
    showToast(`${symbol} 전략 백테스트 중...`, 'info');
    try {
        const response = await fetch(`/api/backtest?symbol=${symbol}&days=1&activation=0.03&trailing=0.015`);
        const data = await response.json();
        
        if (data.status === 'error') {
            alert(`백테스트 오류: ${data.msg}`);
            showToast(data.msg, 'error');
            return;
        }

        const res = data.result;
        const msg = `[${symbol} 트레일링 스탑 백테스트]\n` +
                    `최근 24시간 시뮬레이션 결과:\n\n` +
                    `- 상태: ${res.status}\n` +
                    `- 수익률: ${res.return}%\n` +
                    `- 매수가: ${data.entry_price}\n` +
                    `- 매도가: ${res.sell_price}\n` +
                    `- 종료시간: ${res.time}`;
        
        alert(msg);
        showToast(`백테스트 완료: ${res.return}%`, res.return >= 0 ? 'success' : 'error');
    } catch (e) {
        console.error(e);
        showToast('백테스트 실행 중 오류 발생', 'error');
    }
}

function openAutoTrade() {
    try {
        const modal = document.getElementById('autoTradeModal');
        const chipGroup = modal.querySelector('.chip-group');
        
        const config = (window.LATEST_STATUS && window.LATEST_STATUS.autotrade_config) ? window.LATEST_STATUS.autotrade_config : {};
        const currentAssets = config.assets || [];
        const isActive = config.is_active || false;
        
        const toggleEl = document.getElementById('autoTradeToggle');
        if (toggleEl) toggleEl.checked = isActive;

        if (config.allocation_pct) {
            const slider = document.getElementById('allocationSlider');
            const valLabel = document.getElementById('allocationValue');
            if (slider) slider.value = config.allocation_pct;
            if (valLabel) valLabel.innerText = config.allocation_pct + '%';
        }
        
        if (config.take_profit_pct) {
            const tpInput = document.getElementById('takeProfitInput');
            if (tpInput) tpInput.value = config.take_profit_pct;
        }
        
        if (config.stop_loss_pct) {
            const slInput = document.getElementById('stopLossInput');
            if (slInput) slInput.value = config.stop_loss_pct;
        }
        
        if (config.strategy) {
            try {
                const strategyInput = document.querySelector(`input[name="strategy"][value="${config.strategy}"]`);
                if (strategyInput) strategyInput.checked = true;
            } catch(e) {}
        }

        let html = '';
        if (GLOBAL_STOCKS && GLOBAL_STOCKS.length > 0) {
            GLOBAL_STOCKS.forEach((s) => {
                const isChecked = currentAssets.includes(s.symbol) ? 'checked' : '';
                html += `
                    <label class="glass-chip">
                        <input type="checkbox" name="asset" value="${s.symbol}" ${isChecked}>
                        <span>${s.name}(${s.symbol})</span>
                    </label>
                `;
            });
        } else {
            html = '<div style="color:#d1d1d1; font-size:0.9rem; padding:10px; opacity:0.6;">모니터링 중인 종목이 없습니다.</div>';
        }
        
        chipGroup.innerHTML = html;
        modal.classList.add('open');
    } catch (err) {
        console.error("설정창 열기 오류:", err);
        // 오류가 나더라도 최소한 창은 띄워야 함
        document.getElementById('autoTradeModal').classList.add('open');
    }
}

// 🎯 종목 카드에서 즉시 타겟 설정/해제 (설정창에서 통합 관리하므로 제거됨)
// async function toggleTarget(symbol) { ... }
function closeAutoTrade() {
    document.getElementById('autoTradeModal').classList.remove('open');
}

// ⚡ 모든 타겟 선택 해제 (설정창 전용)
function deselectAllTargets() {
    const checkboxes = document.querySelectorAll('input[name="asset"]');
    checkboxes.forEach(cb => cb.checked = false);
}
async function saveAutoTrade() {
    const btn = document.querySelector('#autoTradeModal .btn-primary');
    const originalText = btn.innerText;
    
    const is_active = document.getElementById('autoTradeToggle').checked;
    const assets = Array.from(document.querySelectorAll('input[name="asset"]:checked')).map(el => el.value);
    
    const allocation_pct = parseInt(document.getElementById('allocationSlider').value);
    const take_profit_pct = parseFloat(document.getElementById('takeProfitInput').value) || 5.0;
    const stop_loss_pct = parseFloat(document.getElementById('stopLossInput').value) || 3.0;
    
    const strategyEl = document.querySelector('input[name="strategy"]:checked');
    const strategy = strategyEl ? strategyEl.value : 'bollinger';

    if (is_active && assets.length === 0) {
        alert("타겟 종목을 하나 이상 선택해 주세요!");
        return;
    }

    btn.innerText = "저장 중...";

    try {
        const response = await fetch('/api/settings/autotrade', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                is_active,
                assets,  // 👈 여기서 assets 리스트를 정확히 보냅니다!
                allocation_pct,
                take_profit_pct,
                stop_loss_pct,
                strategy
            })
        });
        const result = await response.json();
        if (result.status === 'success') {
            alert("설정이 서버에 반영되었습니다! 🤖🚀");
            fetchDashboardData(); // 데이터 즉시 갱신
        }
    } catch (e) {
        console.error(e);
        alert("백엔드 서버와 통신 중 오류가 발생했습니다.");
    } finally {
        btn.innerText = originalText;
    }
}

// API Polling Loop
async function fetchDashboardData() {
    try {
        const response = await fetch('/api/data');
        const data = await response.json();
        
        updateStatus(data.status);
        updateBalance(data.status.balance);
        updateStocks(data.status.stocks);
        GLOBAL_STOCKS = data.status.stocks; // 전역 변수 업데이트
        window.LATEST_STATUS = data.status;  // 최신 상태 전역 보관
        updateLogs(data.logs);
    } catch (err) {
        console.error("Fetch API 연동 중, 백엔드 응답을 기다립니다.");
    }
}

function updateStatus(status) {
    if(valToken) {
        valToken.textContent = status.token_status;
        valToken.style.color = status.token_status.includes("정상") ? "var(--secondary)" : "var(--accent)";
    }
    if(valMarket) {
        valMarket.textContent = status.is_market_open ? "OPEN" : "STANDBY";
        valMarket.style.color = status.is_market_open ? "var(--primary)" : "var(--text-muted)";
    }
    if(valLastScan) valLastScan.textContent = status.last_scanned;
}

// TradingView 심볼 변환기 (통합 및 강화)
function toTvSymbol(sym, name) {
    if (!sym) return 'KRX:005930';
    const s = sym.toUpperCase();
    
    // 코인 체크
    const coinList = ['BTC','ETH','XRP','BNB','SOL','ADA','DOGE','DOT','MATIC','AVAX','LINK','UNI','ATOM','LTC','BCH','ETC','NEAR','ALGO','VET','FIL'];
    if (coinList.some(c => s.startsWith(c)) || s.includes('-USD') || s.includes('USDT')) {
        return 'BINANCE:' + s.replace('-USD', '').replace('-USDT', '').replace('USDT', '') + 'USDT';
    }

    // 한국 주식 체크
    if (s.endsWith('.KS')) return 'KRX:' + s.replace('.KS', '');
    if (s.endsWith('.KQ')) return 'KOSDAQ:' + s.replace('.KQ', '');
    if (/^[0-9]{6}$/.test(s)) return 'KRX:' + s;

    // 해외 주식 체크
    const nyseList = ['BRK-B','JPM','BAC','WMT','JNJ','V','PG','UNH','HD','MA','DIS','KO','PEP','MRK','ABT'];
    if (nyseList.includes(s)) return 'NYSE:' + s;
    
    return 'NASDAQ:' + s; // 기본값
}

function updateStocks(stocks) {
    if (!stocks) return;
    
    // 코인과 주식 분리
    const coinStocks = stocks.filter(s => s.type === 'coin');
    const normalStocks = stocks.filter(s => s.type !== 'coin');

    renderStockGroup(coinContainer, coinStocks, "등록된 암호화폐가 없습니다.");
    renderStockGroup(stockContainer, normalStocks, "등록된 주식 종목이 없습니다.");
}

/**
 * 특정 그룹(코인/주식)을 타겟 컨테이너에 렌더링 (DOM 재활용 기법 유지)
 */
function renderStockGroup(container, items, emptyMsg) {
    if (!container) return;
    
    if (items.length === 0) {
        container.innerHTML = `<div style="color:var(--text-bright); text-align:center; padding: 2rem; opacity:0.6;">${emptyMsg}</div>`;
        return;
    }

    // 1. 기존 카드들 인덱싱
    const existingCards = {};
    container.querySelectorAll('.stock-card').forEach(card => {
        const symbolEl = card.querySelector('.stock-code');
        if (symbolEl) existingCards[symbolEl.textContent.trim()] = card;
    });

    const newSymbols = items.map(s => s.symbol);

    // 2. 삭제된 종목 제거
    Object.keys(existingCards).forEach(sym => {
        if (!newSymbols.includes(sym)) {
            existingCards[sym].remove();
            delete existingCards[sym];
        }
    });

    // 3. 종목 순서 정렬 및 업데이트/생성
    items.forEach((stock, idx) => {
        const symbol = stock.symbol;
        const card = existingCards[symbol];
        const tvSym = toTvSymbol(stock.symbol, stock.name);
        const safeSym = stock.symbol.replace(/[^a-zA-Z0-9]/g, '_');
        const formId = 'tradeForm_' + safeSym;

        if (card) {
            // [업데이트 모드]
            const priceEl = card.querySelector('.stock-price');
            if (priceEl && priceEl.textContent !== stock.price) {
                priceEl.textContent = stock.price;
            }

            const signalEl = card.querySelector('.stock-signal');
            if (signalEl) {
                const isActive = stock.signal.includes('매수');
                signalEl.textContent = stock.signal;
                signalEl.className = isActive ? 'stock-signal active' : 'stock-signal';
            }

            const descEl = card.querySelector('.stock-info div:last-child');
            if (descEl) descEl.textContent = stock.desc || '';

            const formPriceLabel = card.querySelector(`#${formId} span[style*="color:#8892b0"]`);
            if (formPriceLabel) formPriceLabel.textContent = `현재가: ${stock.price}`;

            if (container.children[idx] !== card) {
                container.insertBefore(card, container.children[idx]);
            }
        } else {
            // [생성 모드]
            const tempDiv = document.createElement('div');
            const isActive = stock.signal.includes('매수');
            const badgeClass = isActive ? 'stock-signal active' : 'stock-signal';
            const isFormOpen = openForms.has(formId);
            const displayStyle = isFormOpen ? 'block' : 'none';

            const isCoin = stock.type === 'coin';
            const futuresBtnHTML = isCoin ? `<button onclick="openBinanceFutures('${stock.symbol}', '${stock.price}')" style="background:rgba(240, 185, 11, 0.15); color:#F0B90B; border:1px solid rgba(240, 185, 11, 0.3); font-size:0.75rem; padding: 4px 8px; border-radius:4px; cursor:pointer;" title="바이낸스 선물 주문">⚡ 선물(F)</button>` : '';

            tempDiv.innerHTML = `
                <div class="stock-card" id="card_${safeSym}" onclick="openChart('${stock.name.replace(/'/g, "\\'")}', '${tvSym}', '${stock.symbol}', '${stock.price}')">
                    <div class="stock-top">
                        <div class="stock-info">
                            <div style="display:flex; align-items:center; gap:6px;">
                                <span class="stock-name" style="font-size:1.1rem; font-weight:700;">${stock.name}</span>
                                <span class="stock-code" style="color:var(--primary); background:rgba(0,240,255,0.1); padding:2px 6px; border-radius:4px; font-weight:600;">${stock.symbol}</span>
                            </div>
                            <div style="font-size:0.75rem; color:#8892b0; margin-top:2px;">${stock.desc || ''}</div>
                        </div>
                        <div class="stock-values">
                            <span class="stock-price" style="font-size:1.2rem; font-weight:800; color:#fff;">${stock.price}</span>
                            <div class="${badgeClass}" style="margin-top:4px;">${stock.signal}</div>
                        </div>
                    </div>
                    <div class="stock-actions" onclick="event.stopPropagation();">
                        <div style="display:flex; gap:4px; width:100%;">
                            <button class="btn-buy" style="flex:1;" onclick="toggleTradeForm('${formId}', '매수', '${stock.name.replace(/'/g, "\\'")}', '${stock.price}')">📈 현물 매수</button>
                            <button class="btn-sell" style="flex:1; background:rgba(0,240,255,0.15);color:var(--primary);border:1px solid rgba(0,240,255,0.3);" onclick="toggleTradeForm('${formId}', '매도', '${stock.name.replace(/'/g, "\\'")}', '${stock.price}')">📉 현물 매도</button>
                        </div>
                        <div style="display:flex; gap:4px; width:100%; margin-top:4px;">
                            ${futuresBtnHTML}
                            <button class="btn-backtest" onclick="runBacktest('${stock.symbol}')" style="flex:1; background:rgba(100,255,218,0.1); color:#64ffda; border:1px solid rgba(100, 255, 218, 0.2); font-size:0.75rem; padding: 4px 8px; border-radius:4px; cursor:pointer;">📊 백테스트</button>
                            <button class="btn-remove" onclick="removeStock('${stock.symbol}', '${stock.name.replace(/'/g, "\\'")}')" title="모니터링 해제" style="width:30px;">✕</button>
                        </div>
                    </div>
                    <div class="trade-form-inline" id="${formId}" style="display:${displayStyle};" onclick="event.stopPropagation();">
                        <div style="font-size:0.8rem; color:#8892b0; margin-bottom:0.5rem;" id="${formId}_label">수량 입력</div>
                        <div style="display:flex; gap:0.5rem; align-items:center;">
                            <input type="number" class="glass-input" id="${formId}_qty" value="1" min="0.001" step="0.001" style="flex:1; padding:0.5rem; font-size:1rem;" placeholder="수량">
                            <span style="color:#8892b0; font-size:0.8rem;">현재가: ${stock.price}</span>
                        </div>
                        <div style="margin-top:0.3rem; font-size:0.8rem; color:#64ffda; font-weight:600;" id="${formId}_est"></div>
                        <div class="shortcut-container">
                            <button class="shortcut-btn" onclick="setQuantityByPercentage('${formId}', 10, '${stock.symbol}', '${stock.price}')">10%</button>
                            <button class="shortcut-btn" onclick="setQuantityByPercentage('${formId}', 30, '${stock.symbol}', '${stock.price}')">30%</button>
                            <button class="shortcut-btn" onclick="setQuantityByPercentage('${formId}', 50, '${stock.symbol}', '${stock.price}')">50%</button>
                            <button class="shortcut-btn" onclick="setQuantityByPercentage('${formId}', 80, '${stock.symbol}', '${stock.price}')">80%</button>
                            <button class="shortcut-btn" onclick="setQuantityByPercentage('${formId}', 100, '${stock.symbol}', '${stock.price}')">100%</button>
                        </div>
                        <button class="btn-primary" id="${formId}_confirm" style="width:100%; margin-top:0.7rem; padding:0.6rem;" onclick="confirmTrade('${formId}', '${stock.name.replace(/'/g, "\\'")}', '${stock.price}')">주문 확인</button>
                        <button style="width:100%; margin-top:0.3rem; padding:0.4rem; background:transparent; border:1px solid #333; color:#8892b0; border-radius:8px; cursor:pointer;" onclick="closeTrade('${formId}')">취소</button>
                    </div>
                </div>
            `;
            const newCard = tempDiv.firstElementChild;
            container.insertBefore(newCard, container.children[idx]);
            
            const qtyInput = newCard.querySelector('input[type=number]');
            if(qtyInput) bindUpdateToInput(qtyInput);
        }
    });
}



// 수량 업데이트 공통 로직 분리
function bindUpdateToInput(inp) {
    inp.addEventListener('input', function() {
        const fid = this.id.includes('chart') ? 'chartTradeForm' : this.id.replace('_qty','');
        const labelEl = document.getElementById(fid === 'chartTradeForm' ? 'chartQtyLabel' : fid + '_label');
        const priceStr = (fid === 'chartTradeForm') ? window._currentPrice : ((labelEl && labelEl.dataset.price) ? labelEl.dataset.price : '0');
        
        const priceNum = parseFloat(priceStr.replace(/[^0-9.]/g,'')) || 0;
        const qty = parseFloat(this.value) || 0;
        const isUSD = priceStr.includes('$');
        
        const estimated = (qty * priceNum).toLocaleString('ko-KR', {
            maximumFractionDigits: isUSD ? 2 : 0
        });
        const estEl = document.getElementById(fid + '_est');
        if(estEl) {
            const unit = isUSD ? '$' : '₩';
            estEl.textContent = '예상: ' + unit + estimated;
        }
    });
}

// 인라인 주문폼 토글 열기
function toggleTradeForm(formId, action, stockName, currentPrice) {
    if (typeof event !== 'undefined' && event && event.stopPropagation) event.stopPropagation();
    const form = document.getElementById(formId);
    if (!form) return;
    const isOpen = form.style.display !== 'none';
    // 다른 열린 폼 닫기
    document.querySelectorAll('.trade-form-inline').forEach(f => {
        if (f.id !== formId) { f.style.display = 'none'; openForms.delete(f.id); }
    });
    if (isOpen) { form.style.display = 'none'; openForms.delete(formId); return; }
    // 현재 폼 열기
    const labelEl = document.getElementById(formId + '_label');
    const confirmBtn = document.getElementById(formId + '_confirm');
    const isBuy = action === '매수';
    if(labelEl) {
        labelEl.textContent = `[${stockName}] ${action}할 수량(주/개) 입력`;
        labelEl.dataset.price = currentPrice;
        labelEl.dataset.action = action;
    }
    if(confirmBtn) {
        confirmBtn.textContent = `✅ ${action} 주문 확인`;
        confirmBtn.style.background = isBuy ? 'var(--primary)' : 'rgba(255,59,59,0.2)';
        confirmBtn.style.color = isBuy ? '#000' : '#ff5e5e';
        confirmBtn.style.border = isBuy ? 'none' : '1px solid rgba(255,59,59,0.4)';
    }
    // 예상금액 초기화 수량=1 기준
    const estEl = document.getElementById(formId + '_est');
    const isUSD = currentPrice.includes('$');
    const isCrypto = currentPrice.includes('-USD') || currentPrice.includes('USDT'); // 심볼은 stockName/formId에서 유추 가능하지만 currentPrice $ 여부로 판단
    
    const updateEst = (qty) => {
        if (!estEl) return;
        const priceNum = parseFloat(currentPrice.replace(/[^0-9.]/g,'')) || 0;
        const fraction = (isUSD || isCrypto) ? 2 : 0;
        const estimated = (Number(qty) * priceNum).toLocaleString('ko-KR', {maximumFractionDigits: fraction});
        estEl.textContent = '예상 금액: ' + (isUSD ? '$' : '₩') + estimated;
    };

    if(estEl) updateEst(1);

    // 입력창 input 이벤트 연결
    const qtyEl = document.getElementById(formId + '_qty');
    if(qtyEl) {
        qtyEl.value = '1';
        qtyEl.oninput = function() {
            updateEst(this.value);
        };
    }
    form.style.display = 'block';
    openForms.add(formId);
    // 수량 입력 자동 포커스
    setTimeout(() => { if(qtyEl) qtyEl.focus(); }, 100);
}

// 주문 취소 닫기
function closeTrade(formId) {
    event.stopPropagation();
    const form = document.getElementById(formId);
    if(form) form.style.display = 'none';
    openForms.delete(formId);
}

/**
 * 퍼센트 기반 수량 설정 함수
 */
function setQuantityByPercentage(formId, pct, symbol, priceStr) {
    if (typeof event !== 'undefined' && event && event.stopPropagation) event.stopPropagation();
    
    // 차트 모달 모드인 경우 전역 변수 참조
    if (formId === 'chartTradeForm') {
        symbol = symbol || window._currentSymbol;
        priceStr = priceStr || window._currentPrice;
    }

    if (!window.LATEST_STATUS || !window.LATEST_STATUS.balance) {
        showToast("잔고 데이터를 불러오는 중입니다...", "info");
        return;
    }
    const balance = window.LATEST_STATUS.balance;
    
    // 액션(매수/매도) 정보 가져오기
    let action = '매수';
    let labelEl = document.getElementById(formId + '_label');
    if (!labelEl && formId === 'chartTradeForm') labelEl = document.getElementById('chartQtyLabel');
    
    if (labelEl && labelEl.dataset.action) {
        action = labelEl.dataset.action;
    }
    
    const priceNum = parseFloat(priceStr.replace(/[^0-9.]/g,'')) || 0;
    
    if (priceNum <= 0) return;

    let targetQty = 0;
    const isBuy = action === '매수';
    const isUSD = (priceStr && priceStr.includes('$')) || (symbol && (symbol.includes('-USD') || symbol.includes('USDT')));
    // 숫자가 없는 3~5자 대문자(BTC, AAPL 등)면 USD 기반(코인/해외주식)으로 간주
    const isCrypto = isUSD || (symbol && symbol.length <= 5 && /^[A-Z]+$/.test(symbol.toUpperCase()));

    if (isBuy) {
        // 매수: 현금 잔성 기준
        const avail = isCrypto ? (balance.binance_cash || 0) : (balance.kis_cash || 0);
        targetQty = (avail * (pct / 100)) / (priceNum || 1);
        if (!isCrypto) targetQty = Math.floor(targetQty);
    } else {
        // 매도: 보유 수량 기준
        if (isCrypto) {
            const cleanSym = symbol.replace('-USD','').replace('USDT','').replace('USDT','');
            const info = balance.coin_holdings ? balance.coin_holdings[cleanSym] : null;
            targetQty = (info ? info.qty : 0) * (pct / 100);
        } else {
            const cleanSym = symbol.replace('.KS','').replace('.KQ','');
            const holdings = balance.kis_holdings || [];
            const info = holdings.find(h => h.pdno === cleanSym);
            targetQty = (info ? parseInt(info.hldg_qty) : 0) * (pct / 100);
            targetQty = Math.floor(targetQty);
        }
    }

    const qtyEl = document.getElementById(formId + '_qty');
    if (qtyEl) {
        if (isCrypto) {
            qtyEl.value = targetQty > 0 ? targetQty.toFixed(4) : 0;
        } else if (isUSD) {
            qtyEl.value = targetQty > 0 ? targetQty.toFixed(2) : 0;
        } else {
            qtyEl.value = Math.max(0, targetQty);
        }
        qtyEl.dispatchEvent(new Event('input'));
    }
}

// 주문 최종 확인 (현물/코인 스팟)
async function confirmTrade(formId, stockName, currentPrice) {
    if (typeof event !== 'undefined' && event && event.stopPropagation) event.stopPropagation();
    
    // 차트 모달인 경우 전역 변수 사용 가능
    if (formId === 'chartTradeForm') {
        stockName = stockName || window._currentName;
        currentPrice = currentPrice || window._currentPrice;
    }

    const qtyEl = document.getElementById(formId + '_qty');
    const symbolEl = document.getElementById(formId + '_symbol'); // hidden input or stored symbol
    const symbol = symbolEl ? symbolEl.value : (window._currentSymbol || '');
    
    let labelEl = document.getElementById(formId + '_label');
    if (!labelEl && formId === 'chartTradeForm') labelEl = document.getElementById('chartQtyLabel');
    
    const action = labelEl ? (labelEl.dataset.action || '주문') : '주문';
    const qty = qtyEl ? qtyEl.value : '0';

    if (!qty || isNaN(qty) || parseFloat(qty) <= 0) {
        if(qtyEl) qtyEl.style.border = '1px solid rgba(255,0,0,0.5)';
        showToast("유효한 수량을 입력해주세요.", "error");
        return;
    }

    const priceNum = parseFloat(currentPrice.replace(/[^0-9.]/g,'')) || 0;
    const estimated = (parseFloat(qty) * priceNum).toLocaleString('ko-KR', {maximumFractionDigits:0});

    // 1. 사용자에게 최종 "예/아니오" 묻기
    const isConfirmed = confirm(`${stockName} 종목을 ${qty}개 ${action}하시겠습니까?\n(예상 금액: ₩${estimated})`);
    if (!isConfirmed) return;

    // 2. 주문 진행 상태 표시
    const confirmBtn = document.getElementById(formId + '_confirm');
    const originalText = confirmBtn ? confirmBtn.textContent : '주문 확인';
    if(confirmBtn) {
        confirmBtn.disabled = true;
        confirmBtn.textContent = `⏳ ${action} 전송 중...`;
    }

    try {
        const payload = {
            symbol: symbol,
            action: action, // "매수" or "매도" (백엔드에서 파싱함)
            qty: parseFloat(qty),
            price: priceNum
        };

        const response = await fetch('/api/trade', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        const result = await response.json();
        if (result.status === 'success') {
            alert(`${stockName} ${action} 주문 성공! ✅`);
            showToast(`${stockName} 주문 처리가 완료되었습니다.`, 'success');
            closeTrade(formId);
        } else {
            alert(`⚠️ 주문 실패: ${result.msg}`);
            showToast(result.msg, 'error');
        }
    } catch (e) {
        console.error(e);
        showToast('통신 오류가 발생했습니다.', 'error');
    } finally {
        if(confirmBtn) {
            confirmBtn.disabled = false;
            confirmBtn.textContent = originalText;
        }
    }
}


function updateBalance(balance) {
    if (!balance) return;
    const kisTot = Number(balance.kis_tot) || 0;
    const kisCash = Number(balance.kis_cash) || 0;
    const binanceUsd = Number(balance.binance_usd) || 0;
    const coinHoldings = balance.coin_holdings || {};

    // 환율 1400원 가정
    const exRate = 1400;
    const totalKrw = kisTot + (binanceUsd * exRate);

    const totalEl = document.getElementById('totalAssetValue');
    const stockEl = document.getElementById('stockBalance');
    const coinEl  = document.getElementById('coinBalance');

    if (totalEl) totalEl.innerText = '₩' + totalKrw.toLocaleString('ko-KR', { maximumFractionDigits: 0 });
    if (stockEl) stockEl.innerText = '₩' + kisCash.toLocaleString('ko-KR');
    if (coinEl)  coinEl.innerText = '$' + binanceUsd.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    // 코인 보유 현황 배지 렌더링
    let holdingEl = document.getElementById('coinHoldingList');
    if (!holdingEl) {
        holdingEl = document.createElement('div');
        holdingEl.id = 'coinHoldingList';
        holdingEl.style.cssText = 'display:flex; gap:0.5rem; flex-wrap:wrap; margin-top:0.6rem;';
        if (coinEl && coinEl.parentElement) coinEl.parentElement.appendChild(holdingEl);
    }

    const entries = Object.entries(coinHoldings).filter(([k]) => !['USDT','USDC','FDUSD','USD','BUSD'].includes(k));
    if (entries.length === 0) {
        holdingEl.innerHTML = '';
        return;
    }
    holdingEl.innerHTML = entries.map(([asset, info]) => {
        const qty  = Number(info.qty  || 0).toFixed(4);
        const usd  = Number(info.usd  || 0).toFixed(2);
        return `<span style="
            background:rgba(100,255,218,0.1); border:1px solid rgba(100,255,218,0.25);
            color:#64ffda; border-radius:6px; padding:0.25rem 0.6rem; font-size:0.75rem; font-weight:600;">
            ${asset} ${qty}<span style="color:#8892b0;margin-left:0.3rem;">≒$${usd}</span>
        </span>`;
    }).join('');
}


function updateLogs(logs) {
    if (!logs || logs.length === 0) return;
    let html = '';
    logs.forEach(log => {
        let cls = "log-line";
        if (log.includes("❌")) cls += " error";
        if (log.includes("✅") || log.includes("🚀")) cls += " success";
        if (log.includes("매수 타점") || log.includes("주문 전송")) cls += " highlight";
        html += `<div class="${cls}">${log}</div>`;
    });
    logContainer.innerHTML = html;
}

setInterval(fetchDashboardData, 3000);
fetchDashboardData();

// 6. 종목 검색 및 추가 기능
async function addStock() {
    const inputEl = document.getElementById('searchInput');
    const sym = inputEl.value.trim();
    if (!sym) return;

    const btn = document.querySelector('.search-btn');
    const originalText = btn.innerText;
    btn.innerText = "추가 중...";
    btn.disabled = true;

    try {
        const response = await fetch('/api/add_stock', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ symbol: sym })
        });
        const result = await response.json();
        if (result.status === 'success') {
            inputEl.value = '';
            showToast(`📈 [${result.name}] 모니터링 추가 완료!`, 'success');
            fetchDashboardData();
        } else {
            showToast(`❌ 추가 실패: ${result.msg}`, 'error');
        }
    } catch (e) {
        console.error(e);
        showToast('백엔드 오류로 종목을 추가하지 못했습니다.', 'error');
    } finally {
        btn.innerText = originalText;
        btn.disabled = false;
    }
}

// 종목 삭제 기능
async function removeStock(symbol, name) {
    event.stopPropagation();
    // 삭제 확인 (토스트 → 실행)
    const card = document.getElementById('card_' + [...document.querySelectorAll('.stock-card')].findIndex(c => c.id && document.querySelector(`#${c.id} .stock-code`)?.textContent === symbol));
    try {
        const response = await fetch('/api/remove_stock', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ symbol: symbol })
        });
        const result = await response.json();
        if (result.status === 'success') {
            showToast(`🗑️ [${name}] 모니터링 목록에서 제거됨`, 'info');
            fetchDashboardData();
        } else {
            showToast(`❌ 삭제 실패: ${result.msg}`, 'error');
        }
    } catch (e) {
        showToast('삭제 중 오류가 발생했습니다.', 'error');
    }
}

// 토스트 알림 (alert 대체)
function showToast(msg, type = 'success') {
    let toast = document.getElementById('globalToast');
    if (!toast) {
        toast = document.createElement('div');
        toast.id = 'globalToast';
        toast.style.cssText = `
            position: fixed; bottom: 80px; left: 50%; transform: translateX(-50%) translateY(20px);
            background: rgba(20,22,30,0.97); border: 1px solid rgba(100,255,218,0.3);
            color: #e6f1ff; padding: 0.8rem 1.4rem; border-radius: 12px;
            font-size: 0.9rem; z-index: 9999; opacity: 0;
            transition: all 0.3s ease; white-space: nowrap;
            box-shadow: 0 8px 32px rgba(0,0,0,0.5);
        `;
        document.body.appendChild(toast);
    }
    const colors = { success: '#64ffda', error: '#ff5e5e', info: '#8892b0' };
    toast.style.borderColor = (colors[type] || '#64ffda') + '55';
    toast.style.color = colors[type] || '#64ffda';
    toast.textContent = msg;
    toast.style.opacity = '1';
    toast.style.transform = 'translateX(-50%) translateY(0)';
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(-50%) translateY(20px)';
    }, 3000);
}

// 엔터 키로도 추가 가능하도록 설정
const searchInput = document.getElementById('searchInput');
if (searchInput) {
    searchInput.addEventListener('keypress', function(e) {
        if (e.key === 'Enter') {
            addStock();
        }
    });
}

// 레거시 함수 제거 완료
