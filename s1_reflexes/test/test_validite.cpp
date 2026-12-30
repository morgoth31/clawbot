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

// Validité des mesures : ce que le réflexe fait d'une grandeur absente, périmée ou aberrante.
//
// La règle testée ici est celle qui manque le plus souvent : une mesure absente ne vaut
// jamais zéro, et l'inconnu n'autorise que ce qui est démontré sûr. Un IMU muet n'est pas un
// robot à plat ; 10,0 V pendant deux secondes n'est pas 12,4 V ; un servo illisible n'est pas
// un servo à 0°.

#include "s1_reflexes/validite.hpp"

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

constexpr double kDemande = 0.30;
constexpr double kReduite = 0.10;

Limites limites() {
  Limites l;
  l.vitesse_reduite_m_s = kReduite;
  l.imu_perimee_s = 0.50;
  l.tension_perimee_s = 0.50;
  l.inclinaison_max_rad = 12.0 * 3.14159265358979 / 180.0;
  l.tension_min_v = 10.5;
  l.tension_basse_s = 2.0;
  return l;
}

Mesures tout_va_bien() {
  Mesures m;
  m.age_imu_s = 0.02;
  m.roulis_rad = 0.01;
  m.tangage_rad = -0.02;
  m.age_tension_s = 0.05;
  m.tension_v = 12.4;
  m.duree_tension_basse_s = 0.0;
  m.servo_deg = 90.0;
  return m;
}

constexpr double kPi = 3.14159265358979;

}  // namespace

