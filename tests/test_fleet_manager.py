"""Tests for fleet manager functionality."""

import pytest
import asyncio
from datetime import datetime

from src.twin.equipment_twin import EquipmentTwin
from src.twin.base_twin import SensorReading, TwinState
from src.twin.fleet_manager import FleetManager


@pytest.fixture
def fleet():
    """Create test fleet."""
    return FleetManager(fleet_id="test_fleet")


@pytest.fixture
def equipment_twin():
    """Create test equipment twin."""
    return EquipmentTwin(
        twin_id="pump_test",
        physical_id="pump_phys",
        equipment_type="pump",
        config={"expected_lifespan": 40000}
    )


@pytest.mark.asyncio
async def test_register_twin(fleet, equipment_twin):
    """Test registering a twin with fleet."""
    fleet.register_twin(equipment_twin, group_id="pumps")
    
    assert "pump_test" in fleet._twins
    assert fleet.get_twin("pump_test") == equipment_twin
    assert "pumps" in fleet._twin_groups


@pytest.mark.asyncio
async def test_fleet_health(fleet, equipment_twin):
    """Test fleet health calculation."""
    fleet.register_twin(equipment_twin)
    equipment_twin.state = TwinState.SYNCHRONIZED
    
    health = fleet.get_fleet_health()
    
    assert health["total_twins"] == 1
    assert health["healthy_twins"] == 1
    assert health["fleet_availability_percent"] == 100.0


@pytest.mark.asyncio
async def test_sync_fleet(fleet, equipment_twin):
    """Test fleet-wide synchronization."""
    fleet.register_twin(equipment_twin)
    
    now = datetime.now()
    sensor_data = {
        "pump_test": {
            "current": SensorReading("current", 45.0, "A", now, 0.9),
            "voltage": SensorReading("voltage", 480.0, "V", now, 0.9),
            "temperature": SensorReading("temperature", 55.0, "C", now, 0.9),
            "vibration": SensorReading("vibration", 3.5, "mm/s", now, 0.9),
            "rpm": SensorReading("rpm", 1500.0, "RPM", now, 0.9)
        }
    }
    
    await fleet.sync_fleet(sensor_data)
    
    assert equipment_twin.state == TwinState.SYNCHRONIZED
    assert "health_score" in equipment_twin._derived_metrics


def test_maintenance_queue(fleet, equipment_twin):
    """Test maintenance priority queue."""
    fleet.register_twin(equipment_twin)
    equipment_twin._derived_metrics["estimated_rul_hours"] = 10.0
    
    queue = fleet.get_maintenance_priority_queue()
    
    assert len(queue) > 0
    assert queue[0][0] == "pump_test"
    assert "IMMEDIATE" in queue[0][2]


def test_list_twins(fleet, equipment_twin):
    """Test listing twins."""
    fleet.register_twin(equipment_twin, group_id="pumps")
    
    all_twins = fleet.list_twins()
    pump_twins = fleet.list_twins(group_id="pumps")
    
    assert "pump_test" in all_twins
    assert "pump_test" in pump_twins
