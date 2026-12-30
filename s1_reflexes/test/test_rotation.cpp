// Copyright 2026 Clawbot
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Rotation : le disque balayé, pas le cône.
//
// Une translation n'engage que le couloir demandé ; une rotation engage tout le tour. La
// règle testée ici est donc plus large que celle de test_corridor, et deux défauts y sont
// couverts explicitement : le déport du LiDAR (une même distance ne protège pas pareil
// devant et derrière) et la couverture du tour (un demi-tour de mesures ne prouve rien sur
// l'autre moitié).

#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/translation.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <optional>

using namespace s1_reflexes;  // NOLINT

namespace {

int passed = 0;
int failed = 0;

void check(const char* nom, bool c) {
  if (c) {
    ++passed;
  } else {
    std::cerr << "FAIL: " << nom << '\n';
    ++failed;
  }
}

// Tour complet de 720 rayons valant tous `d`.
Balayage b_plat(double d) {
  Balayage b;
  b.ranges.assign(720, d);
  b.angle_min_rad = -3.14159265358979;
  b.angle_increment_rad = 6.28318530717959 / 720.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  return b;
}

constexpr double kDemiLongueur = 0.145;  // avant / arrière du gabarit
constexpr double kDemiLargeur = 0.080;
constexpr double kOffsetLidar = 0.105;  // LiDAR en avant du centre (défaut n°3 du §4)
constexpr double kMarge = 0.05;

}  // namespace

int main() {
  // Le rayon balayé se calcule depuis le LiDAR, donc avec son déport : le point le plus
  // loin du LiDAR est le bord avant, à 0,145 + 0,105 = 0,250 m, et le rayon du disque vaut
  // hypot(0,250 ; 0,080) = 0,2625 m. (Le plan annonçait 0,2683 m : erreur d'arithmétique
  // dans le plan, pas dans le code — la valeur exacte est vérifiée ici.)
  const double rayon = rayon_balaye(kDemiLongueur, kDemiLargeur, kOffsetLidar);
  check("rayon balaye depuis le lidar",
        std::abs(rayon - std::hypot(kDemiLongueur + kOffsetLidar, kDemiLargeur)) < 1e-12);
  check("rayon balaye proche de 0,2625 m", std::abs(rayon - 0.2625) < 1e-3);

  // Le déport compte : ignorer le LiDAR ferait retenir hypot(0,145 ; 0,080) = 0,1656 m,
  // soit 9,7 cm de moins — exactement la distance à laquelle on casserait quelque chose
  // en tournant devant un mur.
  check("le deport du lidar agrandit le rayon",
        rayon > std::hypot(kDemiLongueur, kDemiLargeur) + 0.09);
  // Symétrie : un LiDAR monté en arrière donne le même rayon. Le signe du déport ne doit
  // pas rendre la rotation plus permissive d'un côté que de l'autre.
  check("rayon identique avec un lidar monte en arriere",
        std::abs(rayon_balaye(kDemiLongueur, kDemiLargeur, -kOffsetLidar) - rayon) < 1e-12);

  // Rotation refusée sous le rayon balayé (0,2625 + 0,05 = 0,3125 m).
  check("rotation refusee sous le rayon balaye",
        !rotation_possible(b_plat(0.20), kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));
  check("rotation refusee juste sous le seuil",
        !rotation_possible(b_plat(0.31), kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));
  // À 0,40 m, la rotation est libre.
  check("rotation libre au-dela",
        rotation_possible(b_plat(0.40), kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));

  // Un seul rayon intrus dans un tour par ailleurs libre suffit : c'est le coin de table
  // qu'on ne voit que dans une direction.
  Balayage presque = b_plat(1.50);
  presque.ranges[123] = 0.12;
  check("un seul rayon proche suffit a refuser",
        !rotation_possible(presque, kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));

  // Mesures inexploitables : le tour n'est pas observé, donc il n'est pas libre.
  Balayage vide;
  vide.angle_increment_rad = 0.01;
  check("scan vide = pas de rotation",
        !rotation_possible(vide, kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));

  Balayage illisible = b_plat(0.02);  // tout sous la portée minimale du capteur
  check("aucune mesure valide = pas de rotation",
        !rotation_possible(illisible, kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));

  // Le défaut que ce banc existe pour empêcher : un demi-tour de mesures, tout lointain,
  // ne dit rien de l'autre moitié. Sans contrôle de couverture, la fonction rendrait
  // « libre » et la base tournerait vers ce qu'elle n'a pas vu.
  Balayage demi = b_plat(3.00);
  demi.ranges.resize(360);
  check("un demi-tour ne prouve rien sur l'autre moitie",
        !rotation_possible(demi, kDemiLongueur, kDemiLargeur, kOffsetLidar, kMarge));

  // ── arbitrage ─────────────────────────────────────────────────────────────────
  // La géométrie dit si le disque est libre ; l'arbitrage dit ce qu'on publie. Ces cas
  // fixent le contrat du nœud : une rotation non prouvée libre ne sort jamais sur
  // /cmd_vel_safe, et une mesure périmée prime sur une géométrie favorable.
  Clearances frais;
  frais.scan_fresh = true;
  const auto libre = evaluate_rotation(0.8, true, frais);
  check("rotation libre = consigne transmise", libre.status == TranslationStatus::allowed &&
                                                    std::abs(libre.wz - 0.8) < 1e-12);
  const auto bloque = evaluate_rotation(0.8, false, frais);
  check("rotation bloquee = zero transmis",
        bloque.status == TranslationStatus::obstacle && bloque.wz == 0.0);
  Clearances perime;
  perime.scan_fresh = false;
  check("scan perime = refus meme si le disque semble libre",
        evaluate_rotation(0.8, true, perime).status == TranslationStatus::stale_scan);
  check("sans consigne = stationnaire", evaluate_rotation(0.0, true, frais).status ==
                                            TranslationStatus::stationary);
  check("consigne non finie = entree invalide",
        evaluate_rotation(std::numeric_limits<double>::quiet_NaN(), true, frais).status ==
            TranslationStatus::invalid_input);

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