int main() {
  const auto l = limites();

  // ── tout va bien ────────────────────────────────────────────────────────────────
  const auto ok = valider_mesures(tout_va_bien(), l, kDemande);
  check("mesures saines : vitesse demandee conservee", std::abs(ok.vitesse_max_m_s - kDemande) < 1e-12);
  check("mesures saines : aucune alerte", ok.alertes == kAucune);

  // ── IMU ─────────────────────────────────────────────────────────────────────────
  Mesures imu_muette = tout_va_bien();
  imu_muette.age_imu_s = 0.8;
  imu_muette.roulis_rad.reset();
  imu_muette.tangage_rad.reset();
  const auto muette = valider_mesures(imu_muette, l, kDemande);
  check("imu muette : vitesse reduite", std::abs(muette.vitesse_max_m_s - kReduite) < 1e-12);
  check("imu muette : alerte imu_absente", (muette.alertes & kImuAbsente) != 0u);

  Mesures imu_nan = tout_va_bien();
  imu_nan.roulis_rad = std::numeric_limits<double>::quiet_NaN();
  const auto aberrante = valider_mesures(imu_nan, l, kDemande);
  check("imu aberrante : vitesse reduite", std::abs(aberrante.vitesse_max_m_s - kReduite) < 1e-12);
  check("imu aberrante : alerte imu_aberante", (aberrante.alertes & kImuAberrante) != 0u);

  // « connue puis muette » : la valeur disparaît, on ne garde pas la dernière.
  Mesures disparue = tout_va_bien();
  disparue.roulis_rad.reset();
  const auto apres_disparition = valider_mesures(disparue, l, kDemande);
  check("roulis disparu : traite comme absent",
        (apres_disparition.alertes & kImuAbsente) != 0u &&
            apres_disparition.vitesse_max_m_s <= kReduite);

  // ── inclinaison ─────────────────────────────────────────────────────────────────
  Mesures incline = tout_va_bien();
  incline.roulis_rad = 20.0 * kPi / 180.0;
  const auto fort = valider_mesures(incline, l, kDemande);
  check("inclinaison 20 deg : arret", fort.vitesse_max_m_s == 0.0);
  check("inclinaison 20 deg : alerte inclinaison", (fort.alertes & kInclinaison) != 0u);
  check("inclinaison 20 deg : arret impose", fort.arret_impose);

  // Une rotation pure a une demande lineaire nulle : elle ne doit pas passer pour un arret.
  const auto rotation_seule = valider_mesures(tout_va_bien(), l, 0.0);
  check("rotation pure : pas d'arret impose", !rotation_seule.arret_impose);
  check("rotation pure : aucune alerte", rotation_seule.alertes == kAucune);

  Mesures presque = tout_va_bien();
  presque.roulis_rad = 11.0 * kPi / 180.0;
  check("inclinaison 11 deg : autorisee",
        std::abs(valider_mesures(presque, l, kDemande).vitesse_max_m_s - kDemande) < 1e-12);

  Mesures tangage_fort = tout_va_bien();
  tangage_fort.tangage_rad = -15.0 * kPi / 180.0;
  check("tangage hors limite : arret", valider_mesures(tangage_fort, l, kDemande).vitesse_max_m_s == 0.0);

  // L'arrêt l'emporte sur toute réduction : 0 reste 0 même si tout le reste est sain.
  Mesures tout_et_incline = tout_va_bien();
  tout_et_incline.roulis_rad = 30.0 * kPi / 180.0;
  tout_et_incline.age_imu_s = 5.0;
  check("arret prioritaire sur reduction", valider_mesures(tout_et_incline, l, kDemande).vitesse_max_m_s == 0.0);

  // ── tension ────────────────────────────────────────────────────────────────────
  Mesures basse_breve = tout_va_bien();
  basse_breve.tension_v = 10.0;
  basse_breve.duree_tension_basse_s = 1.0;  // sous le seuil depuis 1 s : pas encore 2 s
  const auto breve = valider_mesures(basse_breve, l, kDemande);
  check("tension basse depuis 1 s : pas encore de reduction",
        std::abs(breve.vitesse_max_m_s - kDemande) < 1e-12);
  check("tension basse depuis 1 s : pas encore d'alerte", (breve.alertes & kTensionBasse) == 0u);

  Mesures basse_longue = basse_breve;
  basse_longue.duree_tension_basse_s = 2.1;
  const auto longue = valider_mesures(basse_longue, l, kDemande);
  check("tension basse depuis 2,1 s : vitesse reduite a 0,10 m/s",
        std::abs(longue.vitesse_max_m_s - kReduite) < 1e-12);
  check("tension basse depuis 2,1 s : alerte tension_basse", (longue.alertes & kTensionBasse) != 0u);

  Mesures tension_muette = tout_va_bien();
  tension_muette.tension_v.reset();
  tension_muette.age_tension_s = 3.0;
  const auto sans_tension = valider_mesures(tension_muette, l, kDemande);
  check("tension absente : vitesse reduite (l'inconnu n'autorise pas)",
        std::abs(sans_tension.vitesse_max_m_s - kReduite) < 1e-12);
  check("tension absente : alerte tension_inconnue", (sans_tension.alertes & kTensionInconnue) != 0u);

  // Une demande déjà plus lente que le plafond reste la demande : on ne l'accélère pas.
  check("une demande plus lente que le plafond n'est pas relevee",
        std::abs(valider_mesures(basse_longue, l, 0.05).vitesse_max_m_s - 0.05) < 1e-12);

  // ── servo ──────────────────────────────────────────────────────────────────────
  Mesures servo_muet = tout_va_bien();
  servo_muet.servo_deg.reset();
  const auto sans_servo = valider_mesures(servo_muet, l, kDemande);
  check("servo illisible : alerte, pas de zero invente", (sans_servo.alertes & kServoInconnu) != 0u);
  check("servo illisible : la vitesse n'est pas inventee non plus",
        std::abs(sans_servo.vitesse_max_m_s - kDemande) < 1e-12);

  // ── cumul ──────────────────────────────────────────────────────────────────────
  Mesures cumul = basse_longue;
  cumul.age_imu_s = 1.0;
  cumul.roulis_rad.reset();
  const auto plusieurs = valider_mesures(cumul, l, kDemande);
  check("deux causes : plafond le plus restrictif",
        std::abs(plusieurs.vitesse_max_m_s - kReduite) < 1e-12);
  check("deux causes : deux alertes",
        (plusieurs.alertes & kTensionBasse) != 0u && (plusieurs.alertes & kImuAbsente) != 0u);

  // ── entrées impossibles ────────────────────────────────────────────────────────
  check("vitesse demandee non finie : arret",
        valider_mesures(tout_va_bien(), l, std::numeric_limits<double>::quiet_NaN())
                .vitesse_max_m_s == 0.0);
  check("vitesse demandee infinie : arret",
        valider_mesures(tout_va_bien(), l, std::numeric_limits<double>::infinity())
                .vitesse_max_m_s == 0.0);

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
