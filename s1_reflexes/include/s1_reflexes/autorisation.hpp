#pragma once
#include <cmath>
#include <string_view>
#include "s1_reflexes/commands.hpp"

namespace s1_reflexes {
// Transition SIM: l'ancien arbitre reste propriétaire du cycle de vie. Le
// réflexe ne déduit jamais l'armement de la seule présence d'une vitesse.
// Aucun mécanisme d'authentification réseau n'est fourni par ce contrat interne.
enum class ModePermis { bloque, manuel, autonome, autonome_teleop };
inline ModePermis lire_permis(std::string_view s) {
  if (s == "manual") return ModePermis::manuel;
  if (s == "autonomous") return ModePermis::autonome;
  if (s == "autonomous_teleop") return ModePermis::autonome_teleop;
  return ModePermis::bloque;
}
class Autorisation {
 public:
  // Vrai si les anciennes consignes doivent être oubliées.
  bool signal_estop(bool actif) {
    hardware_ = actif;
    if (actif) {
      verrou_ = true;
      blocage_observe_ = false;
      mode_ = ModePermis::bloque;
      return true;
    }
    return false; // false n'est JAMAIS un ordre de reprise
  }
  bool observer(ModePermis mode, double maintenant, double max_age) {
    const bool ancien_frais = frais(maintenant, max_age);
    const auto ancien = mode_;
    if (!std::isfinite(maintenant)) { mode_ = ModePermis::bloque; return true; }
    if (mode == ModePermis::bloque) {
      blocage_observe_ = true;
      mode_ = ModePermis::bloque;
    } else if (!hardware_ && (!verrou_ || blocage_observe_)) {
      // L'arbitre n'émet un permis qu'une fois son verrou relâché et réarmé.
      verrou_ = false;
      mode_ = mode;
    } else {
      mode_ = ModePermis::bloque;
    }
    dernier_ = maintenant;
    return !ancien_frais || ancien != mode_ || mode_ == ModePermis::bloque;
  }
  bool frais(double maintenant, double max_age) const {
    const double age = maintenant - dernier_;
    return std::isfinite(age) && std::isfinite(max_age) && max_age > 0 &&
           age >= 0 && age <= max_age && dernier_ >= 0;
  }
  bool permet(Source src, double maintenant, double max_age) const {
    if (hardware_ || verrou_ || !frais(maintenant, max_age)) return false;
    if (src == Source::manette) {
      return mode_ == ModePermis::manuel || mode_ == ModePermis::autonome_teleop;
    }
    return mode_ == ModePermis::autonome || mode_ == ModePermis::autonome_teleop;
  }
  // Arrêt d'urgence matériel : le seul verrou qu'une dérogation ne lève jamais. Le mode et
  // l'armement sont des décisions d'opérateur, qu'une dérogation peut assumer ; un bouton
  // d'arrêt enfoncé est un fait physique, pas une décision.
  bool arret_materiel() const { return hardware_; }
 private:
  ModePermis mode_{ModePermis::bloque};
  double dernier_{-1};
  bool hardware_{false}, verrou_{false}, blocage_observe_{false};
};
}  // namespace s1_reflexes
