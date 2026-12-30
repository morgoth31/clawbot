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

// Choix de la consigne active.
//
// Règle du §4 : manette, puis Hermes, puis Nav2, puis skills ; une consigne non renouvelée
// depuis `delai_s` n'existe plus. L'ordre de l'énumération EST la priorité — on ne le
// duplique pas dans une table de correspondance qu'on pourrait désynchroniser.
//
// Trois refus valent « pas une consigne » : une valeur non finie, un âge incohérent, et un
// vecteur nul. Un zéro n'est pas un ordre : c'est le silence d'une source. Conséquence
// assumée du §4 — une manette tenue au neutre ne bloque pas Nav2.

#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <optional>

namespace s1_reflexes {

enum class Source { manette = 0, hermes = 1, nav2 = 2, skill = 3 };

struct Consigne {
  double vx{0.0};
  double vy{0.0};
  double wz{0.0};
  double age_s{1e9};  // temps écoulé depuis la réception, en secondes
};

struct Choix {
  Source source;
  double vx;
  double vy;
  double wz;
};

inline std::optional<Choix> choisir_consigne(const std::array<Consigne, 4>& c, double delai_s) {
  if (!std::isfinite(delai_s) || delai_s <= 0.0) {
    return std::nullopt;
  }
  for (std::size_t i = 0; i < c.size(); ++i) {
    const auto& k = c[i];
    if (!std::isfinite(k.age_s) || !std::isfinite(k.vx) || !std::isfinite(k.vy) ||
        !std::isfinite(k.wz)) {
      continue;  // une consigne non finie n'est pas une consigne
    }
    if (k.age_s < 0.0) {
      continue;  // horloge incohérente : on ne décide pas sur un temps négatif
    }
    if (k.age_s > delai_s) {
      continue;  // périmée
    }
    if (k.vx == 0.0 && k.vy == 0.0 && k.wz == 0.0) {
      continue;  // le silence d'une source n'est pas un ordre d'arrêt
    }
    return Choix{static_cast<Source>(i), k.vx, k.vy, k.wz};
  }
  return std::nullopt;
}

}  // namespace s1_reflexes
