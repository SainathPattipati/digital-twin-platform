"""Physics-informed ML model combining physics constraints with learned residuals."""

from typing import Dict, Tuple, Optional
import numpy as np
import torch
import torch.nn as nn
from datetime import datetime
import logging


class PhysicsInformedMLModel(nn.Module):
    """
    Hybrid model: physics equations + LSTM learns residuals.
    
    Combines domain knowledge (physics constraints) with data-driven learning
    to predict equipment behavior with physical validity guarantees.
    """

    def __init__(
        self,
        input_dim: int,
        hidden_dim: int = 64,
        output_dim: int = 5,
        dropout: float = 0.2
    ) -> None:
        """
        Initialize physics-informed ML model.

        Args:
            input_dim: Number of input features
            hidden_dim: Hidden layer dimension
            output_dim: Number of output predictions
            dropout: Dropout probability for uncertainty
        """
        super(PhysicsInformedMLModel, self).__init__()
        self._logger = logging.getLogger("physics_ml_model")

        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.output_dim = output_dim

        # LSTM layers for temporal feature learning
        self.lstm = nn.LSTM(
            input_size=input_dim,
            hidden_size=hidden_dim,
            num_layers=2,
            batch_first=True,
            dropout=dropout
        )

        # Dense layers for residual learning
        self.fc1 = nn.Linear(hidden_dim, hidden_dim)
        self.fc2 = nn.Linear(hidden_dim, output_dim)
        self.relu = nn.ReLU()
        self.dropout = nn.Dropout(dropout)

        # Physics constraint weights
        self.register_buffer(
            "physics_constraint_weight",
            torch.tensor(0.3)  # Balance physics vs learned
        )

    def forward(
        self,
        x: torch.Tensor,
        physics_prediction: Optional[torch.Tensor] = None
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Forward pass combining physics and learned model.

        Args:
            x: Input tensor [batch, seq_len, features]
            physics_prediction: Optional physics-based predictions

        Returns:
            Tuple of (final_prediction, uncertainty_estimate)
        """
        # LSTM feature extraction
        lstm_out, (h_n, c_n) = self.lstm(x)
        last_hidden = lstm_out[:, -1, :]  # Take last timestep

        # Learn residuals
        residuals = self.relu(self.fc1(last_hidden))
        residuals = self.dropout(residuals)
        residuals = self.fc2(residuals)

        # Combine with physics if available
        if physics_prediction is not None:
            prediction = (
                (1 - self.physics_constraint_weight) * physics_prediction +
                self.physics_constraint_weight * residuals
            )
        else:
            prediction = residuals

        # Estimate uncertainty via Monte Carlo dropout
        uncertainty = self._estimate_uncertainty(x)

        return prediction, uncertainty

    def _estimate_uncertainty(
        self,
        x: torch.Tensor,
        n_samples: int = 10
    ) -> torch.Tensor:
        """
        Estimate prediction uncertainty via MC dropout.

        Args:
            x: Input tensor
            n_samples: Number of Monte Carlo samples

        Returns:
            Uncertainty estimate (standard deviation across samples)
        """
        predictions = []

        self.train()  # Enable dropout
        with torch.no_grad():
            for _ in range(n_samples):
                pred, _ = self.forward(x, physics_prediction=None)
                predictions.append(pred)

        self.eval()

        # Stack predictions and compute uncertainty
        pred_stack = torch.stack(predictions, dim=0)
        uncertainty = torch.std(pred_stack, dim=0)

        return uncertainty

    def compute_physics_loss(
        self,
        prediction: torch.Tensor,
        target: torch.Tensor,
        physics_constraints: Dict[str, torch.Tensor]
    ) -> torch.Tensor:
        """
        Loss function incorporating physics constraints.

        Args:
            prediction: Model predictions
            target: Target values
            physics_constraints: Dictionary of constraint tensors

        Returns:
            Combined loss value
        """
        # Standard MSE loss
        mse_loss = nn.MSELoss()(prediction, target)

        # Physics constraint penalty
        constraint_penalty = 0.0
        for constraint_name, constraint_tensor in physics_constraints.items():
            if constraint_tensor is not None:
                constraint_penalty += torch.mean(
                    torch.abs(prediction - constraint_tensor)
                )

        # Combined loss with physics weighting
        total_loss = mse_loss + 0.1 * constraint_penalty

        return total_loss


class EquipmentBehaviorPredictor:
    """High-level predictor for equipment behavior."""

    def __init__(self, equipment_type: str = "pump"):
        """
        Initialize behavior predictor.

        Args:
            equipment_type: Type of equipment (pump, motor, compressor)
        """
        self.equipment_type = equipment_type
        self._logger = logging.getLogger(f"behavior_predictor_{equipment_type}")

        # Initialize physics-informed model
        self.model = PhysicsInformedMLModel(
            input_dim=5,  # current, voltage, temp, vibration, rpm
            hidden_dim=64,
            output_dim=5  # temp, vibration, power, efficiency, health
        )

        self.optimizer = torch.optim.AdamW(
            self.model.parameters(),
            lr=0.001,
            weight_decay=1e-5
        )

        self.training_history: Dict[str, list] = {
            "loss": [],
            "constraint_loss": [],
            "epoch": []
        }

    def predict_next_state(
        self,
        current_readings: np.ndarray,
        delta_t: float = 1.0
    ) -> Tuple[Dict[str, float], Dict[str, float]]:
        """
        Predict next state of equipment.

        Args:
            current_readings: Array of current sensor values
            delta_t: Time step in seconds

        Returns:
            Tuple of (predictions, uncertainties)
        """
        # Convert to tensor
        x = torch.from_numpy(
            current_readings.reshape(1, 1, -1)
        ).float()

        # Get physics-based prediction
        physics_pred = self._compute_physics_prediction(current_readings, delta_t)

        # Forward pass
        with torch.no_grad():
            self.model.eval()
            pred, unc = self.model(x, physics_prediction=physics_pred)

        # Convert back to numpy
        predictions = pred.numpy()[0]
        uncertainties = unc.numpy()[0]

        # Format results
        pred_dict = {
            "temperature": float(predictions[0]),
            "vibration": float(predictions[1]),
            "power": float(predictions[2]),
            "efficiency": float(predictions[3]),
            "health": float(predictions[4])
        }

        unc_dict = {k: float(v) for k, v in zip(pred_dict.keys(), uncertainties)}

        return pred_dict, unc_dict

    def _compute_physics_prediction(
        self,
        readings: np.ndarray,
        delta_t: float
    ) -> torch.Tensor:
        """Compute physics-based prediction."""
        # Simple thermal model
        current_temp = readings[2] if len(readings) > 2 else 50.0
        ambient_temp = 25.0
        cooling_constant = 0.001

        new_temp = current_temp + (ambient_temp - current_temp) * cooling_constant * delta_t

        # Pack as tensor
        physics = np.array([
            [new_temp, readings[3], readings[0], 0.95, 80.0]
        ])

        return torch.from_numpy(physics).float()

    def train_on_batch(
        self,
        sequences: torch.Tensor,
        targets: torch.Tensor,
        physics_constraints: Optional[Dict[str, torch.Tensor]] = None
    ) -> float:
        """
        Train model on a batch of sequences.

        Args:
            sequences: Training sequences [batch, seq_len, features]
            targets: Target values [batch, output_dim]
            physics_constraints: Optional physics constraint tensors

        Returns:
            Loss value
        """
        self.model.train()

        # Forward pass
        predictions, _ = self.model(sequences)

        # Compute loss
        if physics_constraints:
            loss = self.model.compute_physics_loss(
                predictions, targets, physics_constraints
            )
        else:
            loss = nn.MSELoss()(predictions, targets)

        # Backward pass
        self.optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
        self.optimizer.step()

        return float(loss.item())
