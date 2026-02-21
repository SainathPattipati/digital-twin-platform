"""Process-level digital twin for manufacturing process monitoring."""

from typing import Dict, Any, Optional
from datetime import datetime
from enum import Enum
from dataclasses import dataclass
from .base_twin import BaseTwin, SensorReading


class ProcessState(Enum):
    """States in a manufacturing process lifecycle."""
    IDLE = "idle"
    SETUP = "setup"
    RUNNING = "running"
    FAULT = "fault"
    MAINTENANCE = "maintenance"


@dataclass
class GoldenBatch:
    """Reference optimal batch for comparison."""
    cycle_time_seconds: float
    throughput_units_per_hour: float
    yield_rate: float
    scrap_rate: float
    energy_per_unit_kwh: float


class ProcessTwin(BaseTwin):
    """
    Digital twin for manufacturing process monitoring.

    Tracks KPIs like cycle time, throughput, yield, and energy.
    Compares against golden batch references.
    """

    def __init__(
        self,
        twin_id: str,
        physical_id: str,
        process_type: str,
        config: Dict[str, Any]
    ) -> None:
        """
        Initialize process twin.

        Args:
            twin_id: Unique twin identifier
            physical_id: Reference to physical process
            process_type: Type of process (molding, extrusion, etc.)
            config: Process-specific configuration
        """
        super().__init__(twin_id, physical_id, config)
        self.process_type = process_type
        self.process_state = ProcessState.IDLE

        # Set golden batch reference
        self.golden_batch = GoldenBatch(
            cycle_time_seconds=config.get("cycle_time_seconds", 60.0),
            throughput_units_per_hour=config.get("throughput_uph", 60.0),
            yield_rate=config.get("target_yield", 0.98),
            scrap_rate=config.get("target_scrap", 0.02),
            energy_per_unit_kwh=config.get("energy_per_unit", 0.5)
        )

        self.units_produced: int = 0
        self.units_scrapped: int = 0
        self.process_start_time: Optional[datetime] = None

    async def compute_derived_metrics(self) -> Dict[str, float]:
        """
        Compute process-level KPIs from sensor data.

        Returns:
            Dictionary of process metrics including cycle time, yield, etc.
        """
        metrics: Dict[str, float] = {}

        # Extract key process sensors
        cycle_time = self._sensor_readings.get("cycle_time_seconds", SensorReading(
            "cycle_time_seconds", self.golden_batch.cycle_time_seconds, "s",
            datetime.now(), 1.0
        )).value

        throughput = self._sensor_readings.get("throughput_uph", SensorReading(
            "throughput_uph", self.golden_batch.throughput_units_per_hour, "units/h",
            datetime.now(), 1.0
        )).value

        yield_rate = self._sensor_readings.get("yield_rate", SensorReading(
            "yield_rate", self.golden_batch.yield_rate, "fraction",
            datetime.now(), 1.0
        )).value

        scrap_rate = self._sensor_readings.get("scrap_rate", SensorReading(
            "scrap_rate", self.golden_batch.scrap_rate, "fraction",
            datetime.now(), 1.0
        )).value

        energy_per_unit = self._sensor_readings.get("energy_per_unit", SensorReading(
            "energy_per_unit", self.golden_batch.energy_per_unit_kwh, "kWh",
            datetime.now(), 1.0
        )).value

        # Calculate deviations from golden batch
        cycle_time_deviation = (cycle_time - self.golden_batch.cycle_time_seconds) / \
                               self.golden_batch.cycle_time_seconds * 100.0
        throughput_deviation = (throughput - self.golden_batch.throughput_units_per_hour) / \
                               self.golden_batch.throughput_units_per_hour * 100.0
        yield_loss = (self.golden_batch.yield_rate - yield_rate) * 100.0

        metrics["cycle_time_seconds"] = cycle_time
        metrics["cycle_time_deviation_percent"] = cycle_time_deviation
        metrics["throughput_uph"] = throughput
        metrics["throughput_deviation_percent"] = throughput_deviation
        metrics["yield_rate"] = yield_rate
        metrics["yield_loss_percent"] = yield_loss
        metrics["scrap_rate"] = scrap_rate
        metrics["energy_per_unit_kwh"] = energy_per_unit

        # Process efficiency score (0-100)
        efficiency_score = await self._compute_efficiency_score(
            cycle_time_deviation,
            throughput_deviation,
            yield_loss
        )
        metrics["process_efficiency_score"] = efficiency_score

        # Deviation severity (0-100 scale)
        max_deviation = max(abs(cycle_time_deviation), abs(throughput_deviation))
        metrics["deviation_severity"] = min(100.0, max_deviation)

        return metrics

    async def _compute_efficiency_score(
        self,
        cycle_time_dev: float,
        throughput_dev: float,
        yield_loss: float
    ) -> float:
        """
        Compute overall process efficiency score (0-100).

        Args:
            cycle_time_dev: Cycle time deviation percentage
            throughput_dev: Throughput deviation percentage
            yield_loss: Yield loss percentage

        Returns:
            Efficiency score 0-100
        """
        # Penalize deviations from golden batch
        cycle_penalty = abs(cycle_time_dev) * 0.3  # 30% weight
        throughput_penalty = abs(throughput_dev) * 0.3
        yield_penalty = yield_loss * 0.4  # 40% weight to quality

        total_penalty = cycle_penalty + throughput_penalty + yield_penalty
        efficiency = max(0.0, 100.0 - total_penalty)

        return min(100.0, efficiency)

    async def run_simulation_step(
        self,
        delta_t: float
    ) -> Dict[str, float]:
        """
        Advance process simulation.

        Args:
            delta_t: Time step in seconds

        Returns:
            Updated state metrics
        """
        # Simple process model: gradual return to golden batch parameters
        current_cycle = self._derived_metrics.get("cycle_time_seconds",
                                                   self.golden_batch.cycle_time_seconds)
        current_yield = self._derived_metrics.get("yield_rate",
                                                   self.golden_batch.yield_rate)

        # Exponential convergence to golden batch
        relaxation_tau = 300.0  # 5 minute time constant
        decay = (delta_t / relaxation_tau)

        new_cycle = current_cycle + (self.golden_batch.cycle_time_seconds - current_cycle) * decay
        new_yield = current_yield + (self.golden_batch.yield_rate - current_yield) * decay

        return {
            "cycle_time_seconds": new_cycle,
            "yield_rate": min(1.0, max(0.0, new_yield))
        }

    def update_process_state(self, new_state: ProcessState) -> None:
        """Update internal process state machine."""
        self.process_state = new_state
        self._logger.info(f"Process {self.twin_id} transitioned to {new_state.value}")

    def record_production(self, units: int, scrapped: int) -> None:
        """
        Record production output.

        Args:
            units: Number of units produced
            scrapped: Number of units scrapped
        """
        self.units_produced += units
        self.units_scrapped += scrapped
