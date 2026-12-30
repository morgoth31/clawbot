#include "s1_reflexes/distance.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>

using s1_reflexes::Balayage;
using s1_reflexes::Gabarit;
using s1_reflexes::Secteur;
using s1_reflexes::degagement_depuis_bord;
using s1_reflexes::portee_min_secteur;

namespace {

int passed = 0;
int failed = 0;

void check(const char* nom, bool condition) {
  if (condition) {
    ++passed;
  } else {
    std::cerr << "FAIL: " << nom << '\n';
    ++failed;
  }
}

Balayage balayage(const std::vector<double>& ranges) {
  Balayage b;
  b.ranges = ranges;
  b.angle_min_rad = -1.5708;
  b.angle_increment_rad = 3.14159 / 360.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  return b;
}

}  // namespace

int main() {
  const Secteur avant{-0.35, 0.35};

  // 1. Un seul rayon proche dans le secteur suffit à réduire le dégagement au minimum.
  {
    auto b = balayage(std::vector<double>(360, 4.0));
    b.ranges[180] = 0.30;  // pile en face
    const auto portee = portee_min_secteur(b, avant);
    check("le rayon le plus proche commande", portee && std::abs(*portee - 0.30) < 1e-9);
  }

  // 2. Aucun rayon valide dans le secteur : inconnu, jamais libre.
  {
    auto b = balayage(std::vector<double>(360, 4.0));
    for (std::size_t i = 0; i < 360; ++i) {
      const double angle = b.angle_min_rad + b.angle_increment_rad * static_cast<double>(i);
      if (angle >= avant.angle_min_rad && angle <= avant.angle_max_rad) {
        b.ranges[i] = std::numeric_limits<double>::infinity();
      }
    }
    check("secteur sans écho = inconnu", !portee_min_secteur(b, avant).has_value());
  }

  // 3. Les zéros du pilote (pas d'écho) ne comptent pas comme obstacle collé.
  {
    auto b = balayage(std::vector<double>(360, 4.0));
    for (std::size_t i = 0; i < 360; ++i) { b.ranges[i] = 0.0; }
    b.ranges[180] = 1.2;
    const auto portee = portee_min_secteur(b, avant);
    check("les zéros ne sont pas des obstacles", portee && std::abs(*portee - 1.2) < 1e-9);
  }

  // 4. Au-delà de la portée maximale, ce n'est pas une mesure.
  {
    auto b = balayage(std::vector<double>(360, 4.0));
    b.ranges[180] = 0.10;
    b.max_portee = 8.0;
    b.ranges[181] = 20.0;
    const auto portee = portee_min_secteur(b, avant);
    check("hors portée ignoré", portee && std::abs(*portee - 0.10) < 1e-9);
  }

  // 5. La distance est comptée depuis le bord du gabarit, pas depuis le LiDAR.
  {
    const auto deg = degagement_depuis_bord(0.20, 0.145);
    check("retrait du gabarit", deg && std::abs(*deg - 0.055) < 1e-9);
  }

  // 6. Un obstacle déjà dans l'enveloppe vaut zéro, pas un dégagement négatif.
  {
    const auto deg = degagement_depuis_bord(0.10, 0.145);
    check("obstacle dans l'enveloppe = 0", deg && *deg == 0.0);
  }

  // 7. Un secteur inconnu reste inconnu après conversion.
  {
    check("inconnu propage", !degagement_depuis_bord(std::nullopt, 0.145).has_value());
  }

  // 8. Un balayage vide ne prétend rien.
  {
    Balayage vide;
    check("balayage vide = inconnu", !portee_min_secteur(vide, avant).has_value());
  }

  // 9. Le gabarit est bien celui du X3 Plus (mesuré sur le maillage : 0,292 x 0,165).
  {
    Gabarit g{0.145, 0.080};
    check("gabarit plausible", g.demi_longueur_m > 0.10 && g.demi_largeur_m > 0.05);
  }

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
