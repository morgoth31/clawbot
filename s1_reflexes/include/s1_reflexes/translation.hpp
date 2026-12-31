#pragma once

#include <cmath>
#include <optional>

namespace s1_reflexes {

// First V3 translation reflex: a pure geometry decision for the SIM test bench.
// Distances MUST be measured from the robot's actual envelope, along the
// complete swept corridor of the requested translation (not a single ray).
// Unknown, obstructed or unobserved corridors are represented by nullopt.
// This helper does not arbitrate, time-stamp commands, handle rotation or
// replace other protective stops. It is not a ROS node or a motor driver.
struct Clearances {
  bool scan_fresh{false};
  std::optional<double> front_m{};
  std::optional<double> rear_m{};
  std::optional<double> left_m{};
  std::optional<double> right_m{};
  // Dégagement mesuré dans la direction réellement demandée, quand elle est combinée.
  // Laissé vide, une translation combinée reste refusée : on n'extrapole pas un couloir
  // diagonal à partir de deux couloirs d'axe.
  std::optional<double> corridor_m{};
};

struct StopModel {
  double margin_m;       // V3 starting value in SIM: 0.05 m
  double reaction_s;     // V3 starting value in SIM: 0.35 s; measure on hardware
};

enum class TranslationStatus {
  allowed, stationary, invalid_input, stale_scan, unknown_corridor,
  obstacle, needs_combined_sweep,
  // Arrêt d'urgence verrouillé : rien ne sort, quelle que soit la demande.
  estop
};

struct TranslationDecision {
  double vx;
  double vy;
  TranslationStatus status;
};

inline TranslationDecision evaluate_translation(
    double vx, double vy, const Clearances& clear, const StopModel& model) {
  using Status = TranslationStatus;
  const auto stop = [](Status reason) {
    return TranslationDecision{0.0, 0.0, reason};
  };
  if (!std::isfinite(vx) || !std::isfinite(vy) ||
      !std::isfinite(model.margin_m) || model.margin_m <= 0.0 ||
      !std::isfinite(model.reaction_s) || model.reaction_s <= 0.0) {
    return stop(Status::invalid_input);
  }
  if (vx == 0.0 && vy == 0.0) {
    return stop(Status::stationary);
  }
  if (!clear.scan_fresh) {
    return stop(Status::stale_scan);
  }
  // Le couloir mesuré dans la direction demandée prime sur les quatre secteurs : c'est la
  // seule mesure qui décrit la carrosserie. Les secteurs restent acceptés pour les appels
  // qui n'ont que cela, mais un couloir diagonal non mesuré reste refusé — jamais extrapolé.
  const bool combine = vx != 0.0 && vy != 0.0;
  if (combine && !clear.corridor_m) {
    return stop(Status::needs_combined_sweep);
  }
  if (!clear.corridor_m && vx == 0.0 && vy == 0.0) {
    return stop(Status::stationary);
  }
  const auto& distance = clear.corridor_m ? clear.corridor_m :
                         vx > 0.0 ? clear.front_m :
                         vx < 0.0 ? clear.rear_m :
                         vy > 0.0 ? clear.left_m : clear.right_m;
  if (!distance || !std::isfinite(*distance) || *distance < 0.0) {
    return stop(Status::unknown_corridor);
  }
  // Distance d'arrêt : la norme de la vitesse demandée. Avec vx seul, une diagonale à
  // 0,2 + 0,2 m/s était jugée comme un déplacement à 0,2 m/s, soit 40 % de marge en moins.
  const double speed = std::hypot(vx, vy);
  const double required = model.margin_m + model.reaction_s * speed;
  if (!std::isfinite(required)) {
    return stop(Status::invalid_input);
  }
  if (*distance <= required) {
    return stop(Status::obstacle);
  }
  return {vx, vy, Status::allowed};
}

// ── Rotation ────────────────────────────────────────────────────────────────────
// La décision de rotation est séparée de celle de translation parce qu'elle porte sur un
// autre volume : tout le tour, pas un couloir. `rotation_libre` vient de
// `rotation_possible` (distance.hpp) — la géométrie reste là-bas, l'arbitrage est ici.
struct RotationDecision {
  double wz;
  TranslationStatus status;
};

inline RotationDecision evaluate_rotation(double wz, bool rotation_libre, const Clearances& clear) {
  if (!std::isfinite(wz)) {
    return {0.0, TranslationStatus::invalid_input};
  }
  if (wz == 0.0) {
    return {0.0, TranslationStatus::stationary};
  }
  if (!clear.scan_fresh) {
    return {0.0, TranslationStatus::stale_scan};
  }
  if (!rotation_libre) {
    return {0.0, TranslationStatus::obstacle};
  }
  return {wz, TranslationStatus::allowed};
}

}  // namespace s1_reflexes
