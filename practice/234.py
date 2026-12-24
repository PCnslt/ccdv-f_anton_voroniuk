from AlgorithmImports import *
from collections import deque


class IntradayMomentumLiveReady(QCAlgorithm):
    """
    Universal Multi-Asset Intraday Momentum (v17 baseline + targeted risk overlay)
    Why v16 dropped drawdown to 6.20% (our lowest ever) but cut Net Profit to 128.95%:
      1. `cold_equity_curve` (`equity < equity_sma20`) + `dd_throttle_threshold = 0.06` throttled
         position size in half *too often* during normal 2%–3% equity fluctuations, starving
         compounding right when the strategy rebounded out of dips.
      2. Bear-market Mean-Reversion (`MR`) trades had a smaller profit target (`+1.4 * avg_move`)
         that took up one of the 2 concurrent slots (`max_concurrent_positions = 2`), blocking
         higher-payoff momentum breakout runners.
    Baseline strategy parameters are preserved. This version adds targeted
    selloff handling, intrabar stop checks, and risk-first event ordering.
    No backtest return or drawdown is guaranteed.

    Original research notes:
      Baseline entry, sizing, trailing-runner, and portfolio control parameters are
      intentionally retained. Selloff exits are selective rather than market-wide.
    """

    # ========== USER CONFIGURATION (Add/Remove ANY Liquid Tickers Here) ==========
    TICKERS = ["SPY", "QQQ", "TSLA", "NVDA"]
    MARKET_REGIME_TICKER = "SPY"           # Reference index for relative strength & market regime
    BACKTEST_INITIAL_CASH = 100000         # Ignored in live trading (uses actual broker cash)
    EXTENDED_HOURS = False                 # Set True for pre-market/after-hours/overnight sessions

    def Initialize(self):
        self.SetStartDate(2015, 1, 1)
        self.SetEndDate(2024, 12, 31)
        self.SetCash(self.BACKTEST_INITIAL_CASH)
        self.SetBrokerageModel(BrokerageName.InteractiveBrokersBrokerage)

        # ========== STRATEGY PARAMETERS (v13 0.987 Sharpe Core) ==========
        self.vix_panic_cap = 35.0              # Half size in extreme panic (VIX > 35)
        self.vix_spike_ratio = 1.15            # VIX > 1.15x its 10-day SMA = active selloff
        self.vix_min_short = 16.5              # Lower VIX floor when VIX is spiking
        self.k_long_etf = 0.80
        self.k_long_stock = 0.95
        self.k_short_etf = 0.85
        self.k_short_stock = 1.05
        self.lookback_days = 14
        self.rvol_mult = 1.05
        self.entry_cutoff_hour = 14            # Entries 9:30-14:30; trail winners until close
        self.entry_cutoff_minute = 30

        # Minimum volatility-to-fee filter (auto-adapts by asset volatility)
        self.min_move_pct_etf = 0.0020         # ETF avg_move >= 0.20%
        self.min_move_pct_stock = 0.0050       # Stock avg_move >= 0.50%

        # ========== HIGH-COMPOUNDING VOLATILITY-TARGETED SIZING ==========
        self.max_concurrent_positions = min(2, max(1, len(self.TICKERS)))
        self.target_daily_vol_per_slot = 0.0120  # Target 1.20% daily vol per active slot
        self.base_risk_per_trade = 0.024         # 2.4% stop-loss risk ceiling per trade
        self.max_etf_weight = 0.80               # Up to 80% equity for broad ETFs
        self.max_stock_weight = 0.42             # Up to 42% equity for individual stocks
        self.target_portfolio_leverage = 1.60    # Safe ceiling under 2.0x RegT margin
        self.min_risk_pct = 0.0015               # Min 0.15% stop distance (split-safe)
        self.runner_trail_multiplier = 1.50       # Wider trail hypothesis to retain trend runners
        self.runner_profit_lock_r = 2.00         # Begin locking gains after +2R
        self.runner_profit_floor_r = 0.50        # Preserve at least +0.5R after +2R is reached

        # ========== PORTFOLIO-LEVEL DIP SHIELD & CIRCUIT BREAKERS ==========
        self.max_intraday_giveback_pct = 0.0145  # Portfolio HWM trail: flatten if equity drops 1.45% from intraday peak
        self.dd_throttle_threshold = 0.075       # Halve risk only if >7.5% below all-time peak equity
        self.max_daily_loss_pct = 0.020          # 2.0% hard daily loss halt
        self.max_total_drawdown_pct = 0.25       # 25% emergency kill switch
        self.max_symbol_consec_losses = 2        # Per-symbol daily loss limit
        self.slot_count = 13

        # ========== RUNTIME STATE ==========
        self.peak_equity = 0.0
        self.intraday_peak_equity = 0.0
        self.emergency_stop = False
        self.day_start_equity = None
        self.trading_halted_today = False
        self.last_portfolio_date = None
        self.pending_candidates = []

        self.symbols = []
        self.is_etf = {}
        self.regime_symbol = None
        self.ema20 = {}
        self.daily_ret_hist = {}
        self.state = {}

        all_tickers = list(dict.fromkeys([self.MARKET_REGIME_TICKER] + list(self.TICKERS)))
        self.tradeable_set = set(self.TICKERS)

        for ticker in all_tickers:
            eq = self.AddEquity(
                ticker,
                Resolution.Minute,
                extendedMarketHours=self.EXTENDED_HOURS,
            )
            sym = eq.Symbol
            if ticker == self.MARKET_REGIME_TICKER:
                self.regime_symbol = sym
            if ticker in self.tradeable_set:
                self.symbols.append(sym)

            etf_flag = self._detect_is_etf(ticker)
            self.is_etf[sym] = etf_flag

            slip = 0.00002 if etf_flag else 0.0002
            eq.SetSlippageModel(ConstantSlippageModel(slip))
            eq.SetFeeModel(ConstantFeeModel(1.00))

            self.ema20[sym] = self.SMA(sym, 20, Resolution.Daily)
            self.daily_ret_hist[sym] = deque(maxlen=20)
            self.state[sym] = self._new_state()
            self.Consolidate(sym, TimeSpan.FromMinutes(30), self.OnBar)

        self.all_watched_symbols = list(self.state.keys())
        self.SetBenchmark(self.regime_symbol)

        try:
            self.vix = self.AddIndex("VIX", Resolution.Minute).Symbol
            self.vix_sma10 = self.SMA(self.vix, 10, Resolution.Daily)
            self.use_vix = True
        except Exception:
            self.vix = None
            self.vix_sma10 = None
            self.use_vix = False

        self.SetWarmUp(TimeSpan.FromDays(45))

        if not self.EXTENDED_HOURS:
            self.Schedule.On(
                self.DateRules.EveryDay(self.regime_symbol),
                self.TimeRules.BeforeMarketClose(self.regime_symbol, 5),
                self.FlattenAll,
            )

    def _detect_is_etf(self, ticker):
        known_etfs = {
            "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI",
            "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC", "SMH", "SOXX", "ARKK",
            "TQQQ", "SQQQ", "SOXL", "SOXS", "UPRO", "SPXU", "GLD", "SLV", "TLT"
        }
        return ticker.upper() in known_etfs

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
            'pending_ticket': None,
            'pending_time': None,
            'daily_consec_losses': 0,
            'multi_day_consec_losses': 0,
            'halted_today': False,
            'trades': 0,
            'wins': 0,
            'net_pnl_dollars': 0.0,
        }

    def _is_margin_account(self):
        return self.BrokerageModel.AccountType == AccountType.Margin

    def _effective_leverage_cap(self):
        return self.target_portfolio_leverage if self._is_margin_account() else 0.98

    def _intraday_return(self, symbol):
        st = self.state[symbol]
        if st['day_open'] and st['day_open'] > 0 and st['last_close']:
            return (st['last_close'] - st['day_open']) / st['day_open']
        return 0.0

    def _realized_daily_vol(self, symbol):
        rets = self.daily_ret_hist[symbol]
        if len(rets) < 5:
            return 0.012 if self.is_etf.get(symbol, False) else 0.030
        mean_r = sum(rets) / len(rets)
        var_r = sum((r - mean_r) ** 2 for r in rets) / max(len(rets) - 1, 1)
        return max(var_r ** 0.5, 0.005)

    def _is_market_open_for_orders(self, symbol):
        if self.EXTENDED_HOURS:
            return True
        sec = self.Securities[symbol]
        return sec.Exchange.Hours.IsOpen(self.Time + timedelta(minutes=6), False)

    def _sync_live_ticket(self, symbol):
        st = self.state[symbol]
        ticket = st['pending_ticket']
        if ticket is None:
            return

        if ticket.Status == OrderStatus.Filled:
            fill_price = ticket.AverageFillPrice
            if fill_price > 0:
                st['entry_price'] = fill_price
                st['extreme_close'] = fill_price
            st['pending_ticket'] = None
            st['pending_time'] = None
        elif ticket.Status in (OrderStatus.Canceled, OrderStatus.Invalid):
            self._reset_position_state(st)
        elif st['pending_time'] is not None and (self.Time - st['pending_time']).total_seconds() > 60:
            ticket.Cancel("Stale entry limit order (>60s)")
            if not self.Portfolio[symbol].Invested:
                self._reset_position_state(st)
            else:
                st['pending_ticket'] = None
                st['pending_time'] = None

    def _reset_position_state(self, st):
        st['direction'] = 0
        st['stop'] = None
        st['entry_price'] = None
        st['initial_risk'] = None
        st['extreme_close'] = None
        st['trail_distance'] = None
        st['pending_ticket'] = None
        st['pending_time'] = None

    def OnData(self, data):
        if self.IsWarmingUp or self.emergency_stop:
            return

        equity = self.Portfolio.TotalPortfolioValue
        if equity is None or equity <= 0:
            return

        if equity > self.peak_equity:
            self.peak_equity = equity

        total_dd = (
            (self.peak_equity - equity) / self.peak_equity
            if self.peak_equity > 0 else 0.0
        )
        if total_dd >= self.max_total_drawdown_pct:
            self.emergency_stop = True
            self.Liquidate()
            self.Debug("EMERGENCY HALT: Drawdown {:.2%}".format(total_dd))
            return

        if self.last_portfolio_date != self.Time.date():
            self.last_portfolio_date = self.Time.date()
            self.day_start_equity = equity
            self.intraday_peak_equity = equity
            self.trading_halted_today = False
            for symbol in self.all_watched_symbols:
                self.state[symbol]['daily_consec_losses'] = 0
                self.state[symbol]['halted_today'] = False

        if equity > self.intraday_peak_equity:
            self.intraday_peak_equity = equity

        if (not self.trading_halted_today and self.day_start_equity
                and self.day_start_equity > 0):
            pnl_pct = (equity - self.day_start_equity) / self.day_start_equity
            giveback = (
                (self.intraday_peak_equity - equity) / self.intraday_peak_equity
                if self.intraday_peak_equity > 0 else 0.0
            )
            if (pnl_pct <= -self.max_daily_loss_pct
                    or giveback >= self.max_intraday_giveback_pct):
                self.trading_halted_today = True
                self.pending_candidates = []
                for symbol in self.symbols:
                    if (self.state[symbol]['direction'] != 0
                            or self.Portfolio[symbol].Invested):
                        self._exit_symbol(symbol, "portfolio_dip_shield")
                return

        # Update minute data and evaluate existing stops before any new allocation.
        for symbol in self.all_watched_symbols:
            if symbol in self.symbols:
                self._sync_live_ticket(symbol)
            if not data.ContainsKey(symbol):
                continue
            bar = data[symbol]
            if bar is None or bar.Volume <= 0:
                continue
            self._process_bar(symbol, bar)

        # Protect weak long positions during confirmed broad-market selloffs,
        # while allowing relatively strong positions and short positions to run.
        self._apply_selloff_overlay()

        # Entries are always the last step, after portfolio risk checks.
        if self.pending_candidates and not self.trading_halted_today:
            self._allocate_candidates()

    def _selloff_context(self):
        spy_ret = self._intraday_return(self.regime_symbol)
        spy_gap = 0.0
        spy_st = self.state[self.regime_symbol]
        if (spy_st['prev_close'] and spy_st['prev_close'] > 0
                and spy_st['day_open']):
            spy_gap = (spy_st['day_open'] - spy_st['prev_close']) / spy_st['prev_close']

        vix_valid = False
        vix_price = 0.0
        vix_spiking = False
        if self.use_vix:
            vix_sec = self.Securities[self.vix]
            if vix_sec.Price > 0:
                vix_valid = True
                vix_price = float(vix_sec.Price)
                if (self.vix_sma10 is not None and self.vix_sma10.IsReady
                        and self.vix_sma10.Current.Value > 0):
                    vix_spiking = (
                        vix_price / float(self.vix_sma10.Current.Value)
                        >= self.vix_spike_ratio
                    )

        active = (
            (vix_spiking and vix_price >= self.vix_min_short)
            or spy_ret <= -0.010
            or (spy_gap <= -0.008 and spy_ret < 0)
        )
        return active, spy_ret, spy_gap, vix_valid, vix_price, vix_spiking

    def _apply_selloff_overlay(self):
        active, spy_ret, _, _, _, _ = self._selloff_context()
        if not active:
            return

        for symbol in self.symbols:
            st = self.state[symbol]
            if st['direction'] != 1 or st['entry_price'] is None:
                continue
            if st['vwap_v'] <= 0 or st['initial_risk'] is None:
                continue

            price = float(st['last_close'] or self.Securities[symbol].Price)
            entry = float(st['entry_price'])
            risk = float(st['initial_risk'])
            if price <= 0 or risk <= 0:
                continue

            vwap = st['vwap_pv'] / st['vwap_v']
            relative_strength = self._intraday_return(symbol) - spy_ret
            open_r = (price - entry) / risk
            weak_tape = price < vwap and relative_strength < 0

            if not weak_tape:
                continue

            # Cut only a materially losing, underperforming long. Do not
            # liquidate every long merely because SPY or VIX is under stress.
            if open_r <= -0.35 and self._is_market_open_for_orders(symbol):
                self._exit_symbol(symbol, "selloff_weak_relative_strength")
                continue

            # Otherwise reduce giveback risk without capping strong winners.
            if open_r >= 0.50:
                protected_stop = entry + 0.10 * risk
            else:
                protected_stop = entry - 0.25 * risk
            st['stop'] = max(float(st['stop']), protected_stop)

    def _process_bar(self, symbol, bar):
        st = self.state[symbol]

        is_rth_open = (self.Time.hour == 9 and self.Time.minute == 30)
        if st['current_date'] != self.Time.date() or is_rth_open:
            if st['current_date'] != self.Time.date():
                if st['prev_close'] and st['prev_close'] > 0 and st['last_close']:
                    daily_ret = (st['last_close'] - st['prev_close']) / st['prev_close']
                    self.daily_ret_hist[symbol].append(daily_ret)
                st['current_date'] = self.Time.date()
                st['prev_close'] = st['last_close'] if st['last_close'] is not None else bar.Open
            st['day_open'] = bar.Open
            st['vwap_pv'] = 0.0
            st['vwap_v'] = 0.0
            st['slot'] = 0
            st['slot_delta'] = 0.0
            st['slot_volume'] = 0.0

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

        # Check the previously active stop against this minute bar's range
        # before moving the trailing stop using this bar's closing information.
        if (st['direction'] != 0 and st['stop'] is not None
                and self._is_market_open_for_orders(symbol)):
            if st['direction'] == 1 and bar.Low <= st['stop']:
                self._exit_symbol(symbol, "intrabar_stop_long")
                return
            if st['direction'] == -1 and bar.High >= st['stop']:
                self._exit_symbol(symbol, "intrabar_stop_short")
                return

        # Preserve the original uncapped trend-day runner exit logic.
        if st['direction'] != 0 and st['stop'] is not None and st['initial_risk'] is not None:
            d = st['direction']
            open_profit = (bar.Close - st['entry_price']) * d
            r_multiple = open_profit / st['initial_risk'] if st['initial_risk'] > 0 else 0.0

            if r_multiple >= 1.0:
                be_stop = st['entry_price'] + d * (0.10 * st['initial_risk'])
                st['stop'] = max(st['stop'], be_stop) if d == 1 else min(st['stop'], be_stop)

            if d == 1:
                if bar.Close > st['extreme_close']:
                    st['extreme_close'] = bar.Close
                if (st['extreme_close'] - st['entry_price']) >= 1.35 * st['initial_risk']:
                    st['stop'] = max(st['stop'], st['extreme_close'] - st['trail_distance'])
                if r_multiple >= self.runner_profit_lock_r:
                    profit_floor = st['entry_price'] + self.runner_profit_floor_r * st['initial_risk']
                    st['stop'] = max(st['stop'], profit_floor)
                if bar.Close < st['stop'] and self._is_market_open_for_orders(symbol):
                    self._exit_symbol(symbol, "stop_or_trail_long")
            else:
                if bar.Close < st['extreme_close']:
                    st['extreme_close'] = bar.Close
                if (st['entry_price'] - st['extreme_close']) >= 1.35 * st['initial_risk']:
                    st['stop'] = min(st['stop'], st['extreme_close'] + st['trail_distance'])
                if r_multiple >= self.runner_profit_lock_r:
                    profit_floor = st['entry_price'] - self.runner_profit_floor_r * st['initial_risk']
                    st['stop'] = min(st['stop'], profit_floor)
                if bar.Close > st['stop'] and self._is_market_open_for_orders(symbol):
                    self._exit_symbol(symbol, "stop_or_trail_short")

    def OnBar(self, bar):
        if self.IsWarmingUp or self.emergency_stop:
            return
        symbol = bar.Symbol
        st = self.state[symbol]

        if bar.Time.date() != st['current_date'] or st['vwap_v'] <= 0 or st['day_open'] is None:
            return
        if not self.ema20[symbol].IsReady:
            return

        in_rth = (
            (bar.Time.hour == 9 and bar.Time.minute >= 30)
            or (10 <= bar.Time.hour < 16)
        )

        vwap = st['vwap_pv'] / st['vwap_v']
        current_slot_delta = st['slot_delta']
        current_slot_vol = st['slot_volume']
        st['slot_delta'] = 0.0
        st['slot_volume'] = 0.0

        if in_rth:
            slot = st['slot']
            st['slot'] += 1
            if 0 <= slot < self.slot_count:
                st['noise_hist'][slot].append(abs(bar.Close - st['day_open']))
                st['vol_hist'][slot].append(current_slot_vol)
                if len(st['noise_hist'][slot]) < self.lookback_days:
                    return
            else:
                return
        else:
            slot = 0 if bar.Time.hour < 9 else (self.slot_count - 1)
            if len(st['noise_hist'][slot]) < self.lookback_days:
                return

        if symbol not in self.symbols:
            return

        avg_move = sum(st['noise_hist'][slot]) / len(st['noise_hist'][slot])
        avg_vol = sum(st['vol_hist'][slot]) / len(st['vol_hist'][slot])
        if avg_move <= 0 or avg_vol <= 0:
            return

        close = bar.Close
        if st['direction'] != 0:
            self._manage(symbol, close, vwap)
            return

        if not self._is_market_open_for_orders(symbol):
            return
        if not self.EXTENDED_HOURS:
            if bar.EndTime.hour > self.entry_cutoff_hour or (
                bar.EndTime.hour == self.entry_cutoff_hour
                and bar.EndTime.minute > self.entry_cutoff_minute
            ):
                return
        if self.trading_halted_today or st['halted_today']:
            return

        is_single_stock = not self.is_etf[symbol]
        min_move_req = self.min_move_pct_stock if is_single_stock else self.min_move_pct_etf
        if (avg_move / close) < min_move_req:
            return

        k_long = self.k_long_stock if is_single_stock else self.k_long_etf
        k_short = self.k_short_stock if is_single_stock else self.k_short_etf

        upper = max(st['day_open'], st['prev_close']) + k_long * avg_move
        lower = min(st['day_open'], st['prev_close']) - k_short * avg_move

        vix_valid = False
        vix_price = 0.0
        vix_spiking = False
        if self.use_vix:
            vix_sec = self.Securities[self.vix]
            if vix_sec.Price > 0:
                vix_valid = True
                vix_price = vix_sec.Price
                if self.vix_sma10 is not None and self.vix_sma10.IsReady and self.vix_sma10.Current.Value > 0:
                    vix_spiking = (vix_price / self.vix_sma10.Current.Value) >= self.vix_spike_ratio

        spy_ret = self._intraday_return(self.regime_symbol) if self.regime_symbol else 0.0
        spy_gap = 0.0
        if self.regime_symbol:
            spy_st = self.state[self.regime_symbol]
            if spy_st['prev_close'] and spy_st['prev_close'] > 0 and spy_st['day_open']:
                spy_gap = (spy_st['day_open'] - spy_st['prev_close']) / spy_st['prev_close']

        broad_selloff_active = vix_spiking or (spy_ret <= -0.010) or (spy_gap <= -0.008 and spy_ret < 0)

        is_short_regime = (close < self.ema20[symbol].Current.Value) or (vix_spiking and vix_price >= self.vix_min_short)
        short_vix_ok = (not vix_valid) or (vix_price >= self.vix_min_short)

        rvol_ratio = current_slot_vol / avg_vol
        rvol_ok = (not in_rth) or (rvol_ratio > self.rvol_mult)

        sym_ret = self._intraday_return(symbol)
        rel_strength_long = sym_ret - spy_ret
        rel_strength_short = spy_ret - sym_ret

        if (not broad_selloff_active
                and close > upper and close > vwap
                and current_slot_delta > 0 and rvol_ok):
            if is_single_stock and rel_strength_long <= 0:
                return
            init_stop = max(vwap, close - 1.15 * avg_move)
            rs_bonus = 1.0 + max(0.0, rel_strength_long * 20.0)
            score = ((close - upper) / avg_move) * rvol_ratio * rs_bonus
            self.pending_candidates.append((score, symbol, 1, close, init_stop, avg_move, vix_price))

        elif (self._is_margin_account()
              and close < lower and close < vwap and is_short_regime and short_vix_ok
              and current_slot_delta < 0 and rvol_ok):
            if is_single_stock and rel_strength_short <= 0:
                return
            init_stop = min(vwap, close + 1.15 * avg_move)
            rs_bonus = 1.0 + max(0.0, rel_strength_short * 20.0)
            spike_bonus = 1.25 if vix_spiking else 1.0
            score = ((lower - close) / avg_move) * rvol_ratio * rs_bonus * spike_bonus
            self.pending_candidates.append((score, symbol, -1, close, init_stop, avg_move, vix_price))

    def _allocate_candidates(self):
        candidates = sorted(self.pending_candidates, key=lambda x: x[0], reverse=True)
        self.pending_candidates = []
        selloff_active, _, _, _, _, _ = self._selloff_context()

        for score, symbol, direction, price, init_stop, avg_move, vix_price in candidates:
            if selloff_active and direction == 1:
                continue
            active_count = sum(1 for s in self.symbols if self.state[s]['direction'] != 0)
            if active_count >= self.max_concurrent_positions:
                break
            if self.state[symbol]['direction'] == 0:
                self._enter(symbol, direction, price, init_stop, avg_move, vix_price)

    def _manage(self, symbol, close, vwap):
        st = self.state[symbol]
        if st['stop'] is None or st['entry_price'] is None or st['initial_risk'] is None:
            return
        if st['direction'] == 1:
            if close - st['entry_price'] > 0.75 * st['initial_risk']:
                st['stop'] = max(st['stop'], vwap)
            if close < st['stop'] and self._is_market_open_for_orders(symbol):
                self._exit_symbol(symbol, "vwap_stop_30m")
        elif st['direction'] == -1:
            if st['entry_price'] - close > 0.75 * st['initial_risk']:
                st['stop'] = min(st['stop'], vwap)
            if close > st['stop'] and self._is_market_open_for_orders(symbol):
                self._exit_symbol(symbol, "vwap_stop_30m")

    def _enter(self, symbol, direction, price, stop, avg_move, vix_price):
        st = self.state[symbol]
        if self.emergency_stop or st['direction'] != 0 or price is None or price <= 0:
            return
        if not self._is_market_open_for_orders(symbol):
            return

        risk_per_share = abs(price - stop)
        if risk_per_share / price < self.min_risk_pct:
            return

        equity = self.Portfolio.TotalPortfolioValue
        if equity is None or equity <= 0:
            return

        in_drawdown = (
            self.peak_equity > 0
            and ((self.peak_equity - equity) / self.peak_equity) >= self.dd_throttle_threshold
        )
        is_panic_vix = vix_price > self.vix_panic_cap
        risk_mult = 0.5 if (in_drawdown or is_panic_vix or st['multi_day_consec_losses'] >= 4) else 1.0

        risk_dollars = equity * (self.base_risk_per_trade * risk_mult)
        qty_risk = int(risk_dollars / risk_per_share)

        asset_vol = self._realized_daily_vol(symbol)
        vol_target_dollars = equity * ((self.target_daily_vol_per_slot * risk_mult) / asset_vol)
        qty_vol = int(vol_target_dollars / price)

        sym_weight_cap = self.max_etf_weight if self.is_etf[symbol] else self.max_stock_weight
        qty_sym_cap = int((equity * sym_weight_cap * risk_mult) / price)

        lev_cap = self._effective_leverage_cap()
        active_exposure = sum(abs(self.Portfolio[s].HoldingsValue) for s in self.symbols)
        rem_exposure = max(0.0, (equity * lev_cap) - active_exposure)
        qty_port_cap = int(rem_exposure / price)

        free_margin = self.Portfolio.MarginRemaining
        bp_mult = 1.8 if self._is_margin_account() else 0.95
        qty_bp_cap = int(max(0.0, free_margin * bp_mult) / price)

        qty = min(qty_risk, qty_vol, qty_sym_cap, qty_port_cap, qty_bp_cap)
        if qty <= 0:
            return

        ticket = None
        if self.LiveMode:
            limit_price = round(price * (1.0 + direction * 0.0015), 2)
            ticket = self.LimitOrder(symbol, direction * qty, limit_price)
        else:
            self.MarketOrder(symbol, direction * qty)

        st['direction'] = direction
        st['stop'] = stop
        st['entry_price'] = price
        st['initial_risk'] = risk_per_share
        st['extreme_close'] = price
        st['trail_distance'] = self.runner_trail_multiplier * avg_move
        st['pending_ticket'] = ticket
        st['pending_time'] = self.Time if ticket is not None else None

    def _exit_symbol(self, symbol, reason, count_loss=True):
        st = self.state[symbol]
        if st['pending_ticket'] is not None:
            st['pending_ticket'].Cancel("Exiting position")

        if st['direction'] == 0:
            if self.Portfolio[symbol].Invested:
                self.Liquidate(symbol)
            return

        qty_held = abs(self.Portfolio[symbol].Quantity)
        exit_price = self.Securities[symbol].Price or st['entry_price']
        if st['entry_price'] and st['entry_price'] > 0:
            pnl_pct = (exit_price - st['entry_price']) / st['entry_price'] * st['direction']
            pnl_dollars = (exit_price - st['entry_price']) * st['direction'] * qty_held
        else:
            pnl_pct = 0.0
            pnl_dollars = 0.0

        self.Liquidate(symbol)

        st['trades'] += 1
        st['net_pnl_dollars'] += pnl_dollars
        if pnl_pct >= 0:
            st['wins'] += 1

        if pnl_pct < 0 and count_loss:
            st['daily_consec_losses'] += 1
            st['multi_day_consec_losses'] += 1
            if st['daily_consec_losses'] >= self.max_symbol_consec_losses:
                st['halted_today'] = True
        elif pnl_pct >= 0:
            st['daily_consec_losses'] = 0
            st['multi_day_consec_losses'] = 0

        self._reset_position_state(st)

    def FlattenAll(self):
        for symbol in self.symbols:
            if self.state[symbol]['direction'] != 0 or self.state[symbol]['pending_ticket'] is not None:
                self._exit_symbol(symbol, "eod_flatten", count_loss=False)
            elif self.Portfolio[symbol].Invested:
                self.Liquidate(symbol)

    def OnEndOfAlgorithm(self):
        for symbol in self.symbols:
            st = self.state[symbol]
            wr = (st['wins'] / st['trades'] * 100.0) if st['trades'] > 0 else 0.0
            status = "ACTIVE" if st['trades'] > 0 else "WARNING: 0 TRADES"
            self.Log(
                f"SUMMARY {symbol.Value} [{status}]: trades={st['trades']} "
                f"win_rate={wr:.1f}% gross_pnl=${st['net_pnl_dollars']:,.2f}"
            )
