"""Fleet management for coordinating multiple digital twins."""

from typing import Dict, List, Optional, Tuple
from datetime import datetime
import asyncio
import logging
from .base_twin import BaseTwin, TwinState, TwinSnapshot


class FleetManager:
    """
    Manages fleet of digital twins with fleet-level analytics.

    Handles:
    - Twin lifecycle management
    - Cross-twin correlation analysis
    - Fleet-level KPI aggregation
    - Maintenance scheduling
    """

    def __init__(self, fleet_id: str, max_concurrent_syncs: int = 10) -> None:
        """
        Initialize fleet manager.

        Args:
            fleet_id: Identifier for this fleet
            max_concurrent_syncs: Max twins to sync simultaneously
        """
        self.fleet_id = fleet_id
        self.max_concurrent_syncs = max_concurrent_syncs
        self._twins: Dict[str, BaseTwin] = {}
        self._twin_groups: Dict[str, List[str]] = {}
        self._logger = logging.getLogger(f"fleet.{fleet_id}")
        self._sync_lock = asyncio.Lock()
        self._last_fleet_sync: Optional[datetime] = None

    def register_twin(
        self,
        twin: BaseTwin,
        group_id: Optional[str] = None
    ) -> None:
        """
        Register a twin with the fleet.

        Args:
            twin: BaseTwin instance to manage
            group_id: Optional group for logical organization
        """
        self._twins[twin.twin_id] = twin

        if group_id:
            if group_id not in self._twin_groups:
                self._twin_groups[group_id] = []
            self._twin_groups[group_id].append(twin.twin_id)

        self._logger.info(f"Registered twin {twin.twin_id} in group {group_id}")

    async def sync_fleet(
        self,
        sensor_data: Dict[str, Dict[str, any]]
    ) -> None:
        """
        Synchronize entire fleet with new sensor data.

        Respects max_concurrent_syncs limit using semaphore.

        Args:
            sensor_data: Dict mapping twin_id to its sensor readings
        """
        async with self._sync_lock:
            semaphore = asyncio.Semaphore(self.max_concurrent_syncs)

            async def sync_with_limit(twin_id: str, readings: Dict) -> None:
                async with semaphore:
                    if twin_id in self._twins:
                        await self._twins[twin_id].sync_from_physical(readings)

            sync_tasks = [
                sync_with_limit(twin_id, readings)
                for twin_id, readings in sensor_data.items()
            ]

            await asyncio.gather(*sync_tasks)
            self._last_fleet_sync = datetime.now()

    def get_fleet_health(self) -> Dict[str, any]:
        """
        Get overall fleet health metrics.

        Returns:
            Dictionary with health statistics
        """
        if not self._twins:
            return {"healthy_twins": 0, "degraded_twins": 0, "offline_twins": 0}

        health_scores = [t.get_health_score() for t in self._twins.values()]
        state_counts = {
            TwinState.SYNCHRONIZED: sum(
                1 for t in self._twins.values() if t.state == TwinState.SYNCHRONIZED
            ),
            TwinState.DEGRADED: sum(
                1 for t in self._twins.values() if t.state == TwinState.DEGRADED
            ),
            TwinState.OFFLINE: sum(
                1 for t in self._twins.values() if t.state == TwinState.OFFLINE
            )
        }

        return {
            "total_twins": len(self._twins),
            "healthy_twins": state_counts[TwinState.SYNCHRONIZED],
            "degraded_twins": state_counts[TwinState.DEGRADED],
            "offline_twins": state_counts[TwinState.OFFLINE],
            "average_health_score": sum(health_scores) / len(health_scores),
            "min_health_score": min(health_scores),
            "fleet_availability_percent": (
                state_counts[TwinState.SYNCHRONIZED] / len(self._twins) * 100
            )
        }

    def get_fleet_kpis(self) -> Dict[str, float]:
        """
        Compute fleet-level aggregated KPIs.

        Returns:
            Dictionary of aggregated metrics
        """
        kpis: Dict[str, float] = {}

        if not self._twins:
            return kpis

        # Aggregate utilization if available
        utilizations = [
            t._derived_metrics.get("utilization_percent", 0.0)
            for t in self._twins.values()
        ]
        if utilizations:
            kpis["fleet_utilization_percent"] = sum(utilizations) / len(utilizations)

        # Aggregate energy consumption
        energy_values = [
            t._derived_metrics.get("power_consumption_kw", 0.0)
            for t in self._twins.values()
        ]
        kpis["fleet_total_power_kw"] = sum(energy_values)
        kpis["fleet_avg_power_kw"] = sum(energy_values) / len(energy_values)

        # Maintenance backlog
        urgent_maintenance = sum(
            1 for t in self._twins.values()
            if t._derived_metrics.get("estimated_rul_hours", float('inf')) < 168  # 1 week
        )
        kpis["maintenance_backlog_urgent"] = float(urgent_maintenance)

        return kpis

    async def analyze_cross_twin_correlations(self) -> Dict[str, List[Tuple[str, float]]]:
        """
        Detect failure cascades across twin correlations.

        Returns:
            Dictionary mapping twin_id to list of (correlated_twin_id, correlation_score)
        """
        correlations: Dict[str, List[Tuple[str, float]]] = {}

        twin_ids = list(self._twins.keys())
        for i, twin_id_1 in enumerate(twin_ids):
            twin_1 = self._twins[twin_id_1]
            correlations[twin_id_1] = []

            for twin_id_2 in twin_ids[i + 1:]:
                if twin_id_1 == twin_id_2:
                    continue

                twin_2 = self._twins[twin_id_2]

                # Simple correlation: how many metrics move together
                metrics_1 = twin_1._derived_metrics
                metrics_2 = twin_2._derived_metrics

                # Count co-occurrences of problems
                common_keys = set(metrics_1.keys()) & set(metrics_2.keys())
                if not common_keys:
                    continue

                # Score based on value similarity
                correlation_score = 0.0
                for key in common_keys:
                    val1 = metrics_1[key]
                    val2 = metrics_2[key]

                    # Treat as problematic if both are degraded
                    if val1 < 50 and val2 < 50:
                        correlation_score += 1.0

                correlation_score /= len(common_keys) if common_keys else 1.0

                if correlation_score > 0.3:  # Threshold for reporting
                    correlations[twin_id_1].append((twin_id_2, correlation_score))

        return correlations

    def get_maintenance_priority_queue(self) -> List[Tuple[str, float, str]]:
        """
        Get prioritized list of twins needing maintenance.

        Priority = criticality × urgency

        Returns:
            List of (twin_id, priority_score, recommendation) tuples
        """
        priorities: List[Tuple[str, float, str]] = []

        for twin_id, twin in self._twins.items():
            rul_hours = twin._derived_metrics.get("estimated_rul_hours", 10000.0)
            health = twin.get_health_score()

            # Urgency increases as RUL decreases
            if rul_hours < 24:  # < 1 day
                urgency = 100.0
                recommendation = "IMMEDIATE - Unplanned maintenance required"
            elif rul_hours < 168:  # < 1 week
                urgency = 75.0
                recommendation = "URGENT - Schedule maintenance this week"
            elif rul_hours < 720:  # < 1 month
                urgency = 50.0
                recommendation = "PLANNED - Schedule preventive maintenance"
            else:
                urgency = 0.0
                recommendation = "NORMAL - Continue monitoring"

            if urgency > 0:
                priority_score = urgency * (1.0 - health / 100.0)
                priorities.append((twin_id, priority_score, recommendation))

        # Sort by priority descending
        priorities.sort(key=lambda x: x[1], reverse=True)
        return priorities

    def get_twin(self, twin_id: str) -> Optional[BaseTwin]:
        """Retrieve a specific twin by ID."""
        return self._twins.get(twin_id)

    def list_twins(self, group_id: Optional[str] = None) -> List[str]:
        """Get list of twin IDs, optionally filtered by group."""
        if group_id:
            return self._twin_groups.get(group_id, [])
        return list(self._twins.keys())
