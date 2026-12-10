"""Venue-neutral strategy and risk decision core.

This module plans paper actions only. It has no market-data connection,
credential handling, broker adapter, or order-submission capability.
"""
from dataclasses import dataclass
from math import isfinite
from typing import Protocol, Sequence

from agent import signal


@dataclass(frozen=True)
class StrategyDecision:
    """Desired position after a completed candle has been observed."""

    target_long: bool
    reason: str


@dataclass(frozen=True)
class RiskDecision:
    """Result of checking whether a proposed entry can be accepted."""

    approved: bool
    budget: float = 0.0
    reason: str = ""
    allocation_limit: float = 0.0


@dataclass(frozen=True)
class AgentDecision:
    """Structured plan consumed by the paper portfolio event layer."""

    action: str
    reason: str
    budget: float = 0.0
    allocation_limit: float = 0.0


class Strategy(Protocol):
    def decide(self, completed_closes: Sequence[float], *, currently_long: bool) -> StrategyDecision:
        """Return a target position using completed observations only."""


class RiskPolicy(Protocol):
    def approve_entry(self, *, cash: float, equity: float,
                      daily_loss_triggered: bool) -> RiskDecision:
        """Approve or block a new long entry and return its budget."""


@dataclass(frozen=True)
class SmaCrossoverStrategy:
    """Fixed fast/slow close-SMA target-position rule."""

    fast: int = 5
    slow: int = 20

    def __post_init__(self):
        if (isinstance(self.fast, bool) or isinstance(self.slow, bool)
                or not isinstance(self.fast, int) or not isinstance(self.slow, int)
                or not (0 < self.fast < self.slow)):
            raise ValueError("SMA windows must satisfy 0 < fast < slow")

    def decide(self, completed_closes: Sequence[float], *, currently_long: bool) -> StrategyDecision:
        target = signal(completed_closes, self.fast, self.slow)
        if currently_long and not target:
            return StrategyDecision(False, "moving_average_exit")
        if not currently_long and target:
            return StrategyDecision(True, "moving_average_entry")
        return StrategyDecision(currently_long, "maintain_position")


@dataclass(frozen=True)
class AllocationRiskPolicy:
    """Paper entry limits matching the current portfolio engine defaults."""

    allocation: float = 0.20
    min_notional: float = 0.0

    def __post_init__(self):
        if not isfinite(self.allocation) or not (0 < self.allocation <= 1):
            raise ValueError("Allocation must be greater than 0 and at most 1")
        if not isfinite(self.min_notional) or self.min_notional < 0:
            raise ValueError("Minimum notional must be non-negative")

    def approve_entry(self, *, cash: float, equity: float,
                      daily_loss_triggered: bool) -> RiskDecision:
        if not isfinite(cash) or cash < 0:
            raise ValueError("Available cash must be finite and non-negative")
        if not isfinite(equity) or equity < 0:
            raise ValueError("Equity must be finite and non-negative")
        if daily_loss_triggered:
            return RiskDecision(False, reason="daily_loss_circuit_breaker")
        budget = min(cash, equity * self.allocation)
        if budget < self.min_notional:
            return RiskDecision(False, budget=budget, reason="below_minimum_notional")
        return RiskDecision(True, budget=budget, reason="approved",
                            allocation_limit=self.allocation)


@dataclass(frozen=True)
class TradingAgent:
    """Combine a strategy and risk policy into a safe paper action plan.

    Execution is deliberately outside this class. The current caller is the
    paper portfolio engine, which records accepted decisions and simulates
    fills at later candle opens.
    """

    strategy: Strategy
    risk_policy: RiskPolicy

    def decide(self, completed_closes: Sequence[float], *, currently_long: bool,
               cash: float, equity: float,
               daily_loss_triggered: bool) -> AgentDecision:
        strategy_decision = self.strategy.decide(
            completed_closes, currently_long=currently_long)
        if currently_long and not strategy_decision.target_long:
            return AgentDecision("SELL", strategy_decision.reason)
        if currently_long or not strategy_decision.target_long:
            return AgentDecision("HOLD", strategy_decision.reason)

        risk = self.risk_policy.approve_entry(
            cash=cash, equity=equity,
            daily_loss_triggered=daily_loss_triggered)
        if not risk.approved:
            return AgentDecision("BLOCK_BUY", risk.reason, budget=risk.budget)
        return AgentDecision("BUY", strategy_decision.reason,
                             budget=risk.budget,
                             allocation_limit=risk.allocation_limit)
