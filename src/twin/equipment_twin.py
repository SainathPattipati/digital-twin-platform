"""Equipment-specific digital twin implementation."""

from typing import Dict, Any
from datetime import datetime, timedelta
import math
import numpy as np
from .base_twin import BaseTwin, SensorReading, TwinState


class EquipmentTwin(BaseTwin):
    """
    Digital twin for manufacturing equipment (motors, pumps, compressors).

    Implements physics-informed degradation modeling and health scoring
    using sensor fusion across multiple measured parameters.
    """

    def __init__(
        self,
        twin_id: str,
        physical_id: str,
        equipment_type: str,
        config: Dict[str, Any]
    ) -> None:
        """
        Initialize equipment twin.

        Args:
            twin_id: Unique twin identifier
            physical_id: Reference to physical equipment
            equipment_type: Type of equipment (motor, pump, compressor)
            config: Equipment-specific configuration
        """
        super().__init__(twin_id, physical_id, config)
        self.equipment_type = equipment_type
        self.operating_hours: float = config.get("initial_hours", 0.0)
        self.temperature_cycles: int = config.get("initial_temp_cycles", 0)
        self.maintenance_age_hours: float = config.get("hours_since_maintenance", 0.0)

        # Degradation model parameters
        self.expected_lifespan_hours: float = config.get("expected_lifespan", 40000.0)
        self.temperature_sensitivity: float = config.get("temp_sensitivity", 0.001)
        self.vibration_sensitivity: float = config.get("vib_sensitivity", 0.002)

    async def compute_derived_metrics(self) -> Dict[str, float]:
        """
        Compute derived metrics from sensor data.

        Calculates: power consumption, efficiency ratio, health_score, RUL

        Returns:
            Dictionary of derived metrics
        """
        metrics: Dict[str, float] = {}

        # Extract sensor values with safe defaults
        current_A = self._sensor_readings.get("current", SensorReading(
            "current", 0.0, "A", datetime.now(), 0.0
        )).value
        voltage_V = self._sensor_readings.get("voltage", SensorReading(
            "voltage", 0.0, "V", datetime.now(), 0.0
        )).value
        rpm = self._sensor_readings.get("rpm", SensorReading(
            "rpm", 0.0, "RPM", datetime.now(), 0.0
        )).value
        temp_C = self._sensor_readings.get("temperature", SensorReading(
            "temperature", 25.0, "C", datetime.now(), 1.0
        )).value
        vibration_mm_s = self._sensor_readings.get("vibration", SensorReading(
            "vibration", 0.0, "mm/s", datetime.now(), 0.0
        )).value

        # Power consumption (assuming 3-phase for industrial equipment)
        power_kw = (voltage_V * current_A * math.sqrt(3) * 0.95) / 1000
        metrics["power_consumption_kw"] = max(0.0, power_kw)

        # Efficiency ratio relative to nominal
        nominal_power = self.config.get("nominal_power_kw", 30.0)
        if nominal_power > 0:
            metrics["efficiency_ratio"] = power_kw / nominal_power
        else:
            metrics["efficiency_ratio"] = 0.0

        # Health score incorporating multiple degradation factors
        health = await self._compute_health_score(
            temp_C, vibration_mm_s, rpm
        )
        metrics["health_score"] = health

        # Remaining Useful Life estimation
        rul_hours = await self._estimate_rul(
            temp_C, vibration_mm_s
        )
        metrics["estimated_rul_hours"] = max(0.0, rul_hours)

        # Temperature trend
        metrics["temperature_C"] = temp_C
        metrics["vibration_mm_s"] = vibration_mm_s
        metrics["motor_rpm"] = rpm

        return metrics

    async def _compute_health_score(
        self,
        temp_C: float,
        vibration_mm_s: float,
        rpm: float
    ) -> float:
        """
        Compute overall equipment health score (0-100).

        Uses weighted combination of temperature, vibration, and usage factors.

        Args:
            temp_C: Equipment temperature in Celsius
            vibration_mm_s: Vibration level in mm/s
            rpm: Motor rotation speed

        Returns:
            Health score 0-100, where 100 is fully healthy
        """
        # Temperature degradation (optimal 40-60C for most equipment)
        optimal_temp = 50.0
        temp_deviation = abs(temp_C - optimal_temp)
        temp_health = 100.0 - (temp_deviation ** 1.5) * 0.5
        temp_health = max(0.0, min(100.0, temp_health))

        # Vibration degradation (ISO 20816 severity classes)
        if vibration_mm_s < 4.5:
            vib_health = 100.0
        elif vibration_mm_s < 7.1:
            vib_health = 80.0
        elif vibration_mm_s < 11.2:
            vib_health = 50.0
        else:
            vib_health = 20.0

        # Usage degradation based on operating hours
        max_hours = self.expected_lifespan_hours
        usage_factor = self.operating_hours / max_hours
        usage_health = 100.0 * (1.0 - usage_factor ** 1.2)

        # Weighted combination
        weights = {
            "temperature": 0.35,
            "vibration": 0.45,
            "usage": 0.20
        }

        health = (
            weights["temperature"] * temp_health +
            weights["vibration"] * vib_health +
            weights["usage"] * usage_health
        )

        return max(0.0, min(100.0, health))

    async def _estimate_rul(
        self,
        temp_C: float,
        vibration_mm_s: float
    ) -> float:
        """
        Estimate Remaining Useful Life in hours.

        Uses accelerated degradation model based on Arrhenius equation
        for temperature effects and empirical vibration degradation.

        Args:
            temp_C: Current operating temperature
            vibration_mm_s: Current vibration level

        Returns:
            Estimated remaining useful life in hours
        """
        # Base RUL from nominal operation
        base_rul = self.expected_lifespan_hours - self.operating_hours

        # Temperature acceleration factor (Arrhenius-like)
        # Roughly doubles degradation rate every 10C above 50C
        ref_temp = 50.0
        temp_diff = max(0.0, temp_C - ref_temp)
        temp_acceleration = 2.0 ** (temp_diff / 10.0)

        # Vibration acceleration factor
        # Damage roughly proportional to velocity^3 (bearing wear)
        if vibration_mm_s > 7.0:
            vib_acceleration = (vibration_mm_s / 7.0) ** 3
        else:
            vib_acceleration = 1.0

        # Combined acceleration factor
        acceleration = max(1.0, temp_acceleration * vib_acceleration)

        # Adjusted RUL
        rul = base_rul / acceleration

        return max(0.0, rul)

    async def run_simulation_step(
        self,
        delta_t: float
    ) -> Dict[str, float]:
        """
        Advance equipment simulation by delta_t seconds.

        Models simple thermal transient and degradation accumulation.

        Args:
            delta_t: Time step in seconds

        Returns:
            Dictionary of predicted state variables
        """
        current_temp = self._derived_metrics.get("temperature_C", 50.0)
        rpm = self._derived_metrics.get("motor_rpm", 1500.0)

        # Simple thermal model with ambient ~25C
        ambient_temp = 25.0
        cooling_constant = 0.001  # Time constant ~16 minutes
        temp_change = (ambient_temp - current_temp) * cooling_constant * delta_t

        new_temp = current_temp + temp_change
        new_operating_hours = self.operating_hours + (delta_t / 3600.0)

        return {
            "temperature_C": new_temp,
            "motor_rpm": rpm,
            "operating_hours": new_operating_hours
        }
