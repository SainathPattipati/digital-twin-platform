# Digital Twin Platform - Architecture Documentation

## System Overview

The Digital Twin Platform provides real-time synchronization between physical manufacturing assets and software-based digital models. This enables predictive analytics, what-if simulation, and autonomous optimization.

## Core Components

### 1. Physical Layer Integration

**OPC-UA Connector** (`src/sync/opc_ua_connector.py`)
- Implements IEC 62541 OPC Unified Architecture protocol
- Subscription-based event model for <100ms data delivery
- Automatic server-side filtering and data quality assessment
- Robust reconnection logic with exponential backoff

### 2. Digital Twin Models

#### EquipmentTwin
Models individual equipment with physics-informed degradation:

**Health Score Calculation:**
```
Health = w_temp × T_health + w_vib × V_health + w_usage × U_health
  w_temp = 0.35
  w_vib = 0.45
  w_usage = 0.20

T_health = 100 - 0.5 × |T_current - T_optimal|^1.5
V_health = piecewise (ISO 20816 severity classes)
U_health = 100 × (1 - (hours/max_hours)^1.2)
```

**RUL Estimation:**
Uses Arrhenius-type acceleration factor for temperature:
```
acceleration = 2^((T - 50°C) / 10°C) × (V_rms / 7.0)^3

RUL = base_rul / acceleration
```

#### ProcessTwin
Monitors manufacturing process KPIs:
- Cycle time deviation from golden batch
- Throughput rate tracking
- Yield rate and scrap analysis
- Energy consumption per unit

### 3. Fleet Coordination

**FleetManager** (`src/twin/fleet_manager.py`)
- Asynchronous synchronization pool with configurable concurrency
- Semaphore-based rate limiting to prevent resource exhaustion
- Cross-twin correlation analysis for failure cascade detection
- Maintenance prioritization using criticality × urgency scoring

## Data Flow

```
Physical Sensors → OPC-UA Server → OPC-UA Connector
                                    ↓
                            Data Quality Filter
                            (quality score ≥ 0.7)
                                    ↓
                         Twin Synchronizer
                         (rate limiting, buffering)
                                    ↓
                         FleetManager.sync_fleet()
                                    ↓
                        ┌─────────────────────┐
                        │  EquipmentTwin      │
                        │  ProcessTwin        │
                        │  ProductionTwin     │
                        └─────────────────────┘
                                    ↓
                      Compute Derived Metrics
                      (run simulation steps)
                                    ↓
                        ┌─────────────────────┐
                        │ AnomalyEngine       │
                        │ RUL Predictor       │
                        │ Parameter Optimizer │
                        └─────────────────────┘
                                    ↓
                      Alert Generation &
                      Optimization Recommendations
```

## Physics Models

### Equipment Degradation Model

**Temperature Acceleration:**
```
Activation energy approximation:
Degradation_rate(T) = Degradation_rate(T_ref) × exp(Q/R × (1/T_ref - 1/T))

Simplified: 2x degradation every 10°C above 50°C
```

**Vibration-Based Wear:**
```
Bearing wear ∝ velocity^3 (from Hertzian contact stress)
Minor damage ∝ acceleration^2

For v > 7.0 mm/s: acceleration_factor = (v/7.0)^3
```

### Process Control Model

**Golden Batch Comparison:**
```
Efficiency = 100 - (0.3×|Δt_cycle| + 0.3×|Δt_throughput| + 0.4×Δyield)

Where Δ is percentage deviation from golden batch
```

## AI/ML Integration

### Anomaly Detection

**Isolation Forest:**
- Path length-based anomaly scoring
- Contamination parameter tuned to historical anomaly rate
- Retrained every 50 updates or with 10% new data

**Statistical Control Limits:**
- 3-sigma bounds computed from sliding window
- Automatic update as new data arrives
- Handles gradual shift (drift) in mean

**Ensemble Decision:**
```
anomaly_score = -1 + 2 × (anomalous_sensors / total_sensors)
```

