#pragma once
// Dérogation de sécurité : lever les gardes du réflexe, par décision explicite et tracée.
//
// Une sécurité qu'on ne peut pas lever n'est pas une sécurité, c'est une panne : sur le banc,
// le cône frontal bloque un robot posé sur cales, et l'opérateur n'a aucun moyen de dire « je
// sais ce que je fais, laisse passer ». Ce fichier fournit ce moyen sans le rendre silencieux.
//
// Trois limites, tenues par construction et vérifiées par les tests :
//   1. une dérogation a un motif obligatoire (>= 8 caractères) : on ne lève pas une garde "pour
//      voir" ;
//   2. elle expire toute seule (120 s par défaut) : on ne peut pas oublier de la retirer ;
//   3. elle ne touche jamais l'arrêt d'urgence ni le permis d'armement. Couper la dérogation ne
//      rend pas le robot autonome, et un arrêt d'urgence actif reste actif.
//
// Le texte est du JSON minimal, parsé sans dépendance : quatre champs, aucun imbriquement.

#include <cmath>
#include <cstdlib>
#include <optional>
#include <string>
#include <string_view>

namespace s1_reflexes {

// Au-delà, ce n'est plus une dérogation mais un fonctionnement dégradé permanent.
constexpr double kDerogationMaxS = 120.0;
// Un motif plus court n'explique rien.
constexpr std::size_t kMotifMin = 8;

struct DemandeDerogation {
  bool actif{false};
  std::string motif;
  std::string emetteur;
  double duree_s{0.0};
};

enum class EtatDerogation { absente, active, expiree, refusee };

struct Derogation {
  EtatDerogation etat{EtatDerogation::absente};
  double accordee_s{0.0};
  double echeance_s{0.0};
  std::string motif;
  std::string emetteur;
  std::string refus;        // motif du refus ; vide quand la demande est accordée
  unsigned activations{0};  // nombre de dérogations accordées depuis le démarrage
};

namespace detail {

inline void sauter_blancs(std::string_view s, std::size_t& i) {
  while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\n' || s[i] == '\r')) ++i;
}

// Position du ':' qui suit "cle" dans l'objet, ou npos.
inline std::size_t position_valeur(std::string_view json, std::string_view cle) {
  const std::string aiguille = "\"" + std::string(cle) + "\"";
  const auto p = json.find(aiguille);
  if (p == std::string_view::npos) return std::string_view::npos;
  auto i = p + aiguille.size();
  sauter_blancs(json, i);
  if (i >= json.size() || json[i] != ':') return std::string_view::npos;
  ++i;
  sauter_blancs(json, i);
  return i;
}

}  // namespace detail

inline std::optional<std::string> champ_texte(std::string_view json, std::string_view cle) {
  auto i = detail::position_valeur(json, cle);
  if (i == std::string_view::npos || i >= json.size() || json[i] != '"') return std::nullopt;
  const auto fin = json.find('"', i + 1);
  if (fin == std::string_view::npos) return std::nullopt;
  return std::string(json.substr(i + 1, fin - i - 1));
}

inline std::optional<bool> champ_bool(std::string_view json, std::string_view cle) {
  auto i = detail::position_valeur(json, cle);
  if (i == std::string_view::npos) return std::nullopt;
  if (json.compare(i, 4, "true") == 0) return true;
  if (json.compare(i, 5, "false") == 0) return false;
  return std::nullopt;
}

inline std::optional<double> champ_nombre(std::string_view json, std::string_view cle) {
  auto i = detail::position_valeur(json, cle);
  if (i == std::string_view::npos || i >= json.size()) return std::nullopt;
  const std::string reste(json.substr(i));
  char* fin = nullptr;
  const double v = std::strtod(reste.c_str(), &fin);
  if (fin == reste.c_str()) return std::nullopt;
  return v;
}

// Sans le champ « actif », on ne devine pas : la demande est illisible.
inline std::optional<DemandeDerogation> lire_derogation(std::string_view json) {
  const auto actif = champ_bool(json, "actif");
  if (!actif) return std::nullopt;
  DemandeDerogation d;
  d.actif = *actif;
  d.motif = champ_texte(json, "motif").value_or("");
  d.emetteur = champ_texte(json, "emetteur").value_or("inconnu");
  d.duree_s = champ_nombre(json, "duree_s").value_or(0.0);
  return d;
}

// Vrai si la demande est admissible ; sinon *pourquoi dit ce qui manque.
inline bool derogation_valide(const DemandeDerogation& d, std::string* pourquoi) {
  auto refuser = [pourquoi](const char* m) {
    if (pourquoi) *pourquoi = m;
    return false;
  };
  if (d.motif.size() < kMotifMin) return refuser("motif absent ou trop court (8 caracteres minimum)");
  if (!std::isfinite(d.duree_s) || d.duree_s <= 0.0) return refuser("duree absente ou nulle");
  if (d.duree_s > kDerogationMaxS) return refuser("duree au-dela du plafond de 120 s");
  return true;
}

// Registre d'une dérogation unique : la dernière demande valide fait foi, l'expiration est
// constatée à la lecture (aucune horloge interne, donc testable avec des instants choisis).
class RegistreDerogations {
 public:
  EtatDerogation accorder(const DemandeDerogation& d, double maintenant) {
    if (!std::isfinite(maintenant)) return refuser(d, "instant de demande non fini");
    if (!d.actif) {
      lever("levee demandee");
      return d_.etat;
    }
    std::string pourquoi;
    if (!derogation_valide(d, &pourquoi)) return refuser(d, pourquoi);
    d_.etat = EtatDerogation::active;
    d_.accordee_s = d.duree_s;
    d_.echeance_s = maintenant + d.duree_s;
    d_.motif = d.motif;
    d_.emetteur = d.emetteur;
    d_.refus.clear();
    ++d_.activations;
    return d_.etat;
  }

  // Lever n'oublie pas l'historique : le compteur d'activations reste, le motif de levée est
  // publié par l'appelant.
  void lever(const std::string& motif) {
    if (d_.etat == EtatDerogation::active) {
      d_.etat = EtatDerogation::absente;
      d_.echeance_s = 0.0;
    }
    d_.refus = motif;
  }

  // Trace une demande illisible sans toucher à une dérogation déjà accordée : une trame
  // malformée n'est pas un ordre de levée.
  void signaler_refus(const std::string& pourquoi) { d_.refus = pourquoi; }

  // Constat d'expiration sans effet de bord extérieur : l'appelant voit le changement.
  EtatDerogation etat(double maintenant) {
    if (d_.etat == EtatDerogation::active && std::isfinite(maintenant) &&
        maintenant >= d_.echeance_s) {
      d_.etat = EtatDerogation::expiree;
      d_.echeance_s = 0.0;
    }
    return d_.etat;
  }

  bool active(double maintenant) { return etat(maintenant) == EtatDerogation::active; }

  double reste_s(double maintenant) const {
    if (d_.etat != EtatDerogation::active || !std::isfinite(maintenant)) return 0.0;
    return std::max(0.0, d_.echeance_s - maintenant);
  }

  const Derogation& courante() const { return d_; }

 private:
  EtatDerogation refuser(const DemandeDerogation& d, const std::string& pourquoi) {
    d_.refus = pourquoi;
    // Un refus n'annule pas une dérogation déjà accordée : celle-ci garde son échéance.
    if (d_.etat != EtatDerogation::active) {
      d_.etat = EtatDerogation::refusee;
      d_.motif = d.motif;
      d_.emetteur = d.emetteur;
    }
    return d_.etat;
  }

  Derogation d_{};
};

}  // namespace s1_reflexes
