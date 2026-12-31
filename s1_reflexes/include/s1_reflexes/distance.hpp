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


constexpr double kDeuxPi = 6.283185307179586;

// ── Couloir balayé par le vrai rectangle ───────────────────────────────────────
// Les secteurs (avant, arrière, gauche, droite) ne décrivent pas la carrosserie : mesuré
// avec un poteau de 6 cm, la règle par secteurs laissait six contacts sur neuf trajets, dont
// trois par l'arrière et un devant une roue. Un secteur de ±20° ne couvre pas la largeur du
// robot, et le « secteur arrière » ne regardait qu'un côté.
//
// La règle retenue ne découpe plus le tour en secteurs : chaque écho est ramené dans le
// repère du robot, et l'on calcule la distance que le RECTANGLE peut parcourir dans la
// direction demandée avant de le toucher. C'est un balayage exact (Minkowski) sur les
// données, pas une approximation par cône.
struct GabaritCarre {
  double avant_m;        // bord avant, depuis l'origine de base_link
  double arriere_m;      // bord arrière, négatif
  double demi_largeur_m; // flanc
  double offset_lidar_m; // position du LiDAR sur l'axe x de base_link
};

// Distance, depuis le LiDAR, à laquelle se trouve la coque du robot dans une direction
// donnée. Le capteur est À L'INTÉRIEUR de la carrosserie : tout écho plus court que cette
// distance est le robot lui-même. C'est exactement le défaut qui faisait apparaître quatre
// rayons à 0,0501 m dans le cône frontal et rendait le LiDAR « aveugle ».
inline double portee_coque(const GabaritCarre& g, double angle_rad) {
  const double ux = std::cos(angle_rad), uy = std::sin(angle_rad);
  const double px = g.offset_lidar_m, py = 0.0;   // le LiDAR, dans base_link
  // Sortie de la boîte depuis un point intérieur : méthode des tranches.
  double sortie = 1e9;
  const auto tranche = [&](double p, double u, double bas, double haut) {
    if (std::abs(u) < 1e-12) {
      if (p < bas || p > haut) sortie = -1.0;   // direction parallèle et hors de la bande
      return;
    }
    sortie = std::min(sortie, std::max((bas - p) / u, (haut - p) / u));
  };
  tranche(px, ux, g.arriere_m, g.avant_m);
  tranche(py, uy, -g.demi_largeur_m, g.demi_largeur_m);
  return sortie > 0.0 ? sortie : 0.0;
}

enum class MotifRefus {
  aucun,            // le couloir est jugé
  scan_vide,        // aucun rayon
  scan_invalide,    // aucun rayon exploitable (NaN, inf, hors portée)
  scan_incomplet,   // le tour n'est pas observé sur 360°
};

inline const char* nom(MotifRefus m) {
  switch (m) {
    case MotifRefus::aucun: return "couloir_juge";
    case MotifRefus::scan_vide: return "scan_vide";
    case MotifRefus::scan_invalide: return "scan_invalide";
    case MotifRefus::scan_incomplet: return "scan_incomplet";
  }
  return "inconnu";
}

