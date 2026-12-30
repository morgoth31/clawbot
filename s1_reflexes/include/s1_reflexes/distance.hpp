#pragma once

#include <algorithm>
#include <cmath>
#include <optional>
#include <vector>

namespace s1_reflexes {

// Mesure de dégagement à partir d'un tour de LiDAR, exprimée depuis le BORD DU GABARIT et
// non depuis le LiDAR (défaut 3 du §4 de la spécification).
//
// Un secteur sans aucun rayon valide n'est pas « libre » : il est inconnu (nullopt). Un
// gabarit plus large que le secteur ne voit qu'une partie du couloir balayé : on garde donc
// le minimum de tous les rayons du secteur, pas la moyenne.

struct Secteur {
  double angle_min_rad;
  double angle_max_rad;
};

struct Balayage {
  std::vector<double> ranges;      // portées du LaserScan, dans l'ordre
  double angle_min_rad{0.0};       // angle du premier rayon
  double angle_increment_rad{0.0};
  std::optional<double> min_portee;  // portée minimale valide annoncée par le capteur
  std::optional<double> max_portee;
};

// Demi-dimensions du gabarit, depuis le centre du LiDAR vers le bord considéré.
struct Gabarit {
  double demi_longueur_m;  // avant / arrière : 0,145 m sur le X3 Plus
  double demi_largeur_m;   // côtés             : 0,080 m
};

// Portée minimale observée dans un secteur, ou nullopt si le secteur n'a aucun rayon valide.
inline std::optional<double> portee_min_secteur(const Balayage& balayage, const Secteur& secteur) {
  if (balayage.ranges.empty() || balayage.angle_increment_rad == 0.0) {
    return std::nullopt;
  }
  const double min_valide = balayage.min_portee.value_or(0.05);
  const double max_valide = balayage.max_portee.value_or(8.0);
  std::optional<double> meilleur;
  for (std::size_t i = 0; i < balayage.ranges.size(); ++i) {
    const double angle = balayage.angle_min_rad + balayage.angle_increment_rad * static_cast<double>(i);
    if (angle < secteur.angle_min_rad || angle > secteur.angle_max_rad) {
      continue;
    }
    const double r = balayage.ranges[i];
    if (!std::isfinite(r) || r < min_valide || r > max_valide) {
      continue;  // 0, inf ou NaN : pas un écho exploitable
    }
    meilleur = meilleur ? std::min(*meilleur, r) : r;
  }
  return meilleur;
}

// Dégagement le long d'une direction quelconque, pour une translation combinée (vx, vy).
//
// On ne peut pas déduire un couloir diagonal de deux couloirs d'axe : un obstacle peut se
// trouver exactement sur la diagonale sans être le plus proche sur aucun des deux axes.
// On prend donc tous les rayons dans un cône autour du cap demandé, et on retire le
// retrait du gabarit projeté sur ce cap.
inline std::optional<double> degagement_directionnel(const Balayage& balayage, double cap_rad,
                                                     double demi_cone_rad) {
  if (!std::isfinite(cap_rad) || !std::isfinite(demi_cone_rad) || demi_cone_rad <= 0.0) {
    return std::nullopt;
  }
  double cible = std::atan2(std::sin(cap_rad), std::cos(cap_rad));  // replié dans ]-pi, pi]
  std::optional<double> meilleur;
  if (balayage.ranges.empty() || balayage.angle_increment_rad == 0.0) {
    return std::nullopt;
  }
  const double min_valide = balayage.min_portee.value_or(0.05);
  const double max_valide = balayage.max_portee.value_or(8.0);
  for (std::size_t i = 0; i < balayage.ranges.size(); ++i) {
    double angle = balayage.angle_min_rad + balayage.angle_increment_rad * static_cast<double>(i);
    angle = std::atan2(std::sin(angle - cible), std::cos(angle - cible));  // écart au cap
    if (std::abs(angle) > demi_cone_rad) {
      continue;
    }
    const double r = balayage.ranges[i];
    if (!std::isfinite(r) || r < min_valide || r > max_valide) {
      continue;
    }
    meilleur = meilleur ? std::min(*meilleur, r) : r;
  }
  if (!meilleur) {
    return std::nullopt;
  }
  return *meilleur;
}

// Retrait du gabarit dans une direction : projection du rectangle sur le cap.
inline double retrait_gabarit(double cap_rad, double demi_longueur_m, double demi_largeur_m) {
  return std::abs(std::cos(cap_rad)) * demi_longueur_m +
         std::abs(std::sin(cap_rad)) * demi_largeur_m;
}

// Dégagement depuis le bord du gabarit. Une mesure plus courte que le rayon du gabarit vaut
// zéro : l'obstacle est déjà dans l'enveloppe, il n'y a aucune marge.
inline std::optional<double> degagement_depuis_bord(const std::optional<double>& portee_m,
                                                    double retrait_m) {
  if (!portee_m) {
    return std::nullopt;
  }
  const double degagement = *portee_m - retrait_m;
  if (!std::isfinite(degagement)) {
    return std::nullopt;
  }
  return std::max(0.0, degagement);
}

}  // namespace s1_reflexes
