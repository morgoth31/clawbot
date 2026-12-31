// Non-régression du réflexe de translation sur la vraie carrosserie du X3 Plus.
//
// Ce test remplace `test_gabarit_reel.cpp` : il n'embarque plus une copie de la règle, il
// appelle la bibliothèque réellement utilisée par le nœud (`distance_libre` +
// `evaluate_translation`). Si la règle régresse, ce test tombe.
//
// Un poteau de 6 cm est posé sur le trajet ; le robot avance par pas de 0,1 s, sans latence
// ni inertie — le cas le plus favorable au robot, donc le plus sévère pour la règle.
//
//   colcon test --packages-select s1_reflexes
#include <cmath>
#include <cstdio>
#include <limits>
#include <vector>

#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/gabarit_urdf.hpp"
#include "s1_reflexes/translation.hpp"

namespace {

using s1_reflexes::Balayage;
using s1_reflexes::Clearances;
using s1_reflexes::GabaritCarre;
using s1_reflexes::MotifRefus;
using s1_reflexes::StopModel;
using s1_reflexes::TranslationStatus;

constexpr double kMarge = 0.05;
constexpr double kReaction = 0.35;
constexpr double kPoteau = 0.03;   // rayon d'un poteau de 6 cm

constexpr GabaritCarre kCarre{s1_reflexes::gabarit_urdf::kAvantM,
                              s1_reflexes::gabarit_urdf::kArriereM,
                              s1_reflexes::gabarit_urdf::kDemiLargeurM,
                              s1_reflexes::gabarit_urdf::kOffsetLidarM};

int echecs = 0;

void verifie(bool condition, const char* quoi) {
  if (!condition) {
    std::printf("  ÉCHEC  %s\n", quoi);
    ++echecs;
  }
}

// Scan complet de 360 rayons vu depuis le poteau placé à (ox, oy) dans base_footprint.
Balayage scan_complet(double ox, double oy) {
  Balayage b;
  b.angle_min_rad = -3.14159265;
  b.angle_increment_rad = 2.0 * 3.14159265 / 359.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  b.ranges.reserve(360);
  const double px = ox - kCarre.offset_lidar_m, py = oy;
  for (int i = 0; i < 360; ++i) {
    const double a = b.angle_min_rad + i * b.angle_increment_rad;
    const double t = px * std::cos(a) + py * std::sin(a);
    const double q = px * px + py * py - t * t;
    double d = 4.0;
    if (t > 0.0 && q < kPoteau * kPoteau) {
      d = std::min(d, t - std::sqrt(kPoteau * kPoteau - q));
    }
    b.ranges.push_back(d);
  }
  return b;
}

TranslationStatus decision(const Balayage& b, double vx, double vy) {
  Clearances c;
  c.scan_fresh = true;
  MotifRefus motif = MotifRefus::aucun;
  c.corridor_m = s1_reflexes::distance_libre(b, kCarre, vx, vy, kMarge, &motif);
  return s1_reflexes::evaluate_translation(vx, vy, c, {kMarge, kReaction}).status;
}

// Écart restant avec la carrosserie au moment de l'arrêt (cm), ou −1 en cas de contact.
double essai(double vx, double vy, double ox, double oy) {
  double x = 0.0, y = 0.0, plus_pres = 1e9;
  for (int k = 0; k < 400; ++k) {
    const double px = ox - x, py = oy - y;
    const double dx = std::max({kCarre.arriere_m - px, 0.0, px - kCarre.avant_m});
    const double dy = std::max(std::abs(py) - kCarre.demi_largeur_m, 0.0);
    const double ecart = std::hypot(dx, dy) - kPoteau;
    plus_pres = std::min(plus_pres, ecart);
    if (ecart <= 0.0) return -1.0;
    if (decision(scan_complet(px, py), vx, vy) != TranslationStatus::allowed) return ecart * 100.0;
    x += vx * 0.1;
    y += vy * 0.1;
  }
  return plus_pres * 100.0;
}

void les_neuf_trajets() {
  std::printf("neuf trajets, poteau de 6 cm :\n");
  struct Cas { const char* nom; double vx, vy, ox, oy; } cas[] = {
      {"avant, dans l'axe",                     0.2,  0.0,  1.0,  0.0},
      {"avant, devant une roue (12 cm)",        0.2,  0.0,  1.0,  0.12},
      {"arriere 0,2 m/s, dans l'axe",          -0.2,  0.0, -1.0,  0.0},
      {"arriere 0,1 m/s, dans l'axe",          -0.1,  0.0, -1.0,  0.0},
      {"arriere, 8 cm a gauche",               -0.2,  0.0, -1.0,  0.08},
      {"arriere, 8 cm a droite",               -0.2,  0.0, -1.0, -0.08},
      {"gauche, a hauteur du LiDAR",            0.0,  0.2,  0.105, 1.0},
      {"gauche, a hauteur de la roue arriere",  0.0,  0.2, -0.11,  1.0},
      {"diagonale avant gauche",                0.2,  0.2,  1.0,  1.0},
  };
  int contacts = 0;
  for (const auto& c : cas) {
    const double reste = essai(c.vx, c.vy, c.ox, c.oy);
    contacts += reste < 0.0;
    if (reste < 0.0) std::printf("  CONTACT  %s\n", c.nom);
  }
  std::printf("  contacts : %d sur 9\n", contacts);
  verifie(contacts == 0, "aucun des neuf trajets ne doit toucher le poteau");
}

// Un robot arrêté devant un obstacle doit pouvoir s'en écarter : sinon il est prisonnier.
void la_sortie_reste_possible() {
  const auto devant = scan_complet(kCarre.avant_m + 0.02 + kPoteau, 0.0);
  verifie(decision(devant, 0.1, 0.0) != TranslationStatus::allowed,
          "avancer vers un poteau a 2 cm doit etre refuse");
  verifie(decision(devant, -0.1, 0.0) == TranslationStatus::allowed,
          "reculer pour s'ecarter doit rester permis");
}

// ── Les cas que la règle précédente laissait passer ──────────────────────────────────────
void scan_vide_refuse() {
  Balayage b;
  b.angle_min_rad = -3.14159265;
  b.angle_increment_rad = 2.0 * 3.14159265 / 359.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  MotifRefus motif = MotifRefus::aucun;
  const auto d = s1_reflexes::distance_libre(b, kCarre, 0.2, 0.0, kMarge, &motif);
  verifie(!d && motif == MotifRefus::scan_vide, "un scan vide n'est pas un couloir libre");
  Clearances c;
  c.scan_fresh = true;
  c.corridor_m = d;
  verifie(s1_reflexes::evaluate_translation(0.2, 0.0, c, {kMarge, kReaction}).status !=
              TranslationStatus::allowed,
          "un scan vide ne doit jamais autoriser le mouvement");
}

void scan_entierement_invalide_refuse() {
  Balayage b;
  b.angle_min_rad = -3.14159265;
  b.angle_increment_rad = 2.0 * 3.14159265 / 359.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  b.ranges.assign(360, std::numeric_limits<double>::quiet_NaN());
  MotifRefus motif = MotifRefus::aucun;
  verifie(!s1_reflexes::distance_libre(b, kCarre, 0.2, 0.0, kMarge, &motif) &&
              motif == MotifRefus::scan_invalide,
          "un scan entierement NaN ne doit pas etre juge libre");
  b.ranges.assign(360, std::numeric_limits<double>::infinity());
  motif = MotifRefus::aucun;
  verifie(!s1_reflexes::distance_libre(b, kCarre, 0.2, 0.0, kMarge, &motif) &&
              motif == MotifRefus::scan_invalide,
          "un scan entierement infini ne doit pas etre juge libre");
}

void scan_incomplet_refuse() {
  auto b = scan_complet(1.0, 0.0);
  b.ranges.resize(200);   // 200 rayons : le tour n'est plus observé
  MotifRefus motif = MotifRefus::aucun;
  verifie(!s1_reflexes::distance_libre(b, kCarre, 0.2, 0.0, kMarge, &motif) &&
              motif == MotifRefus::scan_incomplet,
          "un scan tronque ne prouve pas que l'arriere est libre");
}

void mesures_perimees_refusees() {
  Clearances c;
  c.scan_fresh = false;   // le nœud pose ce drapeau d'après l'âge du scan
  c.corridor_m = 5.0;
  verifie(s1_reflexes::evaluate_translation(0.2, 0.0, c, {kMarge, kReaction}).status ==
              TranslationStatus::stale_scan,
          "un scan perime doit refuser la translation");
  verifie(s1_reflexes::evaluate_rotation(0.5, true, c).status == TranslationStatus::stale_scan,
          "un scan perime doit aussi refuser la rotation");
}

void rotation_combinee_a_la_translation() {
  // Translation libre dans l'axe, mais rotation impossible : rien ne doit sortir.
  const auto b = scan_complet(2.5, 0.0);
  Clearances c;
  c.scan_fresh = true;
  c.corridor_m = s1_reflexes::distance_libre(b, kCarre, 0.2, 0.0, kMarge);
  const bool rotation_libre =
      s1_reflexes::rotation_possible(b, 0.1547, kCarre.demi_largeur_m, kCarre.offset_lidar_m, kMarge);
  const auto rot = s1_reflexes::evaluate_rotation(0.6, rotation_libre, c);
  verifie(c.corridor_m.has_value(), "le couloir avant doit etre juge");
  if (rot.status != TranslationStatus::allowed) {
    // C'est le cas qui compte : une composante refusée ne s'exécute pas en attendant l'autre.
    verifie(rot.wz == 0.0, "une rotation refusee doit sortir a zero");
  } else {
    // Si la rotation est jugée libre, un mur doit apparaitre quand on s'en approche.
    const auto proche = scan_complet(0.30, 0.0);
    const bool libre_proche = s1_reflexes::rotation_possible(
        proche, 0.1547, kCarre.demi_largeur_m, kCarre.offset_lidar_m, kMarge);
    verifie(!libre_proche, "une rotation a 30 cm d'un mur doit etre refusee");
  }
  // Et la translation seule, à la même distance, doit rester permise vers l'avant.
  verifie(s1_reflexes::evaluate_translation(0.2, 0.0, c, {kMarge, kReaction}).status ==
              TranslationStatus::allowed,
          "translation seule devant un mur lointain : autorisee");
}

void gabarit_vient_de_la_description() {
  // Valeurs de `urdf/clawbot.urdf.xacro` (boîte du châssis + rayons des roues + laser_joint).
  verifie(std::abs(kCarre.avant_m - 0.1522) < 1e-4, "bord avant du gabarit");
  verifie(std::abs(kCarre.arriere_m + 0.1547) < 1e-4, "bord arriere du gabarit");
  verifie(std::abs(kCarre.demi_largeur_m - 0.1267) < 1e-4, "flanc du gabarit");
  verifie(std::abs(kCarre.offset_lidar_m - 0.10478) < 1e-5, "position du LiDAR");
  // Un gabarit qui ne contient pas le LiDAR n'a aucun sens : le détecter ici évite de
  // relancer une campagne avec des dimensions fausses.
  verifie(kCarre.offset_lidar_m > kCarre.arriere_m && kCarre.offset_lidar_m < kCarre.avant_m,
          "le LiDAR doit etre a l'interieur de la carrosserie");
}

}  // namespace

int main() {
  les_neuf_trajets();
  la_sortie_reste_possible();
  scan_vide_refuse();
  scan_entierement_invalide_refuse();
  scan_incomplet_refuse();
  mesures_perimees_refusees();
  rotation_combinee_a_la_translation();
  gabarit_vient_de_la_description();
  if (echecs == 0) {
    std::printf("gabarit : tous les cas passent\n");
    return 0;
  }
  std::printf("gabarit : %d echec(s)\n", echecs);
  return 1;
}
