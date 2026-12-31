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

// Validité des mesures qui encadrent un déplacement : IMU, tension, servo du bras.
//
// Principe, le même que partout ailleurs dans ce paquet : une grandeur absente n'est pas
// zéro. Un IMU muet n'est pas un robot à plat ; une tension inconnue n'est pas 12,4 V ; un
// servo illisible n'est pas un servo à 0°. L'inconnu n'autorise donc que ce qui est
// démontré sûr — c'est-à-dire une allure réduite, jamais l'allure nominale.
//
// Deux grandeurs arrêtent complètement : une inclinaison au-delà de 12° (défaut 5 du §4, la
// carte ne remplit pas le champ de roulis et rien ne prouve que la base est à plat) et une
// consigne non finie.

#pragma once

#include <algorithm>
#include <cmath>
#include <optional>

namespace s1_reflexes {

enum Alerte : unsigned {
  kAucune = 0u,
  kImuAbsente = 1u << 0,
  kImuAberrante = 1u << 1,
  kInclinaison = 1u << 2,
  kTensionInconnue = 1u << 3,
  kTensionBasse = 1u << 4,
  kServoInconnu = 1u << 5,
};

struct Mesures {
  double age_imu_s{1e9};              // temps depuis la dernière IMU reçue
  std::optional<double> roulis_rad{};  // inclinaison latérale, absente si jamais reçue
  std::optional<double> tangage_rad{};
  double age_tension_s{1e9};
  std::optional<double> tension_v{};
  double duree_tension_basse_s{0.0};  // depuis combien de temps la tension est sous le seuil
  std::optional<double> servo_deg{};  // un servo illisible reste vide, jamais remplacé par 0
};

struct Limites {
  double vitesse_reduite_m_s{0.10};       // allure de repli quand une mesure manque
  double imu_perimee_s{0.50};
  double tension_perimee_s{0.50};
  double inclinaison_max_rad{0.2094395};  // 12°
  double tension_min_v{10.5};
  double tension_basse_s{2.0};            // il faut deux secondes sous le seuil, pas un creux
  // Vitesse angulaire au-delà de laquelle l'accéléromètre n'est plus une référence
  // d'inclinaison : le robot accélère, la gravité apparente se mélange à l'accélération.
  double gyro_max_rad_s{1.5};
};

struct Validation {
  double vitesse_max_m_s{0.0};
  unsigned alertes{kAucune};
  // Arrêt imposé par la mesure, indépendant de l'allure demandée. Sert à couper aussi la
  // rotation : une base inclinée ne tourne pas non plus. « Vitesse max nulle » ne suffit
  // pas — une rotation pure a une demande linéaire nulle, donc un plafond nul sans que
  // rien n'interdise de tourner.
  bool arret_impose{false};
};

inline Validation valider_mesures(const Mesures& m, const Limites& l, double vitesse_demandee) {
  Validation v{};
  if (!std::isfinite(vitesse_demandee) || !std::isfinite(l.vitesse_reduite_m_s) ||
      !std::isfinite(l.inclinaison_max_rad)) {
    v.arret_impose = true;  // demande impossible : on ne roule pas et on ne tourne pas
    return v;
  }
  const double demande = std::abs(vitesse_demandee);
  double plafond = demande;
  const auto reduire = [&plafond, &l]() { plafond = std::min(plafond, l.vitesse_reduite_m_s); };

  // ── IMU : présente, fraîche, finie ──────────────────────────────────────────────
  // L'inclinaison se juge sur la dernière valeur connue, même périmée : un IMU muet après
  // une mesure à 30° ne rend pas la base posée. Une valeur absente ou non finie, elle, ne
  // se juge pas — elle réduit l'allure sans jamais arrêter sur une invention.
  const bool presents = m.roulis_rad.has_value() && m.tangage_rad.has_value();
  const bool finis = presents && std::isfinite(*m.roulis_rad) && std::isfinite(*m.tangage_rad);
  const bool imu_fraiche = std::isfinite(m.age_imu_s) && m.age_imu_s >= 0.0 &&
                           m.age_imu_s <= l.imu_perimee_s;
  if (finis && (std::abs(*m.roulis_rad) > l.inclinaison_max_rad ||
                std::abs(*m.tangage_rad) > l.inclinaison_max_rad)) {
    // Une base inclinée n'est pas une base posée : on ne roule pas dessus.
    v.alertes |= kInclinaison;
    plafond = 0.0;
    v.arret_impose = true;
  } else if (presents && !finis) {
    v.alertes |= kImuAberrante;
    reduire();
  } else if (!presents || !imu_fraiche) {
    v.alertes |= kImuAbsente;
    reduire();
  }

  // ── tension ────────────────────────────────────────────────────────────────────
  const bool tension_fraiche = std::isfinite(m.age_tension_s) && m.age_tension_s >= 0.0 &&
                               m.age_tension_s <= l.tension_perimee_s;
  if (!tension_fraiche || !m.tension_v) {
    v.alertes |= kTensionInconnue;
    reduire();
  } else if (!std::isfinite(*m.tension_v)) {
    v.alertes |= kTensionInconnue;
    reduire();
  } else if (*m.tension_v < l.tension_min_v &&
             std::isfinite(m.duree_tension_basse_s) && m.duree_tension_basse_s >= l.tension_basse_s) {
    v.alertes |= kTensionBasse;
    reduire();
  }

  // ── servo du bras : une alerte, pas une valeur inventée ─────────────────────────
  // Le bras est gardé par les préconditions de S1 (enveloppe de servo), pas ici : ce module
  // ne fait que signaler que l'angle est illisible.
  if (!m.servo_deg || !std::isfinite(*m.servo_deg)) {
    v.alertes |= kServoInconnu;
  }

  v.vitesse_max_m_s = std::min(demande, plafond);
  return v;
}

}  // namespace s1_reflexes
