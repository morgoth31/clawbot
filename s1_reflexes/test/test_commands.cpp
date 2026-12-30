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

// Priorité des consignes et expiration : le banc fixe qui commande quand plusieurs
// commandent, et surtout à partir de quand une consigne n'existe plus. Une consigne
// oubliée est plus dangereuse qu'une consigne absente : elle fait avancer une base que
// personne ne pilote plus.

#include "s1_reflexes/commands.hpp"

#include <array>
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>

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

constexpr double kDelai = 0.3;  // §4 : expiration d'une consigne

}  // namespace

int main() {
  // ── priorité ────────────────────────────────────────────────────────────────────
  std::array<Consigne, 4> c{};
  c[0] = {0.0, 0.0, 0.0, 0.0};   // manette au repos
  c[2] = {0.2, 0.0, 0.0, 0.05};  // Nav2 demande d'avancer
  const auto nav = choisir_consigne(c, kDelai);
  check("nav2 pris quand la manette est au repos", nav && nav->source == Source::nav2);
  check("la consigne retenue est celle de nav2",
        nav && std::abs(nav->vx - 0.2) < 1e-12 && nav->wz == 0.0);

  c[0] = {0.0, 0.0, 1.0, 0.10};  // la manette tourne
  const auto manette = choisir_consigne(c, kDelai);
  check("manette prioritaire sur nav2", manette && manette->source == Source::manette);
  check("la valeur retenue est celle de la manette", manette && std::abs(manette->wz - 1.0) < 1e-12);

  // Hermes passe avant Nav2, Nav2 avant les skills : l'ordre de l'énumération est la règle.
  std::array<Consigne, 4> h{};
  h[1] = {0.0, 0.1, 0.0, 0.02};
  h[2] = {0.2, 0.0, 0.0, 0.02};
  h[3] = {0.3, 0.0, 0.0, 0.02};
  check("hermes avant nav2 et skills",
        choisir_consigne(h, kDelai) && choisir_consigne(h, kDelai)->source == Source::hermes);
  h[1] = {};
  check("nav2 avant les skills",
        choisir_consigne(h, kDelai) && choisir_consigne(h, kDelai)->source == Source::nav2);

  // ── expiration ──────────────────────────────────────────────────────────────────
  c[0].age_s = 0.5;  // manette plus renouvelée
  check("consigne expiree ignoree",
        choisir_consigne(c, kDelai) && choisir_consigne(c, kDelai)->source == Source::nav2);
  // Juste sous la limite : encore valable. C'est la borne qui décide, pas l'arrondi.
  c[0].age_s = 0.29;
  check("consigne juste fraiche encore valable",
        choisir_consigne(c, kDelai)->source == Source::manette);
  c[0].age_s = 0.300001;
  check("consigne juste perimee deja ignoree",
        choisir_consigne(c, kDelai)->source == Source::nav2);

  c[2].age_s = 1.0;
  c[1].age_s = 1.0;
  c[3].age_s = 1.0;
  check("plus aucune consigne fraiche", !choisir_consigne(c, kDelai).has_value());

  // ── entrées douteuses ──────────────────────────────────────────────────────────
  std::array<Consigne, 4> inf{};
  inf[3] = {std::nan(""), 0.0, 0.0, 0.0};
  check("consigne non finie rejetee", !choisir_consigne(inf, kDelai).has_value());

  std::array<Consigne, 4> age_infini{};
  age_infini[3] = {0.2, 0.0, 0.0, std::numeric_limits<double>::infinity()};
  check("age infini = consigne jamais recue", !choisir_consigne(age_infini, kDelai).has_value());

  std::array<Consigne, 4> negatif{};
  negatif[3] = {0.2, 0.0, 0.0, -1.0};
  check("age negatif rejete (horloge incoherente)", !choisir_consigne(negatif, kDelai).has_value());

  std::array<Consigne, 4> zero{};
  zero[3] = {0.0, 0.0, 0.0, 0.01};
  check("un zero n'est pas un ordre", !choisir_consigne(zero, kDelai).has_value());

  check("delai nul = aucune consigne valable", !choisir_consigne(zero, 0.0).has_value());
  check("delai non fini = aucune consigne valable",
        !choisir_consigne(zero, std::numeric_limits<double>::quiet_NaN()).has_value());

  // ── ce que le banc ne couvre pas ────────────────────────────────────────────────
  // Un zéro de la manette est traité comme une absence d'ordre, donc Nav2 peut reprendre
  // la main pendant que l'opérateur tient les sticks au neutre. C'est la règle du §4 (une
  // consigne nulle n'est pas un ordre) ; le cas est vérifié ici comme un choix assumé, pas
  // comme un oubli.
  std::array<Consigne, 4> neutre{};
  neutre[0] = {0.0, 0.0, 0.0, 0.01};
  neutre[2] = {0.2, 0.0, 0.0, 0.01};
  check("manette au neutre laisse passer nav2 (choix du §4)",
        choisir_consigne(neutre, kDelai)->source == Source::nav2);

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
