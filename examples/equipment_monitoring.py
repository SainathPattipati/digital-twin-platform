"""Example: Real-time equipment monitoring with digital twins."""

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict

from src.twin.equipment_twin import EquipmentTwin
from src.twin.base_twin import SensorReading
from src.twin.fleet_manager import FleetManager
from src.ai.anomaly_engine import AnomalyEngine


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def simulate_sensor_data(
    equipment_id: str,
    scenario: str = "normal"
) -> Dict[str, SensorReading]:
    """Simulate sensor readings based on equipment state."""
    import random
    now = datetime.now()

    if scenario == "normal":
        current = 45 + random.gauss(0, 2)
        voltage = 480 + random.gauss(0, 5)
        rpm = 1500 + random.gauss(0, 20)
        temp = 55 + random.gauss(0, 3)
        vibration = 3.5 + random.gauss(0, 0.5)

    elif scenario == "degraded":
        # High temperature and vibration
        current = 50 + random.gauss(0, 3)
        voltage = 480 + random.gauss(0, 10)
        rpm = 1480 + random.gauss(0, 30)
        temp = 75 + random.gauss(0, 5)
        vibration = 7.5 + random.gauss(0, 1.0)

    elif scenario == "fault":
        # Anomalous values
        current = 65 + random.gauss(0, 5)
        voltage = 460 + random.gauss(0, 15)
        rpm = 1200 + random.gauss(0, 100)
        temp = 95 + random.gauss(0, 10)
        vibration = 12.0 + random.gauss(0, 2)

    return {
        "current": SensorReading("current", max(0, current), "A", now, 0.95),
        "voltage": SensorReading("voltage", max(0, voltage), "V", now, 0.95),
        "rpm": SensorReading("rpm", max(0, rpm), "RPM", now, 0.95),
        "temperature": SensorReading("temperature", max(0, temp), "C", now, 0.95),
        "vibration": SensorReading("vibration", max(0, vibration), "mm/s", now, 0.95)
    }


async def main():
    """Monitor equipment fleet with digital twins."""
    
    # Create fleet
    fleet = FleetManager(fleet_id="production_line_01", max_concurrent_syncs=5)
    logger.info("Created fleet: production_line_01")

    # Create equipment twins
    pumps = []
    for i in range(3):
        pump = EquipmentTwin(
            twin_id=f"pump_{i:02d}",
            physical_id=f"physical_pump_{i:02d}",
            equipment_type="pump",
            config={
                "initial_hours": 5000 + i * 1000,
                "expected_lifespan": 40000,
                "hours_since_maintenance": 500,
                "nominal_power_kw": 30.0,
                "temp_sensitivity": 0.001,
                "vib_sensitivity": 0.002
            }
        )
        fleet.register_twin(pump, group_id="pumps")
        pumps.append(pump)
        logger.info(f"Registered {pump.twin_id}")

    # Create anomaly detectors
    anomaly_engines = {pump.twin_id: AnomalyEngine() for pump in pumps}

    # Register update callbacks
    def create_callback(pump_id: str):
        def on_update(snapshot):
            health = snapshot.derived_metrics.get("health_score", 0)
            rul = snapshot.derived_metrics.get("estimated_rul_hours", 0)
            logger.info(
                f"{pump_id}: state={snapshot.state.value}, "
                f"health={health:.1f}, rul={rul:.0f}h"
            )
        return on_update

    for pump in pumps:
        pump.on_update(create_callback(pump.twin_id))

    # Simulation loop
    logger.info("Starting monitoring simulation...")
    scenarios = ["normal", "normal", "normal", "degraded", "degraded", "fault"]

    for cycle in range(len(scenarios)):
        logger.info(f"\n=== Cycle {cycle + 1} ===")
        scenario = scenarios[cycle]
        logger.info(f"Scenario: {scenario}")

        # Generate sensor data
        sensor_data_dict = {}
        for pump in pumps:
            readings = await simulate_sensor_data(pump.twin_id, scenario)
            sensor_data_dict[pump.twin_id] = readings

        # Sync fleet
        await fleet.sync_fleet(sensor_data_dict)

        # Run anomaly detection
        for pump in pumps:
            reading_dict = {
                k: v.value for k, v in sensor_data_dict[pump.twin_id].items()
            }
            anomaly_result = anomaly_engines[pump.twin_id].update(reading_dict)

            if anomaly_result.anomaly_detected:
                logger.warning(
                    f"ANOMALY {pump.twin_id}: severity={anomaly_result.severity}, "
                    f"sensors={anomaly_result.contributing_sensors}"
                )

        # Fleet-level analysis
        health = fleet.get_fleet_health()
        kpis = fleet.get_fleet_kpis()
        logger.info(
            f"Fleet: {health['healthy_twins']}/{health['total_twins']} healthy, "
            f"avg_health={health['average_health_score']:.1f}, "
            f"total_power={kpis.get('fleet_total_power_kw', 0):.1f}kW"
        )

        # Check maintenance priority
        priorities = fleet.get_maintenance_priority_queue()
        if priorities:
            logger.warning("Maintenance backlog:")
            for twin_id, priority, recommendation in priorities[:2]:
                logger.warning(f"  {twin_id}: {recommendation}")

        # Cross-twin correlation
        correlations = await fleet.analyze_cross_twin_correlations()
        for twin_id, corr_list in correlations.items():
            if corr_list:
                logger.info(f"{twin_id} correlations: {corr_list[:2]}")

        await asyncio.sleep(1)

    logger.info("\nMonitoring complete!")


if __name__ == "__main__":
    asyncio.run(main())
