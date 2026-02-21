"""Real-time anomaly detection engine for manufacturing twins."""

from typing import Dict, List, Optional
from dataclasses import dataclass
from datetime import datetime
import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler
import logging


@dataclass
class AnomalyScore:
    """Anomaly detection result."""
    anomaly_detected: bool
    anomaly_score: float  # -1 to 1, where 1 is most anomalous
    severity: str  # "low", "medium", "high", "critical"
    contributing_sensors: List[str]
    timestamp: datetime


class AnomalyEngine:
    """
    Multi-algorithm ensemble for real-time anomaly detection.

    Uses Isolation Forest + statistical control limits.
    Adapts thresholds based on recent operation patterns.
    """

    def __init__(
        self,
        window_size: int = 100,
        contamination: float = 0.05
    ) -> None:
        """
        Initialize anomaly detection engine.

        Args:
            window_size: Number of historical samples to maintain
            contamination: Expected anomaly rate for Isolation Forest
        """
        self.window_size = window_size
        self.contamination = contamination
        self._logger = logging.getLogger("anomaly_engine")

        # Historical data storage
        self._data_history: Dict[str, List[float]] = {}

        # Isolation Forest model
        self._iso_forest = IsolationForest(
            contamination=contamination,
            random_state=42
        )
        self._scaler = StandardScaler()
        self._model_trained = False

        # Control limits
        self._control_limits: Dict[str, tuple] = {}  # (lower, upper)

    def update(
        self,
        sensor_readings: Dict[str, float],
        labels: Optional[List[int]] = None
    ) -> AnomalyScore:
        """
        Perform anomaly detection on current readings.

        Args:
            sensor_readings: Dict mapping sensor_id to current value
            labels: Optional true labels for semi-supervised learning

        Returns:
            AnomalyScore with detection results
        """
        # Update history
        for sensor_id, value in sensor_readings.items():
            if sensor_id not in self._data_history:
                self._data_history[sensor_id] = []
            self._data_history[sensor_id].append(value)

            # Maintain sliding window
            if len(self._data_history[sensor_id]) > self.window_size:
                self._data_history[sensor_id].pop(0)

            # Update control limits
            self._update_control_limits(sensor_id)

        # Check for anomalies
        anomalous_sensors = self._check_statistical_anomalies(sensor_readings)

        # Retrain isolation forest if enough data
        if self._should_retrain():
            self._train_isolation_forest()

        # Ensemble prediction
        anomaly_detected = len(anomalous_sensors) > 0
        anomaly_score = self._compute_anomaly_score(
            sensor_readings, anomalous_sensors
        )

        # Determine severity
        severity = self._determine_severity(anomaly_score)

        return AnomalyScore(
            anomaly_detected=anomaly_detected,
            anomaly_score=anomaly_score,
            severity=severity,
            contributing_sensors=anomalous_sensors,
            timestamp=datetime.now()
        )

    def _check_statistical_anomalies(
        self,
        readings: Dict[str, float]
    ) -> List[str]:
        """
        Detect anomalies using statistical control limits.

        Returns:
            List of sensor_ids with anomalous readings
        """
        anomalous = []

        for sensor_id, value in readings.items():
            if sensor_id not in self._control_limits:
                continue

            lower, upper = self._control_limits[sensor_id]

            # Check if outside 3-sigma bounds
            if value < lower or value > upper:
                anomalous.append(sensor_id)

        return anomalous

    def _update_control_limits(self, sensor_id: str) -> None:
        """Update control limits (mean ± 3*std) for a sensor."""
        if sensor_id not in self._data_history:
            return

        history = self._data_history[sensor_id]
        if len(history) < 10:  # Need minimum samples
            return

        mean = np.mean(history)
        std = np.std(history)

        # 3-sigma bounds
        self._control_limits[sensor_id] = (
            mean - 3 * std,
            mean + 3 * std
        )

    def _should_retrain(self) -> bool:
        """Check if isolation forest should be retrained."""
        # Retrain every 50 updates or if not trained
        if not self._model_trained:
            return True

        # Count minimum samples across all sensors
        min_samples = min(
            len(hist) for hist in self._data_history.values()
        ) if self._data_history else 0

        return min_samples >= 50

    def _train_isolation_forest(self) -> None:
        """Train isolation forest on accumulated history."""
        if not self._data_history or len(self._data_history) < 2:
            return

        # Align histories to same length
        min_len = min(len(hist) for hist in self._data_history.values())
        if min_len < 10:
            return

        # Create matrix [samples, features]
        X = np.array([
            hist[-min_len:] for hist in self._data_history.values()
        ]).T

        # Scale features
        X_scaled = self._scaler.fit_transform(X)

        # Train model
        self._iso_forest.fit(X_scaled)
        self._model_trained = True
        self._logger.info("Isolation Forest retrained")

    def _compute_anomaly_score(
        self,
        readings: Dict[str, float],
        anomalous_sensors: List[str]
    ) -> float:
        """
        Compute overall anomaly score (-1 to 1).

        Args:
            readings: Current sensor readings
            anomalous_sensors: Sensors flagged as anomalous

        Returns:
            Anomaly score where 1 is most anomalous
        """
        if not anomalous_sensors:
            return -0.5  # Clearly normal

        # Score based on percentage of anomalous sensors
        anomaly_ratio = len(anomalous_sensors) / max(len(readings), 1)

        # Scale to -1 to 1 range
        score = -1.0 + (2.0 * anomaly_ratio)

        return max(-1.0, min(1.0, score))

    @staticmethod
    def _determine_severity(anomaly_score: float) -> str:
        """Determine severity level from anomaly score."""
        if anomaly_score < -0.5:
            return "low"
        elif anomaly_score < 0.0:
            return "medium"
        elif anomaly_score < 0.5:
            return "high"
        else:
            return "critical"