// Distance libre dans la direction demandée, ou nullopt avec son motif.
//
// Refuser n'est pas la même chose qu'autoriser : un scan vide, entièrement invalide ou
// incomplet ne prouve RIEN. La version d'origine de cette fonction rendait « libre » dans ces
// trois cas, ce qui autorisait le mouvement à l'aveugle — c'était le défaut le plus grave de
// la règle précédente.
inline std::optional<double> distance_libre(const Balayage& b, const GabaritCarre& g,
                                            double vx, double vy, double marge_m,
                                            MotifRefus* motif = nullptr) {
  const auto refus = [motif](MotifRefus m) { if (motif) *motif = m; return std::nullopt; };
  if (!std::isfinite(vx) || !std::isfinite(vy)) return refus(MotifRefus::scan_invalide);
  const double v = std::hypot(vx, vy);
  if (v <= 0.0) return refus(MotifRefus::aucun);
  if (b.ranges.empty() || !(b.angle_increment_rad > 0.0)) return refus(MotifRefus::scan_vide);
  if (!std::isfinite(g.avant_m) || !std::isfinite(g.arriere_m) ||
      !std::isfinite(g.demi_largeur_m) || !std::isfinite(g.offset_lidar_m)) {
    return refus(MotifRefus::scan_invalide);
  }
  const double min_valide = b.min_portee.value_or(0.05);
  const double max_valide = b.max_portee.value_or(8.0);
  const double ux = vx / v, uy = vy / v;

  // Couverture : un tour tronqué ne prouve rien sur la partie qu'il ne regarde pas.
  std::size_t premier = b.ranges.size(), dernier = 0, exploitable = 0;
  for (std::size_t i = 0; i < b.ranges.size(); ++i) {
    const double r = b.ranges[i];
    if (!std::isfinite(r) || r < min_valide || r > max_valide) continue;
    ++exploitable;
    premier = std::min(premier, i);
    dernier = i;
  }
  if (exploitable == 0) return refus(MotifRefus::scan_invalide);
  const double couverture = static_cast<double>(dernier - premier + 1) * b.angle_increment_rad;
  if (couverture < kDeuxPi - 1.5 * b.angle_increment_rad) return refus(MotifRefus::scan_incomplet);

  std::optional<double> entree_min = std::nullopt;
  for (std::size_t i = 0; i < b.ranges.size(); ++i) {
    const double r = b.ranges[i];
    if (!std::isfinite(r) || r < min_valide || r > max_valide) continue;
    const double angle = b.angle_min_rad + b.angle_increment_rad * static_cast<double>(i);
    if (r <= portee_coque(g, angle) + 1e-6) continue;   // c'est le robot, pas un obstacle
    const double x = g.offset_lidar_m + r * std::cos(angle);
    const double y = r * std::sin(angle);
    double entree = -1e9, sortie = 1e9;
    const auto tranche = [&](double p, double u, double bas, double haut) {
      if (std::abs(u) < 1e-9) {
        if (p < bas || p > haut) sortie = -1e9;
        return;
      }
      const double s1 = (p - haut) / u, s2 = (p - bas) / u;
      entree = std::max(entree, std::min(s1, s2));
      sortie = std::min(sortie, std::max(s1, s2));
    };
    tranche(x, ux, g.arriere_m - marge_m, g.avant_m + marge_m);
    tranche(y, uy, -g.demi_largeur_m - marge_m, g.demi_largeur_m + marge_m);
    if (sortie < 0.0 || entree > sortie) continue;   // hors du couloir, ou derrière
    if (entree < 0.0) {
      // Déjà dans la marge : on ne bloque que si l'on s'approche. Sans cette exception, un
      // robot arrêté trop près d'un mur ne pourrait plus s'en écarter — mesuré, il restait
      // prisonnier. Déjà dans la marge ET dans la direction de l'obstacle : distance nulle.
      const double cx = std::clamp(x, g.arriere_m, g.avant_m);
      const double cy = std::clamp(y, -g.demi_largeur_m, g.demi_largeur_m);
      if ((x - cx) * ux + (y - cy) * uy > 1e-6) {
        return 0.0;   // il faut s'écarter, pas avancer
      }
      continue;
    }
    entree_min = entree_min ? std::min(*entree_min, entree) : entree;
  }
  if (motif) *motif = MotifRefus::aucun;
  // Rien dans le couloir : libre jusqu'à la portée maximale du capteur.
  return entree_min.value_or(max_valide);
}

// ── Rotation ────────────────────────────────────────────────────────────────────
// Une translation n'engage que le couloir demandé ; une rotation engage tout le tour. Le
// disque balayé a donc le rayon du point de l'enveloppe le plus éloigné DU LiDAR — pas du
// centre. Avec le LiDAR à 10,5 cm devant le centre (défaut n°3 du §4), ce point est le bord
// avant, à 0,145 + 0,105 = 0,250 m, d'où un rayon de 0,2625 m au lieu des 0,1656 m qu'on
// obtiendrait en ignorant le déport : 9,7 cm de différence, c'est-à-dire la distance à
// laquelle on casse quelque chose en tournant devant un mur.
inline double rayon_balaye(double demi_longueur_m, double demi_largeur_m, double offset_lidar_m) {
  // La valeur absolue est volontaire : un LiDAR monté en arrière doit protéger autant
  // qu'un LiDAR monté en avant. Le signe du déport ne rend pas la rotation plus permissive.
  const double plus_loin = demi_longueur_m + std::abs(offset_lidar_m);
  return std::hypot(plus_loin, demi_largeur_m);
}

// Une rotation n'est permise que si le disque balayé est libre ET si le tour a réellement
// été observé sur 360°. Un demi-tour de mesures lointaines ne prouve rien sur l'autre
// moitié : sans ce contrôle, la base tournerait vers ce qu'elle n'a pas vu.
inline bool rotation_possible(const Balayage& b, double demi_longueur_m, double demi_largeur_m,
                              double offset_lidar_m, double marge_m) {
  if (b.ranges.empty() || !(b.angle_increment_rad > 0.0) || !std::isfinite(demi_longueur_m) ||
      !std::isfinite(demi_largeur_m) || !std::isfinite(offset_lidar_m) || !std::isfinite(marge_m)) {
    return false;
  }
  const double rayon = rayon_balaye(demi_longueur_m, demi_largeur_m, offset_lidar_m) +
                       std::max(0.0, marge_m);
  const double min_valide = b.min_portee.value_or(0.05);
  const double max_valide = b.max_portee.value_or(8.0);
  std::size_t premier = b.ranges.size();
  std::size_t dernier = 0;
  std::size_t observes = 0;
  for (std::size_t i = 0; i < b.ranges.size(); ++i) {
    const double r = b.ranges[i];
    if (!std::isfinite(r) || r < min_valide || r > max_valide) {
      continue;
    }
    ++observes;
    premier = std::min(premier, i);
    dernier = i;
    if (r < rayon) {
      return false;
    }
  }
  if (observes == 0) {
    return false;  // aucune mesure exploitable : le tour n'est pas observé
  }
  const double couverture =
      static_cast<double>(dernier - premier + 1) * b.angle_increment_rad;
  // On tolère le trou normal d'un tour décrit par n rayons (le dernier rayon est à 2π - pas
  // du premier), et rien de plus.
  return couverture >= kDeuxPi - 1.5 * b.angle_increment_rad;
}


}  // namespace s1_reflexes