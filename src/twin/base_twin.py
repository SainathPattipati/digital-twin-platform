"""Base digital twin implementation with state synchronization."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Callable
from datetime import datetime
import asyncio
import logging
from enum import Enum


class TwinState(Enum):
    """Enumeration of possible digital twin states."""
    SYNCING = "syncing"
    SYNCHRONIZED = "synchronized"
    DEGRADED = "degraded"
    OFFLINE = "offline"


@dataclass
class SensorReading:
    """Single sensor measurement with metadata."""
    sensor_id: str
    value: float
    unit: str
    timestamp: datetime
    quality: float  # 0-1 confidence score

    def is_valid(self) -> bool:
        """Check if sensor reading quality is acceptable."""
        return self.quality >= 0.7


@dataclass
class TwinSnapshot:
    """Complete state snapshot of a digital twin at a point in time."""
    twin_id: str
    physical_id: str
    state: TwinState
    sensor_readings: Dict[str, SensorReading]
    derived_metrics: Dict[str, float]
    timestamp: datetime
    simulation_delta: float  # drift from physical (meters, degrees, etc.)


class BaseTwin(ABC):
    """Abstract base class for all digital twin types."""

    def __init__(
        self,
        twin_id: str,
        physical_id: str,
        config: Dict[str, Any]
    ) -> None:
        """
        Initialize base digital twin.

        Args:
            twin_id: Unique identifier for this digital twin
            physical_id: Reference to physical asset being mirrored
            config: Configuration parameters for twin behavior
        """
        self.twin_id = twin_id
        self.physical_id = physical_id
        self.config = config
        self.state = TwinState.OFFLINE
        self._sensor_readings: Dict[str, SensorReading] = {}
        self._derived_metrics: Dict[str, float] = {}
        self._update_callbacks: List[Callable[[TwinSnapshot], None]] = []
        self._logger = logging.getLogger(f"twin.{twin_id}")
        self._last_sync: Optional[datetime] = None
        self._sync_lag_ms: float = 0.0

    async def sync_from_physical(
        self,
        readings: Dict[str, SensorReading]
    ) -> None:
        """
        Synchronize twin state from physical sensor readings.

        This method validates incoming readings, updates internal state,
        and computes derived metrics. It also triggers registered callbacks.

        Args:
            readings: Dictionary mapping sensor_id to SensorReading
        """
        try:
            # Filter out low-quality readings
            valid_readings = {
                k: v for k, v in readings.items() if v.is_valid()
            }

            if not valid_readings:
                self.state = TwinState.DEGRADED
                self._logger.warning(
                    f"Twin {self.twin_id}: all sensor readings below quality threshold"
                )
                return

            sync_start = datetime.now()
            self._sensor_readings = valid_readings

            # Compute derived metrics from synchronized readings
            derived = await self.compute_derived_metrics()
            self._derived_metrics.update(derived)

            # Update sync timing
            self._last_sync = datetime.now()
            self._sync_lag_ms = (
                self._last_sync - sync_start
            ).total_seconds() * 1000

            if self.state != TwinState.DEGRADED:
                self.state = TwinState.SYNCHRONIZED

            # Notify all registered callbacks
            snapshot = self.get_snapshot()
            for callback in self._update_callbacks:
                try:
                    callback(snapshot)
                except Exception as e:
                    self._logger.error(f"Callback error: {e}")

        except Exception as e:
            self._logger.error(f"Sync failed: {e}")
            self.state = TwinState.DEGRADED

    @abstractmethod
    async def compute_derived_metrics(self) -> Dict[str, float]:
        """
        Compute derived metrics from current sensor state.

        This method is implemented by subclasses to calculate
        application-specific metrics from raw sensor data.

        Returns:
            Dictionary mapping metric_name to metric_value
        """
        pass

    @abstractmethod
    async def run_simulation_step(
        self,
        delta_t: float
    ) -> Dict[str, float]:
        """
        Advance simulation by delta_t seconds.

        Returns predicted state after time advancement,
        useful for physics-based simulation or forecasting.

        Args:
            delta_t: Time step in seconds

        Returns:
            Dictionary of predicted state variables
        """
        pass

    async def what_if_simulation(
        self,
        parameter_changes: Dict[str, float],
        horizon_minutes: int = 60
    ) -> List[TwinSnapshot]:
        """
        Simulate effect of parameter changes over time horizon.

        Creates a parallel simulation branch without affecting
        the main synchronized twin state.

        Args:
            parameter_changes: Parameter deltas to apply
            horizon_minutes: How far into future to simulate

        Returns:
            List of TwinSnapshot objects showing predicted evolution
        """
        snapshots: List[TwinSnapshot] = []
        delta_t = 1.0  # 1-second simulation steps
        num_steps = int(horizon_minutes * 60)

        # Clone current state for simulation
        sim_state = dict(self._derived_metrics)

        for step in range(num_steps):
            # Apply parameter changes gradually
            if step == 0:
                for param, delta in parameter_changes.items():
                    if param in sim_state:
                        sim_state[param] += delta

            # Advance simulation
            predicted_state = await self.run_simulation_step(delta_t)
            sim_state.update(predicted_state)

            # Create snapshot every 60 steps (1 minute)
            if step % 60 == 0:
                snapshot = TwinSnapshot(
                    twin_id=self.twin_id,
                    physical_id=self.physical_id,
                    state=self.state,
                    sensor_readings=self._sensor_readings,
                    derived_metrics=sim_state.copy(),
                    timestamp=datetime.now(),
                    simulation_delta=0.0
                )
                snapshots.append(snapshot)

        return snapshots

    def get_snapshot(self) -> TwinSnapshot:
        """
        Return current twin state snapshot.

        Returns:
            TwinSnapshot with current state at snapshot time
        """
        return TwinSnapshot(
            twin_id=self.twin_id,
            physical_id=self.physical_id,
            state=self.state,
            sensor_readings=self._sensor_readings.copy(),
            derived_metrics=self._derived_metrics.copy(),
            timestamp=datetime.now(),
            simulation_delta=0.0
        )

    def on_update(
        self,
        callback: Callable[[TwinSnapshot], None]
    ) -> None:
        """
        Register callback for state updates.

        Callback is invoked whenever twin state synchronizes with
        physical asset. Use for real-time event streaming.

        Args:
            callback: Async function accepting TwinSnapshot
        """
        self._update_callbacks.append(callback)

    def get_health_score(self) -> float:
        """
        Get overall twin health score (0-100).

        Override in subclasses for custom health computation.

        Returns:
            Health score 0-100, with 100 being fully healthy
        """
        if self.state == TwinState.OFFLINE:
            return 0.0
        elif self.state == TwinState.DEGRADED:
            return 50.0
        else:
            return 100.0
