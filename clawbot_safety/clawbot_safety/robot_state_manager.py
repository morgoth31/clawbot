"""Robot State Manager (lecture seule) et boucle d'autodiagnostic Hermes (CB-034 / CB-035).

Traçabilité : COG-02, DIA-01, INV-06, SPECIFICATION_ROBOT_STATE_MANAGER.md, SPECIFICATION_AUTODIAGNOSTIC.md.
Garanties :
  - N'est ni un arbitre ni une source concurrente de vérité physique.
  - Consolide les états des composants autoritaires avec horodatage et validité.
  - L'autodiagnostic sépare faits observés et hypothèses, et ne déclenche aucun mouvement/reset/modif sûreté.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class RobotStateSnapshot:
    timestamp_mono_s: float
    contract_version: str
    software_versions: Dict[str, str]
    system_health: Dict[str, Any]
    mcu_state: Dict[str, Any]
    sensors_state: Dict[str, Any]
    actuators_measured: Dict[str, Any]
    energy_state: Dict[str, Any]
    localization_state: Dict[str, Any]
    safety_state: Dict[str, Any]
    current_mission: Optional[Dict[str, Any]]
    available_capabilities: List[str]
    unavailable_capabilities: Dict[str, str]
    data_validity: Dict[str, str]

    def to_mcp_snapshot(self) -> Dict[str, Any]:
        """Vue sérialisable lecture seule exposée à Hermes via MCP (`get_robot_state`)."""
        return {
            "contract_version": self.contract_version,
            "timestamp_mono_s": self.timestamp_mono_s,
            "software_versions": dict(self.software_versions),
            "system_health": dict(self.system_health),
            "mcu_state": dict(self.mcu_state),
            "sensors_state": dict(self.sensors_state),
            "actuators_measured": dict(self.actuators_measured),
            "energy_state": dict(self.energy_state),
            "localization_state": dict(self.localization_state),
            "safety_state": dict(self.safety_state),
            "current_mission": dict(self.current_mission) if self.current_mission else None,
            "available_capabilities": list(self.available_capabilities),
            "unavailable_capabilities": dict(self.unavailable_capabilities),
            "data_validity": dict(self.data_validity),
        }


@dataclass(frozen=True)
class DiagnosticReport:
    anomaly_id: str
    severity: str
    observed_facts: List[str]
    evidence: Dict[str, Any]
    hypotheses: List[str]
    affected_capabilities: List[str]
    proposed_actions: List[str]
    ticket_draft: Dict[str, Any]
    side_effects_executed: List[str] = field(default_factory=list)


class AutoDiagnosticEngine:
    """Boucle passive : Observation -> Anomalie -> Preuves -> Hypothèse -> Diagnostic -> Ticket."""

    def analyze(self, snap: RobotStateSnapshot) -> List[DiagnosticReport]:
        reports: List[DiagnosticReport] = []

        # 1. Détection servo invalide/inconnu (E-03 : normalisation str(sid) int/str)
        servos = snap.actuators_measured.get("servos", {})
        bad_servos = sorted(
            (str(sid) for sid, info in servos.items()
             if info.get("status") in ("INVALID", "STALE", "UNKNOWN")),
            key=lambda s: int(s) if s.isdigit() else 999,
        )
        if bad_servos:
            by_str = {str(k): v for k, v in servos.items()}
            facts = [
                f"Servo {sid}: status={by_str[sid].get('status')}, reason={by_str[sid].get('reason')}"
                for sid in bad_servos
            ]
            reports.append(DiagnosticReport(
                anomaly_id=f"DIAG-ARM-{'_'.join(bad_servos)}",
                severity="P0",
                observed_facts=facts,
                evidence={"servos": {s: by_str[s] for s in bad_servos}, "at_mono_s": snap.timestamp_mono_s},
                hypotheses=[
                    "Câble/connecteur UART du servo desserré ou coupé",
                    "Servo hors ligne ou adresse ID UART modifiée",
                    "Défaut de lecture round-robin ou alimentation rail servo",
                ],
                affected_capabilities=["arm", "navigation"],
                proposed_actions=[
                    "Maintenir l'interdiction de manipulation et de déplacement autonome (INV-07)",
                    "Planifier une inspection visuelle/câblage hors tension autorisée par l'opérateur",
                ],
                ticket_draft={
                    "titre": f"Diagnostic défaut retour servo(s) {bad_servos}",
                    "priorite": "P0",
                    "categorie_evolution": "D",
                    "autorisation_physique": "REQUISE_POUR_INSPECTION",
                },
            ))

        # 2. Détection IMU attitude inconnue / covariance -1
        imu = snap.sensors_state.get("imu", {})
        if imu.get("status") in ("UNKNOWN", "INVALID", "STALE"):
            reports.append(DiagnosticReport(
                anomaly_id="DIAG-IMU-ATTITUDE",
                severity="P0",
                observed_facts=[f"IMU attitude status={imu.get('status')}, reason={imu.get('reason')}"],
                evidence={"imu": imu, "at_mono_s": snap.timestamp_mono_s},
                hypotheses=[
                    "MCU ne fournit pas de quaternion (orientation_covariance[0]=-1)",
                    "Accélération dynamique empêchant le repli accéléromètre statique",
                ],
                affected_capabilities=["base_tilt_protection", "arm"],
                proposed_actions=[
                    "Maintenir l'état dégradé explicite sans supposer une inclinaison nulle",
                    "Qualifier l'estimateur d'attitude sur banc/rejeu (CB-031)",
                ],
                ticket_draft={
                    "titre": "Qualification attitude IMU et gestion état UNKNOWN",
                    "priorite": "P0",
                    "categorie_evolution": "D",
                    "autorisation_physique": "NON_DEMANDEE",
                },
            ))

        return reports
