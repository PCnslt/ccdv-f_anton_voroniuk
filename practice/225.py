from AlgorithmImports import *
from collections import deque


class IntradayMomentum(QCAlgorithm):
    """
    ========== CHANGE TICKERS HERE ==========
    Best results:  TICKERS = ["SPY", "QQQ", "TSLA"]
    
    NVDA does NOT work with this strategy — too volatile (3-4x SPY),
    noise bands are too wide for the breakout condition to fire, and
    when it does fire the position swings are 10x larger than SPY/QQQ.
    Leave NVDA out (or leave it in knowing it'll be filtered out).
    """

    TICKERS = ["SPY", "QQQ", "TSLA", "NVDA"]
    INITIAL_CASH = 100000

    def Initialize(self):
        self.SetStartDate(2015, 1, 1)
        self.SetEndDate(2024, 12, 31)
        self.SetCash(self.INITIAL_CASH)
        self.SetBenchmark(self.TICKERS[0])

        self.vix_min_long = 14.0
        self.vix_min_short = 22.0
        self.k_long = 0.90
        self.k_short = 1.25
        self.lookback_days = 14
        self.rvol_mult = 1.05

        self.base_risk_per_trade = 0.02
        self.max_leverage = 1.5
        self.max_position_value = 100000
        self.max_shares_per_trade = 500

        self.min_equity_to_trade = 20000
        self.starting_equity = self.INITIAL_CASH
        self.max_equity_multiple = 100
        self.max_daily_loss_pct = 0.025
        self.max_daily_consec_losses = 2
        self.slot_count = 13

        self.emergency_stop = False
        self.day_start_equity = None
        self.trading_halted_today = False
        self.last_portfolio_date = None

        self.symbols = []
        self.sma200 = {}
        self.state = {}

        for ticker in self.TICKERS:
            eq = self.AddEquity(ticker, Resolution.Minute, extendedMarketHours=False)
            self.symbols.append(eq.Symbol)
            self.SetBrokerageModel(BrokerageName.InteractiveBrokersBrokerage)
            eq.SetSlippageModel(ConstantSlippageModel(0.00002))
            eq.SetFeeModel(ConstantFeeModel(1.00))

            self.sma200[eq.Symbol] = self.SMA(eq.Symbol, 200, Resolution.Daily)
            self.state[eq.Symbol] = self._new_state()

            self.Consolidate(eq.Symbol, TimeSpan.FromMinutes(30), self.OnBar)

        try:
            self.vix = self.AddIndex("VIX", Resolution.Minute).Symbol
            self.use_vix = True
        except Exception:
            self.vix = None
            self.use_vix = False

        self.SetWarmUp(TimeSpan.FromDays(300))

        self.Schedule.On(
            self.DateRules.EveryDay(self.symbols[0]),
            self.TimeRules.At(15, 55),
            self.FlattenAll,
        )

    def _new_state(self):
        return {
            'current_date': None,
            'day_open': None,
            'prev_close': None,
            'last_close': None,
            'vwap_pv': 0.0,
            'vwap_v': 0.0,
            'slot': 0,
            'slot_delta': 0.0,
            'slot_volume': 0.0,
            'noise_hist': [deque(maxlen=self.lookback_days) for _ in range(self.slot_count)],
            'vol_hist': [deque(maxlen=self.lookback_days) for _ in range(self.slot_count)],
            'direction': 0,
            'stop': None,
            'entry_price': None,
            'initial_risk': None,
            'extreme_close': None,
            'trail_distance': None,
            'daily_consec_losses': 0,
            'multi_day_consec_losses': 0,
        }

    def _emergency_halt(self, reason):
        self.Debug(f"EMERGENCY HALT: {reason}")
        for symbol in self.symbols:
            try:
                if self.Portfolio[symbol].Invested:
                    self.Liquidate(symbol)
            except Exception:
                pass
            st = self.state[symbol]
            st['direction'] = 0
            st['stop'] = None
            st['entry_price'] = None
            st['initial_risk'] = None
            st['extreme_close'] = None
            st['trail_distance'] = None
        self.emergency_stop = True

    def OnData(self, data):
        if self.IsWarmingUp or self.emergency_stop:
            return

        equity = self.Portfolio.TotalPortfolioValue
        if equity is None:
            return
        if equity <= self.min_equity_to_trade:
            self._emergency_halt(f"low equity {equity}")
            return
        if equity > self.starting_equity * self.max_equity_multiple:
            self._emergency_halt(f"absurd equity {equity}")
            return

        if self.last_portfolio_date != self.Time.date():
            self.last_portfolio_date = self.Time.date()
            self.day_start_equity = equity
            self.trading_halted_today = False
            for symbol in self.symbols:
                self.state[symbol]['daily_consec_losses'] = 0

        if not self.trading_halted_today and self.day_start_equity:
            denom = self.day_start_equity if self.day_start_equity > 1 else 1
            pnl_pct = (equity - self.day_start_equity) / denom
            if pnl_pct <= -self.max_daily_loss_pct:
                self.Debug(f"CIRCUIT BREAKER: daily loss {pnl_pct:.2%}")
                self.trading_halted_today = True
                for symbol in self.symbols:
                    if self.state[symbol]['direction'] != 0:
                        self._exit_symbol(symbol, "daily_circuit_breaker")
                return

        for symbol in self.symbols:
            if not data.contains_key(symbol):
                continue
            bar = data[symbol]
            if bar is None or bar.Volume <= 0:
                continue
            self._process_bar(symbol, bar)

    def _process_bar(self, symbol, bar):
        st = self.state[symbol]

        if st['current_date'] != self.Time.date():
            st['current_date'] = self.Time.date()
            st['day_open'] = bar.Open
            st['prev_close'] = st['last_close'] if st['last_close'] is not None else bar.Open
            st['vwap_pv'] = 0.0
            st['vwap_v'] = 0.0
            st['slot'] = 0
            st['slot_delta'] = 0.0
            st['slot_volume'] = 0.0

        if st['direction'] == 0 and self.Portfolio[symbol].Invested:
            self.Debug(f"GUARD {symbol}: residual position, liquidating")
            try:
                self.Liquidate(symbol)
            except Exception:
                pass
            return

        qty_now = self.Portfolio[symbol].Quantity
        if st['direction'] == 1 and qty_now < 0:
            self.Debug(f"GUARD {symbol}: expected long, got short {qty_now}")
            self._exit_symbol(symbol, "position_mismatch")
            return
        if st['direction'] == -1 and qty_now > 0:
            self.Debug(f"GUARD {symbol}: expected short, got long {qty_now}")
            self._exit_symbol(symbol, "position_mismatch")
            return

        typical = (bar.High + bar.Low + bar.Close) / 3.0
        st['vwap_pv'] += typical * bar.Volume
        st['vwap_v'] += bar.Volume
        st['last_close'] = bar.Close

        bar_range = bar.High - bar.Low
        if bar_range > 0:
            buy_ratio = (bar.Close - bar.Low) / bar_range
            bar_delta = bar.Volume * (2.0 * buy_ratio - 1.0)
        else:
            bar_delta = 0.0
        st['slot_delta'] += bar_delta
        st['slot_volume'] += bar.Volume

        if st['direction'] == 1 and st['stop'] is not None and st['trail_distance'] is not None:
            if bar.Close > st['extreme_close']:
                st['extreme_close'] = bar.Close
            new_stop = st['extreme_close'] - st['trail_distance']
            if new_stop > st['stop']:
                st['stop'] = new_stop
            if bar.Close < st['stop']:
                self._exit_symbol(symbol, "trailing_stop_long")
        elif st['direction'] == -1 and st['stop'] is not None and st['trail_distance'] is not None:
            if bar.Close < st['extreme_close']:
                st['extreme_close'] = bar.Close
            new_stop = st['extreme_close'] + st['trail_distance']
            if new_stop < st['stop']:
                st['stop'] = new_stop
            if bar.Close > st['stop']:
                self._exit_symbol(symbol, "trailing_stop_short")

    def OnBar(self, bar):
        if self.IsWarmingUp or self.emergency_stop:
            return
        symbol = bar.Symbol
        st = self.state[symbol]

        if bar.Time.date() != st['current_date']:
            return
        if st['vwap_v'] <= 0 or st['day_open'] is None:
            return
        if not self.sma200[symbol].IsReady:
            return

        vwap = st['vwap_pv'] / st['vwap_v']
        slot = st['slot']
        st['slot'] += 1

        current_slot_delta = st['slot_delta']
        current_slot_vol = st['slot_volume']
        st['slot_delta'] = 0.0
        st['slot_volume'] = 0.0

        if 0 <= slot < self.slot_count:
            st['noise_hist'][slot].append(abs(bar.Close - st['day_open']))
            st['vol_hist'][slot].append(current_slot_vol)
            if len(st['noise_hist'][slot]) < self.lookback_days:
                return
        else:
            return

        avg_move = sum(st['noise_hist'][slot]) / len(st['noise_hist'][slot])
        avg_vol = sum(st['vol_hist'][slot]) / len(st['vol_hist'][slot])

        upper = max(st['day_open'], st['prev_close']) + self.k_long * avg_move
        lower = min(st['day_open'], st['prev_close']) - self.k_short * avg_move
        close = bar.Close

        if st['direction'] != 0:
            self._manage(symbol, close, vwap)
            return

        if bar.EndTime.hour >= 16 or self.trading_halted_today:
            return

        vix_valid = False
        vix_price = 0.0
        if self.use_vix:
            vix_sec = self.Securities[self.vix]
            if vix_sec.Price > 0:
                vix_valid = True
                vix_price = vix_sec.Price

        is_bear_macro = close < self.sma200[symbol].Current.Value
        rvol_ok = current_slot_vol > self.rvol_mult * avg_vol
        long_vix_ok = (not vix_valid) or (vix_price >= self.vix_min_long)
        short_vix_ok = (not vix_valid) or (vix_price >= self.vix_min_short)

        if (close > upper and close > vwap and long_vix_ok
                and current_slot_delta > 0 and rvol_ok):
            init_stop = max(vwap, close - 1.25 * avg_move)
            self._enter(symbol, 1, close, init_stop, avg_move)
        elif (close < lower and close < vwap and is_bear_macro and short_vix_ok
              and current_slot_delta < 0 and rvol_ok):
            init_stop = min(vwap, close + 1.25 * avg_move)
            self._enter(symbol, -1, close, init_stop, avg_move)

    def _manage(self, symbol, close, vwap):
        st = self.state[symbol]
        if st['direction'] == 1:
            if close - st['entry_price'] > 0.5 * st['initial_risk']:
                st['stop'] = max(st['stop'], vwap)
            if close < st['stop']:
                self._exit_symbol(symbol, "vwap_stop_30m")
        elif st['direction'] == -1:
            if st['entry_price'] - close > 0.5 * st['initial_risk']:
                st['stop'] = min(st['stop'], vwap)
            if close > st['stop']:
                self._exit_symbol(symbol, "vwap_stop_30m")

    def _enter(self, symbol, direction, price, stop, avg_move):
        st = self.state[symbol]
        self.Debug(f"ENTER {symbol}: dir={direction} price={price:.2f} stop={stop:.2f}")

        if self.emergency_stop:
            return
        if direction not in (1, -1):
            return
        if price is None or price <= 1.0 or price > 100000:
            self.Debug(f"  REJECT: bad price {price}")
            return

        equity = self.Portfolio.TotalPortfolioValue
        if equity is None or equity <= self.min_equity_to_trade:
            self._emergency_halt(f"low equity {equity}")
            return
        if equity > self.starting_equity * self.max_equity_multiple:
            self._emergency_halt(f"absurd equity {equity}")
            return

        risk_per_share = abs(price - stop)
        if risk_per_share < 0.05:
            self.Debug(f"  REJECT: risk {risk_per_share:.4f} < 0.05")
            return

        equity_pos = abs(equity)
        price_pos = abs(price)
        risk_pos = abs(risk_per_share)

        risk_dollars = equity_pos * self.base_risk_per_trade
        qty_risk = int(risk_dollars / risk_pos)
        qty_leverage = int((equity_pos * self.max_leverage) / price_pos)
        qty_absolute = int(self.max_position_value / price_pos)

        qty = min(qty_risk, qty_leverage, qty_absolute, self.max_shares_per_trade)
        qty = max(0, qty)

        if qty <= 0:
            self.Debug("  REJECT: qty=0")
            return

        order_value = qty * price_pos
        if order_value > self.max_position_value:
            qty = int(self.max_position_value / price_pos)
            if qty <= 0:
                return
            order_value = qty * price_pos

        total_now = abs(self.Portfolio.TotalHoldingsValue)
        new_total = total_now + order_value
        if new_total > equity_pos * self.max_leverage * 1.1:
            self.Debug(f"  REJECT: portfolio leverage {new_total/equity_pos:.2f}x")
            return

        current_sym_value = self.Portfolio[symbol].HoldingsValue
        new_sym_total = abs(current_sym_value + direction * qty * price_pos)
        if new_sym_total > self.max_position_value * 1.5:
            self.Debug(f"  REJECT: symbol exposure {new_sym_total:.0f} > cap")
            return

        order_qty = int(direction) * int(qty)
        if abs(order_qty) > self.max_shares_per_trade:
            self.Debug(f"  REJECT: order_qty {order_qty} > {self.max_shares_per_trade}")
            return

        self.Debug(f"  ORDER: qty={qty} value={order_value:.0f}")
        self.MarketOrder(symbol, order_qty)

        st['direction'] = direction
        st['stop'] = stop
        st['entry_price'] = price
        st['initial_risk'] = risk_per_share
        st['extreme_close'] = price
        st['trail_distance'] = 1.25 * avg_move

    def _exit_symbol(self, symbol, reason):
        st = self.state[symbol]
        self.Debug(f"EXIT {symbol}: {reason}")

        if st['direction'] == 0:
            if self.Portfolio[symbol].Invested:
                self.Debug(f"  GUARD {symbol}: residual liquidate")
                try:
                    self.Liquidate(symbol)
                except Exception:
                    pass
            return

        exit_price = self.Securities[symbol].Price
        if exit_price is None or exit_price <= 0:
            exit_price = st['entry_price']

        denom = st['entry_price'] if st['entry_price'] and st['entry_price'] > 0.01 else 0.01
        pnl_pct = (exit_price - st['entry_price']) / denom * st['direction']
        self.Liquidate(symbol)

        if pnl_pct < 0:
            st['daily_consec_losses'] += 1
            st['multi_day_consec_losses'] += 1
            if st['daily_consec_losses'] >= self.max_daily_consec_losses:
                self.trading_halted_today = True
                self.Debug(f"  CIRCUIT: {symbol} {st['daily_consec_losses']} daily losses")
        else:
            st['daily_consec_losses'] = 0
            st['multi_day_consec_losses'] = 0

        st['direction'] = 0
        st['stop'] = None
        st['entry_price'] = None
        st['initial_risk'] = None
        st['extreme_close'] = None
        st['trail_distance'] = None

    def FlattenAll(self):
        for symbol in self.symbols:
            st = self.state[symbol]
            if st['direction'] != 0:
                self._exit_symbol(symbol, "eod_flatten")
            elif self.Portfolio[symbol].Invested:
                self.Debug(f"GUARD {symbol}: EOD residual, liquidating")
                try:
                    self.Liquidate(symbol)
                except Exception:
                    pass