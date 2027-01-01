// Confronte le réflexe de translation à la vraie carrosserie du X3 Plus.
//   g++ -std=c++17 -I s1_reflexes/include test_gabarit_reel.cpp -o /tmp/t && /tmp/t
// Un poteau de 6 cm de diamètre est placé sur le trajet. Le robot avance à 10 Hz, sans
// latence ni inertie : c'est le cas le plus favorable. Code retour = nombre de contacts
// avec la logique nouvelle. La colonne ACTUEL reste une reference historique.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <optional>
#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/enveloppe.hpp"
#include "s1_reflexes/autorisation.hpp"
#include "s1_reflexes/attitude.hpp"
#include <limits>
#include "s1_reflexes/translation.hpp"
using namespace s1_reflexes;

// urdf/clawbot.urdf.xacro : boîte du châssis, roues et laser_joint. Repère base_link.
constexpr double kAvant = 0.1522, kArriere = -0.1547, kCote = 0.1267, kLidarX = 0.10478;
// Valeurs par défaut de reflex_translation_node.cpp.
constexpr double kDemiLong = 0.145, kDemiLarg = 0.080, kMarge = 0.05, kReaction = 0.35;
constexpr double kPoteau = 0.03;

Balayage scan(double ox, double oy) {
  Balayage b;
  b.angle_min_rad = -3.14159;
  b.angle_increment_rad = 2 * 3.14159 / 359;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  const double px = ox - kLidarX, py = oy;
  for (int i = 0; i < 360; ++i) {
    const double a = b.angle_min_rad + i * b.angle_increment_rad;
    const double t = px * std::cos(a) + py * std::sin(a);
    const double q = px * px + py * py - t * t;
    double d = 4.0;
    if (t > 0 && q < kPoteau * kPoteau) d = std::min(d, t - std::sqrt(kPoteau * kPoteau - q));
    b.ranges.push_back(d);
  }
  return b;
}

// Mêmes secteurs que reflex_translation_node.cpp, fonction tick().
bool actuel(const Balayage& b, double vx, double vy) {
  Clearances c;
  c.scan_fresh = true;
  c.front_m = degagement_depuis_bord(portee_min_secteur(b, {-0.35, 0.35}), kDemiLong);
  c.rear_m = degagement_depuis_bord(portee_min_secteur(b, {3.14159 - 0.35, 3.14159}), kDemiLong);
  c.left_m = degagement_depuis_bord(portee_min_secteur(b, {1.22, 1.92}), kDemiLarg);
  c.right_m = degagement_depuis_bord(portee_min_secteur(b, {-1.92, -1.22}), kDemiLarg);
  if (vx != 0 && vy != 0) {
    const double cap = std::atan2(vy, vx);
    c.corridor_m = degagement_depuis_bord(degagement_directionnel(b, cap, 0.44),
                                          retrait_gabarit(cap, kDemiLong, kDemiLarg));
  }
  return evaluate_translation(vx, vy, c, {kMarge, kReaction}).status == TranslationStatus::allowed;
}

// Gabarit de référence extrait de l'URDF 083dabe. Le lancement dérive les
// paramètres courants de l'URDF généré; ces constantes sont l'oracle du test.
const Enveloppe e{kArriere, kAvant, -kCote, kCote, kLidarX, 0, 0, 360, true};
const StopModel m{kMarge, kReaction};
bool propose(const Balayage& b, double vx, double vy) {
  return evaluer_enveloppe(b, e, m, vx, vy, 0, true).status == TranslationStatus::allowed;
}

template <class F>
double essai(F libre, double vx, double vy, double ox, double oy) {  // cm, négatif = contact
  double x = 0, y = 0, plus_pres = 1e9;
  for (int k = 0; k < 400; ++k) {
    const double px = ox - x, py = oy - y;
    const double dx = std::max({kArriere - px, 0.0, px - kAvant});
    const double dy = std::max(std::abs(py) - kCote, 0.0);
    const double ecart = std::hypot(dx, dy) - kPoteau;
    plus_pres = std::min(plus_pres, ecart);
    if (ecart <= 0) return -1;
    if (!libre(scan(px, py), vx, vy)) return ecart * 100;
    x += vx * 0.1;
    y += vy * 0.1;
  }
  return plus_pres * 100;
}

