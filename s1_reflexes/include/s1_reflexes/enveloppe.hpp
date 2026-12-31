#pragma once

#include <algorithm>
#include <cmath>
#include <limits>

#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/translation.hpp"

namespace s1_reflexes {
// Candidate SIM: rectangle conservatif, dans base_link. La géométrie est fournie
// par la description générée au lancement, jamais par les anciens secteurs LiDAR.
struct Enveloppe {
  double xmin{0.0}, xmax{0.0}, ymin{0.0}, ymax{0.0};
  double lidar_x{0.0}, lidar_y{0.0}, lidar_yaw{0.0};
  std::size_t min_rayons{360};
  bool inf_est_absence_echo{false};
};

inline bool enveloppe_valide(const Enveloppe& e) {
  return std::isfinite(e.xmin) && std::isfinite(e.xmax) &&
         std::isfinite(e.ymin) && std::isfinite(e.ymax) &&
         std::isfinite(e.lidar_x) && std::isfinite(e.lidar_y) &&
         std::isfinite(e.lidar_yaw) && e.xmin < 0 && e.xmax > 0 &&
         e.ymin < 0 && e.ymax > 0 && e.min_rayons >= 2;
}

inline bool balayage_complet(const Balayage& b, const Enveloppe& e) {
  if (!enveloppe_valide(e) || b.ranges.size() < e.min_rayons ||
      !std::isfinite(b.angle_min_rad) || !std::isfinite(b.angle_increment_rad) ||
      b.angle_increment_rad <= 0.0 || b.angle_increment_rad > 0.1 ||
      !b.min_portee || !b.max_portee || !std::isfinite(*b.min_portee) ||
      !std::isfinite(*b.max_portee) || *b.min_portee <= 0 || *b.max_portee <= *b.min_portee) {
    return false;
  }
  const double couverture = b.angle_increment_rad * static_cast<double>(b.ranges.size());
  if (std::abs(couverture - kDeuxPi) > 1.5 * b.angle_increment_rad) return false;
  bool echo_fini = false;
  for (double r : b.ranges) {
    if (std::isfinite(r) && r >= *b.min_portee && r <= *b.max_portee) {
      echo_fini = true;
    } else if (!(e.inf_est_absence_echo && std::isinf(r) && r > 0.0)) {
      return false;  // un rayon inconnu n'est pas une zone libre
    }
  }
  return echo_fini;  // un scan entièrement vide/invalide ne prouve rien
}

struct MouvementDecision {
  double vx{0}, vy{0}, wz{0};
  TranslationStatus status{TranslationStatus::invalid_input};
  std::size_t auto_echos{0};
};

// Distance, depuis le LiDAR, à laquelle un rayon quitte le gabarit du porteur.
// Le LiDAR est à l'intérieur du gabarit : tout écho plus proche que cette sortie
// est nécessairement une partie du robot lui-même.
inline double sortie_du_gabarit(const Enveloppe& e, double angle) {
  const double dx = std::cos(angle), dy = std::sin(angle);
  double sortie = std::numeric_limits<double>::infinity();
  if (dx > 1e-12) sortie = std::min(sortie, (e.xmax - e.lidar_x) / dx);
  if (dx < -1e-12) sortie = std::min(sortie, (e.xmin - e.lidar_x) / dx);
  if (dy > 1e-12) sortie = std::min(sortie, (e.ymax - e.lidar_y) / dy);
  if (dy < -1e-12) sortie = std::min(sortie, (e.ymin - e.lidar_y) / dy);
  return sortie;
}

// Distance parcourable avant intersection rayon/rectangle dilaté (slab test).
// En rotation combinée on utilise une enveloppe DISQUE conservative, augmentée
// de la longueur d'arc maximale pendant le temps de réaction. Aucun calcul de
// trajectoire motorisée ou qualification de freinage n'est revendiqué ici.
inline MouvementDecision evaluer_enveloppe(const Balayage& b, const Enveloppe& e,
    const StopModel& m, double vx, double vy, double wz, bool frais) {
  using S = TranslationStatus;
  const auto stop = [](S s) { return MouvementDecision{0, 0, 0, s}; };
  if (!std::isfinite(vx) || !std::isfinite(vy) || !std::isfinite(wz) ||
      !std::isfinite(m.margin_m) || m.margin_m <= 0 ||
      !std::isfinite(m.reaction_s) || m.reaction_s <= 0 || !enveloppe_valide(e)) {
    return stop(S::invalid_input);
  }
  const double v = std::hypot(vx, vy);
  if (!std::isfinite(v)) return stop(S::invalid_input);
  if (v == 0 && wz == 0) return stop(S::stationary);
  if (!frais) return stop(S::stale_scan);
  if (!balayage_complet(b, e)) return stop(S::unknown_corridor);
  const double rayon = std::hypot(std::max(-e.xmin, e.xmax), std::max(-e.ymin, e.ymax));
  const double trajet = v * m.reaction_s;
  // Si la portée ne couvre pas l'enveloppe balayée entière, une absence d'écho
  // au-delà de cette portée ne suffit pas à autoriser le déplacement.
  if (!std::isfinite(trajet) || *b.max_portee < rayon + m.margin_m + trajet +
      std::hypot(e.lidar_x, e.lidar_y)) return stop(S::unknown_corridor);
  const double ux = v > 0 ? vx / v : 0, uy = v > 0 ? vy / v : 0;
  // Auto-échos : le LiDAR voit le porteur à quelques centimètres (mesuré : 16 rayons
  // à 0,052 m). Ces points tombent à l'intérieur du gabarit et faisaient conclure
  // « obstacle » en permanence, alors que le couloir était libre sur 2,80 m. Un écho
  // plus proche que la sortie du gabarit ne peut pas être un obstacle extérieur : le
  // porteur est opaque, le LiDAR ne verrait pas à travers. On l'écarte, et on exige
  // que les échos extérieurs restent majoritaires pour que le couloir soit « connu ».
  std::size_t utiles = 0;
  std::size_t auto_echos = 0;
  for (std::size_t i = 0; i < b.ranges.size(); ++i) {
    const double r = b.ranges[i];
    if (!std::isfinite(r)) { ++utiles; continue; } // +inf : absence d'écho, validée
    const double a = b.angle_min_rad + static_cast<double>(i) * b.angle_increment_rad + e.lidar_yaw;
    if (r < sortie_du_gabarit(e, a) - 1e-9) { ++auto_echos; continue; }
    ++utiles;
    const double x = e.lidar_x + r * std::cos(a), y = e.lidar_y + r * std::sin(a);
    if (wz != 0.0) {
      if (std::hypot(x, y) <= rayon + m.margin_m + trajet) return stop(S::obstacle);
      continue;
    }
    if (x >= e.xmin && x <= e.xmax && y >= e.ymin && y <= e.ymax) {
      return stop(S::obstacle); // objet déjà dans le gabarit (ou auto-écho à diagnostiquer)
    }
    double entree = -std::numeric_limits<double>::infinity();
    double sortie = std::numeric_limits<double>::infinity();
    const auto tranche = [&](double p, double u, double bas, double haut) {
      if (std::abs(u) < 1e-12) {
        if (p < bas || p > haut) sortie = -std::numeric_limits<double>::infinity();
        return;
      }
      const double s1 = (p - haut) / u, s2 = (p - bas) / u;
      entree = std::max(entree, std::min(s1, s2));
      sortie = std::min(sortie, std::max(s1, s2));
    };
    tranche(x, ux, e.xmin - m.margin_m, e.xmax + m.margin_m);
    tranche(y, uy, e.ymin - m.margin_m, e.ymax + m.margin_m);
    if (sortie < 0 || entree > sortie) continue;
    if (entree <= 0) {
      // Déjà dans la marge, hors du corps : dégagement seulement si le mouvement
      // ne rapproche pas le rectangle de l'obstacle. Le tangentiel exact reste
      // permis; une rotation concomitante est jugée par le disque ci-dessus.
      const double cx = std::clamp(x, e.xmin, e.xmax), cy = std::clamp(y, e.ymin, e.ymax);
      if ((x-cx)*ux + (y-cy)*uy > 1e-9) return stop(S::obstacle);
      continue;
    }
    if (entree <= trajet) return stop(S::obstacle);
  }
  // Un scan réduit en majorité à des auto-échos ne prouve pas que le couloir est libre.
  if (utiles * 2 < b.ranges.size()) return stop(S::unknown_corridor);
  return {vx, vy, wz, S::allowed, auto_echos};
}
}  // namespace s1_reflexes
