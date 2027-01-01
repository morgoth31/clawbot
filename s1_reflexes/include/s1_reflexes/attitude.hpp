#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <vector>

namespace s1_reflexes {
// Estimation statique de l'inclinaison totale, sans quaternion inventé.
// Rotation IMU -> base issue du modèle SIM. L'accélération dynamique est
// rejetée; ce n'est pas un filtre de fusion qualifié sur le MCU réel.
inline std::optional<double> inclinaison_gravite(double ax, double ay, double az,
    const std::array<double, 9>& r) {
  if (!std::isfinite(ax) || !std::isfinite(ay) || !std::isfinite(az)) return {};
  const double mag = std::hypot(ax, ay, az);
  if (!std::isfinite(mag) || std::abs(mag - 9.80665) > 2.0) return {};
  const double z = r[6]*ax + r[7]*ay + r[8]*az;
  if (!std::isfinite(z)) return {};
  return std::acos(std::clamp(z/mag, -1.0, 1.0));
}
inline bool servos_complets(const std::vector<int32_t>& angles) {
  return angles.size() == 6 && std::all_of(angles.begin(), angles.end(),
      [](int32_t a) { return a >= 0 && a <= 270; });
}
}  // namespace s1_reflexes
