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

// Ce banc existe parce que le couloir directionnel a été écrit sans test : une règle de
// sécurité non couverte est une règle qu'on ne peut pas modifier. Il fixe trois choses :
// ce que le cône voit, ce que le gabarit retire, et ce que le refus signifie quand le
// couloir diagonal n'est pas mesuré.

#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/translation.hpp"

#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <optional>
#include <vector>

using namespace s1_reflexes;  // NOLINT

namespace {
int passed = 0;
int failed = 0;
void check(const char* nom, bool c) {
  if (c) { ++passed; } else { std::cerr << "FAIL: " << nom << '\n'; ++failed; }
}
}  // namespace

int main() {
  // Un scan à 4 m partout, un seul écho à 0,60 m pile dans l'axe du cap demandé.
  Balayage b;
  b.ranges.assign(721, 4.0);
  b.angle_min_rad = -3.14159;
  b.angle_increment_rad = 6.28318 / 720.0;
  b.min_portee = 0.05;
  b.max_portee = 8.0;
  b.ranges[360 + 45] = 0.60;  // +45° par rapport à l'axe du robot

  const double cap = 45.0 * 3.14159 / 180.0;
  const auto portee = degagement_directionnel(b, cap, 0.44);
  check("le cone voit l'echo au cap", portee.has_value() && std::abs(*portee - 0.60) < 1e-9);
  check("le retrait du gabarit s'applique",
        std::abs(retrait_gabarit(cap, 0.145, 0.080) -
                 (std::cos(cap) * 0.145 + std::sin(cap) * 0.080)) < 1e-9);

  // Hors du cône, le même scan ne voit rien : la direction n'est pas réputée libre pour
  // autant, elle est simplement non observée. Le contrôle porte sur ce que le cône rend.
  const auto hors = degagement_directionnel(b, -cap, 0.44);
  check("hors cone = pas d'echo dans le cone", hors.has_value() && *hors > 3.9);

  // Une translation combinée jugée avec couloir_m renseigné ne renvoie plus
  // needs_combined_sweep, et bloque bien sous la distance d'arrêt.
  StopModel m{0.05, 0.35};
  Clearances c;
  c.scan_fresh = true;
  c.corridor_m = 0.04;
  const auto d1 = evaluate_translation(0.20, 0.10, c, m);
  check("diagonale bloquee sous la distance d'arret", d1.status == TranslationStatus::obstacle);
  c.corridor_m = 0.50;
  const auto d2 = evaluate_translation(0.20, 0.10, c, m);
  check("diagonale libre au-dela", d2.status == TranslationStatus::allowed);

  // Sans couloir mesuré, le refus reste le refus : deux couloirs d'axe ne prouvent rien
  // sur la diagonale (un obstacle peut n'être le plus proche sur aucun des deux axes).
  Clearances sans;
  sans.scan_fresh = true;
  sans.front_m = 5.0;
  sans.left_m = 5.0;
  check("pas de couloir mesure = pas de jugement",
        evaluate_translation(0.2, 0.1, sans, m).status == TranslationStatus::needs_combined_sweep);

  // Le seuil suit la vitesse : la même distance de couloir passe d'arrêt à libre quand la
  // vitesse baisse, et c'est la vitesse demandée qui compte, pas la vitesse mesurée.
  Clearances seuil;
  seuil.scan_fresh = true;
  seuil.corridor_m = 0.20;
  check("0,20 m a 0,10 m/s passe (0,085 m requis)",
        evaluate_translation(0.10, 0.10, seuil, m).status == TranslationStatus::allowed);
  check("0,20 m a 0,60 m/s bloque (0,260 m requis)",
        evaluate_translation(0.60, 0.60, seuil, m).status == TranslationStatus::obstacle);

  // Un couloir mesuré mais non fini (NaN) ne vaut pas mieux que pas de mesure.
  Clearances abime;
  abime.scan_fresh = true;
  abime.corridor_m = std::numeric_limits<double>::quiet_NaN();
  check("couloir NaN = couloir inconnu",
        evaluate_translation(0.2, 0.1, abime, m).status == TranslationStatus::unknown_corridor);

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
