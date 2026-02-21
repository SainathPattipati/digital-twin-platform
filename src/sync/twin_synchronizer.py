"""Coordinates data flow from OPC-UA to digital twins."""

from typing import Dict, Any, Optional, List
import asyncio
import logging
from datetime import datetime, timedelta

from ..twin.base_twin import SensorReading


class TwinSynchronizer:
    """
    High-level synchronizer managing data flow from sources to twins.
    
    Handles rate limiting, buffering, and data quality management.
    """

    def __init__(
        self,
        max_rate_hz: float = 10.0,
        buffer_size: int = 100,
        interpolation_enabled: bool = True
    ) -> None:
        """
        Initialize twin synchronizer.

        Args:
            max_rate_hz: Maximum sync frequency in Hz
            buffer_size: Internal buffer for delayed data
            interpolation_enabled: Enable missing data interpolation
        """
        self.max_rate_hz = max_rate_hz
        self.min_interval_ms = 1000.0 / max_rate_hz
        self.buffer_size = buffer_size
        self.interpolation_enabled = interpolation_enabled

        self._logger = logging.getLogger("twin_synchronizer")
        self._last_sync_time: Optional[datetime] = None
        self._data_buffer: Dict[str, List[SensorReading]] = {}
        self._sync_lag_history: List[float] = []

    async def sync_with_rate_limiting(
        self,
        twin_id: str,
        readings: Dict[str, SensorReading],
        on_sync_callback
    ) -> bool:
        """
        Synchronize twin with rate limiting.

        Args:
            twin_id: Target twin ID
            readings: Sensor readings to sync
            on_sync_callback: Async callback function

        Returns:
            True if sync performed, False if rate-limited
        """
        now = datetime.now()

        # Check rate limit
        if self._last_sync_time:
            elapsed_ms = (now - self._last_sync_time).total_seconds() * 1000
            if elapsed_ms < self.min_interval_ms:
                # Buffer the data instead
                self._buffer_readings(twin_id, readings)
                return False

        # Perform sync
        await on_sync_callback(readings)
        self._last_sync_time = now

        # Track sync lag
        lag_ms = (datetime.now() - now).total_seconds() * 1000
        self._sync_lag_history.append(lag_ms)
        if len(self._sync_lag_history) > 100:
            self._sync_lag_history.pop(0)

        return True

    def _buffer_readings(
        self,
        twin_id: str,
        readings: Dict[str, SensorReading]
    ) -> None:
        """Buffer readings for later processing."""
        if twin_id not in self._data_buffer:
            self._data_buffer[twin_id] = []

        for sensor_id, reading in readings.items():
            self._data_buffer[twin_id].append(reading)

            # Maintain buffer size
            if len(self._data_buffer[twin_id]) > self.buffer_size:
                self._data_buffer[twin_id].pop(0)

    def get_buffered_readings(
        self,
        twin_id: str,
        max_age_seconds: float = 10.0
    ) -> Dict[str, SensorReading]:
        """
        Get buffered readings for a twin.

        Args:
            twin_id: Target twin ID
            max_age_seconds: Only return readings newer than this

        Returns:
            Dictionary of sensor readings
        """
        if twin_id not in self._data_buffer:
            return {}

        now = datetime.now()
        cutoff_time = now - timedelta(seconds=max_age_seconds)

        buffered = {
            s.sensor_id: s for s in self._data_buffer[twin_id]
            if s.timestamp > cutoff_time
        }

        return buffered

    def get_sync_statistics(self) -> Dict[str, float]:
        """Get synchronization performance statistics."""
        if not self._sync_lag_history:
            return {"avg_lag_ms": 0.0, "max_lag_ms": 0.0}

        return {
            "avg_lag_ms": sum(self._sync_lag_history) / len(self._sync_lag_history),
            "max_lag_ms": max(self._sync_lag_history),
            "min_lag_ms": min(self._sync_lag_history),
            "samples": len(self._sync_lag_history)
        }