Severity levels:
- Low: score < -0.5 (1 sensor slightly out)
- Medium: -0.5 ≤ score < 0 (few sensors involved)
- High: 0 ≤ score < 0.5 (multiple sensors)
- Critical: score ≥ 0.5 (widespread anomaly)

### Remaining Useful Life Prediction

**Time-to-Failure Estimation:**
```
RUL = (Max_Hours - Operating_Hours) / Acceleration_Factor

Acceleration factors compound:
  Temperature: exponential
  Vibration: cubic
  Usage: linear
```

**Confidence Intervals:**
Uses Monte Carlo simulation for uncertainty bounds

## Scalability Considerations

### Memory Management

Per equipment twin (typical):
- Sensor reading history: ~100 samples × 5 sensors × 8 bytes = 4 KB
- Derived metrics cache: ~50 values × 8 bytes = 400 B
- Control limits: ~5 sensors × 2 values × 8 bytes = 80 B
- **Total: ~5 KB per twin baseline**

For 1000 twins: ~5 MB baseline + configurable history

### Computational Complexity

Operations per synchronization cycle (assuming N twins, M sensors per twin):

1. **Sync operation**: O(N × M) for data ingestion
2. **Derived metrics**: O(N × M) for physics calculations
3. **Anomaly detection**: O(N × M × D) where D = window size
4. **Correlation analysis**: O(N²) for full correlation, O(N) for local
5. **Maintenance queue**: O(N log N) for sorting

### Concurrency Strategy

```python
# Semaphore-based rate limiting
semaphore = asyncio.Semaphore(max_concurrent_syncs)

async def sync_with_limit(twin_id, readings):
    async with semaphore:
        await self._twins[twin_id].sync_from_physical(readings)

# Default: 10 concurrent syncs
# For 1000 twins: ~100ms per full fleet sync
```

## Integration Patterns

### With MES (Manufacturing Execution System)

```
Twin → Anomaly Detection → Work Order Creation → MES
Twin → RUL Prediction → Maintenance Scheduling → MES  
Twin → Parameter Optimization → Recipe Update → MES
```

### With SCADA/PLC

```
PLC/SCADA → OPC-UA Server
Digital Twin ← (reads via OPC-UA)
Parameter Optimizer → (writes via OPC-UA)
```

### With Data Lake

```
Twin State Snapshots → Event Stream → Data Lake (Delta Lake / Parquet)
Historical Analysis ← (for model retraining)
```

## Configuration Best Practices

### OPC-UA Node Mappings

```python
# Organize by equipment type
node_mappings = {
    # Electrical
    "motor_current": "ns=2;s=Equipment.Motor.Current",
    "motor_voltage": "ns=2;s=Equipment.Motor.Voltage",
    
    # Mechanical
    "motor_rpm": "ns=2;s=Equipment.Motor.Speed",
    "motor_vibration": "ns=2;s=Equipment.Motor.Vibration",
    
    # Thermal
    "motor_temp": "ns=2;s=Equipment.Motor.Temperature",
}
```

### Twin Configuration

```python
# Use manufacturer specs when available
config = {
    "expected_lifespan": 40000,  # From equipment datasheet
    "nominal_power_kw": 30.0,    # From nameplate
    "optimal_temp": 50,          # Operating manual
    "max_vibration": 7.1,        # ISO 20816 guidelines
}
```

## Monitoring & Observability

### Key Metrics

- **Sync latency**: Time from physical reading to twin update
- **Data quality**: Percentage of readings above quality threshold
- **Model accuracy**: RUL prediction error (MAPE)
- **Anomaly detection**: True positive rate, false alarm rate

### Logging

```python
logger.info(f"Fleet sync: {n_twins} twins in {elapsed_ms}ms")
logger.warning(f"Low data quality for {sensor_id}: {quality}")
logger.error(f"Twin sync failed: {error_message}")
```

## Future Enhancements

1. **Physics-Informed Neural Networks (PINNs)** for better RUL models
2. **Transfer Learning** across similar equipment types
3. **Digital twin versioning** for A/B testing parameter changes
4. **Federated Learning** for multi-site optimization
5. **Edge deployment** support for local inference

---

For implementation details, see source code comments and docstrings.
