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

// Dérogation de sécurité : ce que le registre accepte, refuse, laisse expirer et ne touche
// jamais.
//
// Ce que ces tests protègent : la dérogation doit être utilisable en dix secondes quand on est
// devant le robot, et impossible à laisser traîner. Un motif vide, une durée absurde, une
// demande sans champ « actif » sont refusés ; une dérogation active expire à l'instant prévu ;
// un refus n'annule pas une dérogation déjà accordée ; et l'arrêt d'urgence reste prioritaire.

#include "s1_reflexes/derogation.hpp"
#include "s1_reflexes/autorisation.hpp"

#include <cstdlib>
#include <iostream>
#include <string>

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

DemandeDerogation demande(const std::string& motif, double duree, const std::string& qui = "omar") {
  DemandeDerogation d;
  d.actif = true;
  d.motif = motif;
  d.emetteur = qui;
  d.duree_s = duree;
  return d;
}

}  // namespace

int main() {
  // ── lecture du message ──────────────────────────────────────────────────────────
  const auto complete = lire_derogation(
      R"({"actif": true, "motif": "calibration sur cales", "emetteur": "omar", "duree_s": 90})");
  check("json complet : lu", complete.has_value());
  check("json complet : actif", complete && complete->actif);
  check("json complet : motif", complete && complete->motif == "calibration sur cales");
  check("json complet : emetteur", complete && complete->emetteur == "omar");
  check("json complet : duree", complete && complete->duree_s == 90.0);

  const auto sans_actif = lire_derogation(R"({"motif": "calibration sur cales"})");
  check("json sans actif : illisible, on ne devine pas", !sans_actif.has_value());

  const auto sans_motif = lire_derogation(R"({"actif": true, "duree_s": 30})");
  check("json sans motif : lu mais motif vide", sans_motif && sans_motif->motif.empty());

  const auto texte_nombre = lire_derogation(R"({"actif": true, "motif": "essai", "duree_s": "30"})");
  check("duree en texte : traitee comme absente",
        texte_nombre && texte_nombre->duree_s == 0.0);

  check("json vide : illisible", !lire_derogation("").has_value());
  check("json malforme : illisible", !lire_derogation("{actif true").has_value());

  // ── admissibilité ──────────────────────────────────────────────────────────────
  std::string pourquoi;
  check("motif de 8 caracteres : accepte", derogation_valide(demande("12345678", 30.0), &pourquoi));
  check("motif de 7 caracteres : refuse", !derogation_valide(demande("1234567", 30.0), &pourquoi));
  check("motif vide : refuse avec explication",
        !derogation_valide(demande("", 30.0), &pourquoi) && !pourquoi.empty());
  check("duree nulle : refusee", !derogation_valide(demande("calibration", 0.0), &pourquoi));
  check("duree negative : refusee", !derogation_valide(demande("calibration", -1.0), &pourquoi));
  check("duree sous le plafond : acceptee",
        derogation_valide(demande("calibration", kDerogationMaxS), &pourquoi));
  check("duree au-dela du plafond : refusee",
        !derogation_valide(demande("calibration", kDerogationMaxS + 1.0), &pourquoi));

  // ── cycle de vie ───────────────────────────────────────────────────────────────
  RegistreDerogations r;
  check("au repos : absente", r.etat(0.0) == EtatDerogation::absente);
  check("au repos : inactive", !r.active(0.0));

  check("demande valide : accordee", r.accorder(demande("calibration sur cales", 30.0), 100.0) ==
                                        EtatDerogation::active);
  check("demande valide : active immediatement", r.active(100.0));
  check("demande valide : reste 30 s", std::abs(r.reste_s(100.0) - 30.0) < 1e-9);
  check("demande valide : une activation comptee", r.courante().activations == 1);
  check("demande valide : motif conserve", r.courante().motif == "calibration sur cales");
  check("demande valide : echeance = instant + duree",
        std::abs(r.courante().echeance_s - 130.0) < 1e-9);

  check("a mi-parcours : encore active", r.active(129.9));
  check("a l'echeance : expiree", r.etat(130.0) == EtatDerogation::expiree);
  check("apres l'echeance : inactive", !r.active(130.1));
  check("apres l'echeance : reste nul", r.reste_s(130.1) == 0.0);
  check("expiration : pas de reactivation par une lecture tardive",
        r.etat(500.0) == EtatDerogation::expiree);

  // Un refus pendant une dérogation active ne coupe pas cette dérogation.
  RegistreDerogations r2;
  r2.accorder(demande("calibration sur cales", 60.0), 10.0);
  r2.accorder(demande("court", 60.0), 11.0);  // motif trop court
  check("refus pendant une derogation active : la derogation tient",
        r2.etat(12.0) == EtatDerogation::active);
  check("refus pendant une derogation active : motif de refus conserve",
        !r2.courante().refus.empty());
  check("refus pendant une derogation active : une seule activation",
        r2.courante().activations == 1);

  // Une nouvelle demande valide remplace et réarme le délai, sans prolonger silencieusement.
  r2.accorder(demande("poursuite de la calibration", 30.0), 40.0);
  check("nouvelle demande : echeance rearmee", std::abs(r2.courante().echeance_s - 70.0) < 1e-9);
  check("nouvelle demande : deuxieme activation comptee", r2.courante().activations == 2);

  // Levée explicite.
  RegistreDerogations r3;
  r3.accorder(demande("calibration sur cales", 60.0), 5.0);
  DemandeDerogation stop;
  stop.actif = false;
  r3.accorder(stop, 6.0);
  check("actif=false : levee immediate", !r3.active(6.0));
  check("actif=false : etat absent", r3.etat(6.0) == EtatDerogation::absente);
  check("levee : compteur d'activations conserve", r3.courante().activations == 1);

  // Une demande refusée sur un registre vierge laisse une trace lisible.
  RegistreDerogations r4;
  r4.accorder(demande("", 30.0), 0.0);
  check("refus sur registre vierge : etat refusee",
        r4.etat(0.0) == EtatDerogation::refusee);
  check("refus sur registre vierge : inactive", !r4.active(0.0));
  check("refus sur registre vierge : raison publiee", !r4.courante().refus.empty());

  // Instant non fini : jamais une dérogation accordée par accident.
  RegistreDerogations r5;
  r5.accorder(demande("calibration sur cales", 30.0), std::nan(""));
  check("instant non fini : pas de derogation", !r5.active(0.0));

  // ── interaction avec l'armement et l'arrêt d'urgence ────────────────────────────
  // Une dérogation assume le mode ; elle n'assume jamais un arrêt d'urgence enfoncé.
  Autorisation a;
  check("sans permis recu : aucune consigne", !a.permet(Source::skill, 10.0, 0.25));
  check("sans arret d'urgence : arret materiel faux", !a.arret_materiel());

  a.observer(ModePermis::autonome, 10.0, 0.25);
  check("permis autonome recu : consigne acceptee", a.permet(Source::skill, 10.0, 0.25));

  a.signal_estop(true);
  check("arret d'urgence : arret materiel vrai", a.arret_materiel());
  a.observer(ModePermis::autonome, 11.0, 0.25);
  check("arret d'urgence : permet() refuse malgre un permis autonome",
        !a.permet(Source::skill, 11.0, 0.25));

  // Relâchement puis réarmement : le zéro n'est pas une reprise.
  a.signal_estop(false);
  check("arret relache : permet() refuse toujours avant rearmement",
        !a.permet(Source::skill, 12.0, 0.25));
  a.observer(ModePermis::bloque, 13.0, 0.25);
  a.observer(ModePermis::autonome, 14.0, 0.25);
  check("rearmement explicite : consigne acceptee a nouveau", a.permet(Source::skill, 14.0, 0.25));
  check("rearmement explicite : arret materiel faux", !a.arret_materiel());

  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