int main() {
  struct Cas { const char* nom; double vx, vy, ox, oy; } cas[] = {
      {"avant, poteau dans l'axe", 0.2, 0, 1, 0},
      {"avant, poteau devant une roue (12 cm)", 0.2, 0, 1, 0.12},
      {"arriere 0,2 m/s, dans l'axe", -0.2, 0, -1, 0},
      {"arriere 0,1 m/s, dans l'axe", -0.1, 0, -1, 0},
      {"arriere, 8 cm a gauche", -0.2, 0, -1, 0.08},
      {"arriere, 8 cm a droite", -0.2, 0, -1, -0.08},
      {"gauche, a hauteur du LiDAR", 0, 0.2, 0.105, 1},
      {"gauche, a hauteur de la roue arriere", 0, 0.2, -0.11, 1},
      {"diagonale avant gauche", 0.2, 0.2, 1, 1},
  };
  int contacts = 0, contacts_proposes = 0;
  std::printf("%-40s %-12s %s\n", "ecart restant avec la carrosserie", "ACTUEL", "PROPOSE");
  for (const auto& c : cas) {
    const double a = essai(actuel, c.vx, c.vy, c.ox, c.oy);
    const double p = essai(propose, c.vx, c.vy, c.ox, c.oy);
    contacts += a < 0;
    contacts_proposes += p < 0;
    char ta[16], tp[16];
    std::snprintf(ta, sizeof ta, a < 0 ? "CONTACT" : "%.1f cm", a);
    std::snprintf(tp, sizeof tp, p < 0 ? "CONTACT" : "%.1f cm", p);
    std::printf("%-40s %-12s %s\n", c.nom, ta, tp);
  }
  // Un robot arrêté devant un poteau doit pouvoir reculer : ne pas le figer de nouveau.
  const auto devant = scan(kAvant + 0.02 + kPoteau, 0);
  std::printf("a 2 cm d'un poteau : avancer=%d reculer=%d (attendu 0 puis 1)\n",
              propose(devant, 0.1, 0), propose(devant, -0.1, 0));
  std::printf("contacts : actuel %d, propose %d\n", contacts, contacts_proposes);
  int erreurs = 0;
  const auto check = [&](bool ok, const char* nom) {
    std::printf("%s %s\n", ok ? "PASS" : "FAIL", nom);
    erreurs += !ok;
  };
  check(contacts_proposes == 0, "neuf trajets sans contact");
  check(!propose(devant, .1, 0) && propose(devant, -.1, 0), "degagement sans avance dangereuse");
  auto vide = scan(2, 0); vide.ranges.clear();
  check(!propose(vide, .2, 0), "scan vide");
  auto nan = scan(2, 0); std::fill(nan.ranges.begin(), nan.ranges.end(), std::numeric_limits<double>::quiet_NaN());
  check(!propose(nan, .2, 0), "scan tout NaN");
  auto trou = scan(2, 0); trou.ranges[100] = std::numeric_limits<double>::quiet_NaN();
  check(!propose(trou, .2, 0), "rayon inconnu");
  auto court = scan(2, 0); court.ranges.resize(18);
  check(!propose(court, .2, 0), "scan tronque");
  auto inf = scan(2, 0); std::fill(inf.ranges.begin(), inf.ranges.end(), std::numeric_limits<double>::infinity());
  check(!propose(inf, .2, 0), "absence totale d'echo");
  auto retour = scan(2, 0); retour.ranges[100] = std::numeric_limits<double>::infinity();
  check(propose(retour, .2, 0), "absence echo explicite avec scan valide");
  check(evaluer_enveloppe(scan(2,0),e,m,.2,0,0,false).status == TranslationStatus::stale_scan,"scan perime");
  check(evaluer_enveloppe(scan(2,0),e,m,.2,0,.4,true).status == TranslationStatus::allowed,"mouvement combine espace libre");
  check(evaluer_enveloppe(scan(.25,.05),e,m,.2,0,.4,true).status == TranslationStatus::obstacle,"volume combine bloque");
  check(evaluer_enveloppe(scan(2,0),e,m,0,0,.4,true).status == TranslationStatus::allowed,"rotation libre");
  check(evaluer_enveloppe(scan(.25,0),e,m,0,0,.4,true).status == TranslationStatus::obstacle,"rotation obstacle");
  check(!propose(scan(.14,.08),.2,0), "echo dans enveloppe");
  // Auto-échos mesurés dans Gazebo sur le modèle réel : 16 rayons entre 0,052 m et 0,156 m,
  // à ±111…116° et ±153°. Tous tombent à l'intérieur du gabarit du porteur. Ils faisaient
  // conclure « obstacle » sur un couloir libre de 2,80 m ; le porteur étant opaque, un écho
  // plus proche que la sortie du gabarit est le robot lui-même.
  auto propre = scan(2, 0);
  const double releve[][2] = {{-153.9, 0.155}, {-152.9, 0.156}, {-115.8, 0.053}, {-114.8, 0.052},
                             {-113.8, 0.052}, {-112.8, 0.052}, {-111.8, 0.052}, {-110.8, 0.053},
                             {110.8, 0.053},   {111.8, 0.052},  {112.8, 0.052},  {113.8, 0.052},
                             {114.8, 0.052},   {115.8, 0.053},  {152.9, 0.156},  {153.9, 0.155}};
  for (const auto& [deg, r] : releve) {
    const double a = deg * M_PI / 180.0;
    const long i = std::lround((a - propre.angle_min_rad) / propre.angle_increment_rad);
    if (i >= 0 && i < static_cast<long>(propre.ranges.size())) propre.ranges[i] = r;
  }
  check(propose(propre, .2, 0), "auto-echos du porteur ignores");
  check(evaluer_enveloppe(propre, e, m, .2, 0, 0, true).auto_echos == 16, "auto-echos comptes");
  check(evaluer_enveloppe(propre, e, m, .2, 0, 0, true).status == TranslationStatus::allowed,
        "couloir libre malgre les auto-echos");
  // Mais un scan fait surtout d'auto-échos ne prouve rien : on ne roule pas à l'aveugle.
  // Selon la direction, ces points sont soit écartés, soit vus juste devant la face avant ;
  // dans les deux cas la décision doit refuser le mouvement.
  auto aveugle = propre;
  std::fill(aveugle.ranges.begin(), aveugle.ranges.end(), 0.055);
  check(evaluer_enveloppe(aveugle, e, m, .2, 0, 0, true).status != TranslationStatus::allowed,
        "scan sature d'auto-echos = refus");
  Autorisation a;
  check(!a.permet(Source::nav2, 1, .25), "boot bloque");
  a.observer(ModePermis::autonome, 1, .25);
  check(a.permet(Source::nav2, 1.1, .25), "permis autonome frais");
  check(!a.permet(Source::manette,1.1,.25),"deadman absent");
  check(!a.permet(Source::nav2,1.3,.25),"permis expire");
  a.signal_estop(true);
  a.observer(ModePermis::autonome,2,.25);
  check(!a.permet(Source::hermes,2.1,.25),"estop prioritaire");
  a.signal_estop(false);
  a.observer(ModePermis::autonome,3,.25);
  check(!a.permet(Source::nav2,3.1,.25),"false ne rearme pas");
  a.observer(ModePermis::bloque,4,.25);
  a.observer(ModePermis::manuel,4.1,.25);
  check(a.permet(Source::manette,4.2,.25)&&!a.permet(Source::skill,4.2,.25),"rearmement manuel seulement");
  a.observer(lire_permis("inconnu"),5,.25);
  check(!a.permet(Source::manette,5.1,.25),"permis inconnu");
  const std::array<double,9> id{1,0,0,0,1,0,0,0,1};
  const std::array<double,9> retournee{1,0,0,0,-1,0,0,0,-1};
  check(inclinaison_gravite(0,0,9.81,id).value_or(99)<.001,"IMU a plat sans orientation");
  check(inclinaison_gravite(0,0,-9.81,retournee).value_or(99)<.001,"IMU retournee");
  check(inclinaison_gravite(0,4,9,id).value_or(0)>.21,"inclinaison observable");
  check(!inclinaison_gravite(0,0,0,id),"acceleration invalide");
  check(servos_complets({90,180,0,0,90,149}),"six servos valides");
  check(!servos_complets({90,180,-1,0,90,149}),"servo 3 muet");
  check(!servos_complets({90}),"vecteur servo partiel");
  return erreurs != 0;
}
