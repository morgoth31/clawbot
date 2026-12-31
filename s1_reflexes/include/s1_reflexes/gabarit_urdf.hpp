#pragma once

// Dimensions de la carrosserie du X3 Plus, telles que la description commune les déclare.
//
// RÈGLE (AGENTS.md) : une dimension du robot vient de l'URDF, elle n'est jamais recopiée à la
// main. Ces quatre valeurs sont VÉRIFIÉES par `test/test_gabarit_urdf.py`, qui relit
// `urdf/clawbot.urdf.xacro` : si la boîte du châssis, les roues ou la pose du LiDAR changent
// dans la description, le test échoue. Elles ne servent que de repli quand le lancement ne
// les fournit pas ; sur le robot comme en simulation, les paramètres ROS font foi.
//
// Dérivation, dans le repère de `base_footprint` (z ignoré, on ne juge que le plan) :
//
//   châssis   `boite taille="0.2999 0.2406 0.0792" centre="-0.0047 0 -0.0392"`
//             → x de −0,1547 à +0,1452, y de −0,1203 à +0,1203
//   roues     Mecanum aux quatre coins, centres à x = ±0,1100 et y = ±0,1267, rayon 0,0420
//             → le bord avant d'une roue atteint 0,1100 + 0,0420 = 0,1520 ; c'est lui qui
//               dépasse le châssis de 7 mm, et c'est précisément la roue que la règle par
//               secteurs ne voyait pas (« avant, devant une roue » : contact).
//   LiDAR     `laser_joint` origine x = 0,10478
//
// D'où l'enveloppe retenue : avant 0,1522 m (roue), arrière −0,1547 m (châssis), flanc
// 0,1267 m (roue), LiDAR à 0,10478 m devant le centre.

namespace s1_reflexes {
namespace gabarit_urdf {

constexpr double kAvantM = 0.15220;
constexpr double kArriereM = -0.15470;
constexpr double kDemiLargeurM = 0.12670;
constexpr double kOffsetLidarM = 0.10478;

}  // namespace gabarit_urdf
}  // namespace s1_reflexes
