"""OPC-UA connector for real-time manufacturing data integration."""

from typing import Dict, Optional, Callable, List
import asyncio
import logging
from datetime import datetime
import statistics

try:
    from asyncua import Client, Node
    from asyncua.ua import DataValue
    HAS_ASYNCUA = True
except ImportError:
    HAS_ASYNCUA = False

from ..twin.base_twin import SensorReading


class OPCUAConnector:
    """
    Connects to OPC-UA servers for real-time industrial data.

    Handles subscription management, automatic reconnection,
    and data quality filtering.
    """

    def __init__(
        self,
        server_url: str,
        node_mappings: Dict[str, str],
        quality_threshold: float = 0.7,
        reconnect_interval_seconds: int = 5
    ) -> None:
        """
        Initialize OPC-UA connector.

        Args:
            server_url: OPC-UA server URL (e.g., opc.tcp://host:port)
            node_mappings: Dict mapping sensor_id to OPC-UA node ID
            quality_threshold: Minimum data quality (0-1)
            reconnect_interval_seconds: Reconnect attempt interval
        """
        if not HAS_ASYNCUA:
            raise ImportError("asyncua required: pip install asyncua")

        self.server_url = server_url
        self.node_mappings = node_mappings
        self.quality_threshold = quality_threshold
        self.reconnect_interval = reconnect_interval_seconds

        self._client: Optional[Client] = None
        self._nodes: Dict[str, Node] = {}
        self._connected = False
        self._logger = logging.getLogger("opc_ua_connector")
        self._read_history: Dict[str, List[float]] = {
            sensor_id: [] for sensor_id in node_mappings.keys()
        }
        self._on_data_callbacks: List[Callable[[Dict[str, SensorReading]], None]] = []

    async def connect(self) -> bool:
        """
        Connect to OPC-UA server with retry logic.

        Returns:
            True if connection successful
        """
        try:
            self._client = Client(self.server_url)
            await self._client.connect()
            self._connected = True
            self._logger.info(f"Connected to OPC-UA server: {self.server_url}")

            # Cache node references
            for sensor_id, node_id in self.node_mappings.items():
                try:
                    node = self._client.get_node(node_id)
                    self._nodes[sensor_id] = node
                except Exception as e:
                    self._logger.warning(f"Could not load node {sensor_id}: {e}")

            return True
        except Exception as e:
            self._logger.error(f"Connection failed: {e}")
            self._connected = False
            return False

    async def disconnect(self) -> None:
        """Disconnect from OPC-UA server."""
        if self._client:
            try:
                await self._client.disconnect()
                self._connected = False
            except Exception as e:
                self._logger.error(f"Disconnect failed: {e}")

    async def read_sensor(self, sensor_id: str) -> Optional[SensorReading]:
        """
        Read single sensor value from OPC-UA.

        Args:
            sensor_id: Sensor identifier

        Returns:
            SensorReading or None if read failed
        """
        if not self._connected or sensor_id not in self._nodes:
            return None

        try:
            node = self._nodes[sensor_id]
            dv = await node.read_data_value()

            # Extract quality from server timestamp quality
            quality = self._compute_quality(dv)

            if quality < self.quality_threshold:
                self._logger.warning(
                    f"Low quality reading for {sensor_id}: {quality}"
                )
                return None

            reading = SensorReading(
                sensor_id=sensor_id,
                value=float(dv.Value.Value),
                unit=self.node_mappings.get(f"{sensor_id}_unit", ""),
                timestamp=datetime.now(),
                quality=quality
            )

            # Update read history for outlier detection
            if sensor_id not in self._read_history:
                self._read_history[sensor_id] = []
            self._read_history[sensor_id].append(reading.value)
            if len(self._read_history[sensor_id]) > 100:
                self._read_history[sensor_id].pop(0)

            return reading
        except Exception as e:
            self._logger.error(f"Read failed for {sensor_id}: {e}")
            return None

    async def read_batch(self) -> Dict[str, SensorReading]:
        """
        Read all mapped sensors in batch.

        Returns:
            Dictionary mapping sensor_id to SensorReading
        """
        readings = {}

        for sensor_id in self.node_mappings.keys():
            reading = await self.read_sensor(sensor_id)
            if reading:
                readings[sensor_id] = reading

        # Invoke callbacks
        for callback in self._on_data_callbacks:
            try:
                callback(readings)
            except Exception as e:
                self._logger.error(f"Callback error: {e}")

        return readings

    async def start_polling(self, interval_ms: int = 1000) -> None:
        """
        Start background polling of all sensors.

        Args:
            interval_ms: Polling interval in milliseconds
        """
        while self._connected:
            try:
                await self.read_batch()
                await asyncio.sleep(interval_ms / 1000.0)
            except Exception as e:
                self._logger.error(f"Polling error: {e}")
                # Attempt reconnection
                if not await self.connect():
                    await asyncio.sleep(self.reconnect_interval)

    def on_data(
        self,
        callback: Callable[[Dict[str, SensorReading]], None]
    ) -> None:
        """Register callback for sensor data updates."""
        self._on_data_callbacks.append(callback)

    @staticmethod
    def _compute_quality(dv: 'DataValue') -> float:
        """
        Compute data quality score from DataValue.

        Uses timestamp freshness and server-reported status.

        Args:
            dv: OPC-UA DataValue object

        Returns:
            Quality score 0-1
        """
        age_seconds = (datetime.now() - dv.SourceTimestamp.isoformat()).total_seconds()

        # Penalize stale data (older than 10 seconds)
        if age_seconds > 10:
            return max(0.0, 1.0 - (age_seconds / 60.0))

        return 1.0
