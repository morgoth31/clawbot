"""P5-08 — la prise est-elle confirmée ? Mesure de l'angle du servo 6, trois instants.

On relève l'angle du servo 6 (dernier des six, celui de la pince) :

1. **après la fermeture** — les mors viennent de se refermer ;
2. **après la levée** — le bras a monté, la balle est censée suivre ;
3. **2 s plus tard** — le stabilisé, celui qui dit si la prise tient.

Deux séries : dix essais **avec balle**, dix essais **à vide** (mêmes mouvements, aucune balle
créée). Les valeurs sont données telles quelles : aucun seuil n'est proposé ici.

Aucune valeur n'est déduite de la consigne : on lit `/arm/servo_angles`, la mesure du bus.
"""
import importlib.util
import json
import sys
import time
from pathlib import Path

import rclpy
import yaml
from rclpy.qos import qos_profile_sensor_data
from std_msgs.msg import Int32MultiArray

from clawbot_executive.saisie import prise_confirmee

CHEMIN = "/ws/clawbot_sim/scripts/scenario_pince.py"
CONFIG_SAISIE = Path("/ws/clawbot_sim/config/saisie_sim.yaml")


def _config_saisie() -> tuple[float, float]:
    cfg = yaml.safe_load(CONFIG_SAISIE.read_text(encoding="utf-8"))
    return float(cfg["seuil_prise_servo6_deg"]), float(cfg["age_max_angle_s"])


def _charger():
    spec = importlib.util.spec_from_file_location("scenario_pince", CHEMIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sc = _charger()


class Mesure(sc.Saisie):
    """La même saisie, avec lecture du servo 6 aux trois instants qui comptent."""

    def __init__(self):
        super().__init__()
        self.angles = None
        self.instant_angles = 0.0
        self.create_subscription(Int32MultiArray, "/arm/servo_angles",
                                 self._sur_angles, qos_profile_sensor_data)

    def _sur_angles(self, m):
        self.angles = list(m.data)
        self.instant_angles = time.monotonic()

    def servo6(self, attente_s=1.0):
        """Angle mesuré du servo 6, après avoir laissé tourner le nœud.

        Une valeur n'est rendue que si elle a moins de 1,5 s : un angle périmé ne doit pas
        passer pour la mesure de l'instant demandé.
        """
        self.attendre(lambda: False, attente_s)
        if not self.angles or time.monotonic() - self.instant_angles > 1.5:
            return None
        return self.angles[-1]

    def essai_mesure(self, balle: bool, x: float, y: float, nom: str = "balle") -> dict:
        etapes = {"degagement": self.vers(sc.TRANSPORT)}
        if etapes["degagement"]["code"] != 0:
            return {"tenu": False, "motif": "degagement", "etapes": etapes}
        if balle:
            sc.creer_balle(nom, x, y)
        robot, avant = sc.pose(sc.ROBOT), (self.attendre_immobile(nom) if balle else None)
        if balle and (robot is None or avant is None):
            return {"tenu": False, "motif": "balle absente ou qui roule"}
        if robot is None:
            return {"tenu": None, "motif": "pose du robot illisible"}
        # À vide, on vise l'endroit où la balle serait posée, en repère MONDE comme `avant[0]` :
        # 0,064 m était la hauteur dans `base_link`, donc un point sous la table.
        vise = avant[0] if avant else (x, y, sc.TABLE_Z_M + sc.DIAMETRE_M / 2)
        cible = sc.dans_la_base(vise, *robot)
        plan, motif = sc.planifier(cible, sc.DIAMETRE_M, sc.TABLE_Z_M - sc.BASE_Z_M)
        if plan is None:
            return {"tenu": False, "motif": motif}

        suite = (("ouverture", lambda: self.serrer(plan.pince_ouverte)),
                 ("approche", lambda: self.vers(plan.approche)),
                 ("descente", lambda: self.vers(plan.saisie)),
                 ("fermeture", lambda: self.serrer(plan.pince_serree)),
                 ("levee", lambda: self.vers(plan.levee)))
        mesures = {}
        # `etape`, pas `nom` : `nom` est celui de la balle, relu après la levée. Écrasé par
        # « levee », il donnait une pose vide et « 0 balle tenue sur 10 » (2027-01-02, 11 h 03).
        for etape, action in suite:
            etapes[etape] = action()
            if etapes[etape]["code"] != 0:
                return {"balle": balle, "tenu": False, "motif": etape, "etapes": etapes}
            if etape == "fermeture":
                mesures["apres_fermeture"] = self.servo6(0.5)
            if etape == "levee":
                mesures["apres_levee"] = self.servo6(0.5)
        mesures["deux_secondes_apres"] = self.servo6(2.0)

        leve = sc.pose(nom) if balle else None
        tenu = None
        if balle:
            self.attendre(lambda: False, 0.5)
            apres = sc.pose(nom)
            if leve is None or apres is None:
                # Une pose illisible n'est pas une balle perdue.
                return {"balle": True, "tenu": None, "motif": "pose de la balle illisible",
                        "servo6": mesures}
            tenu = sc.tenue(avant[0][2], leve[0][2], apres[0][2])
        self.serrer(sc.GRIP_LARGE)
        seuil, age_max = _config_saisie()
        verdict = prise_confirmee(mesures.get("deux_secondes_apres"), seuil,
                                  age_s=0.0, age_max_s=age_max)
        return {"balle": balle, "tenu": tenu, "servo6": mesures,
                "verdict_prise": verdict,
                "fermeture_texte": etapes["fermeture"].get("texte", "")}


def main():
    dossier = sys.argv[1]
    rclpy.init()
    n = Mesure()
    resultat = {"avec_balle": [], "a_vide": []}
    try:
        for client, nom in ((n.bras, "arm_controller"), (n.pince, "grip_controller")):
            if not client.wait_for_server(timeout_sec=60.0):
                print(f"action {nom} absente", file=sys.stderr)
                return 1
        for numero, (x, y) in enumerate(sc.POSITIONS, 1):
            # Un nom NEUF par essai, puis retrait : deux modeles "balle" laissent le lecteur
            # de pose sur l'ancienne, tombee au sol et qui roule (cause des 9 essais sans
            # mesure du 2027-01-02, 04 h 06).
            nom = f"balle_{numero}"
            print(f"balle {numero}/10 ({nom})", flush=True)
            resultat["avec_balle"].append(n.essai_mesure(True, x, y, nom))
            sc.retirer(nom)
        for numero, (x, y) in enumerate(sc.POSITIONS, 1):
            print(f"a vide {numero}/10", flush=True)
            resultat["a_vide"].append(n.essai_mesure(False, x, y, f"vide_{numero}"))
    finally:
        with open(f"{dossier}/p508.json", "w", encoding="utf-8") as f:
            json.dump(resultat, f, indent=1, ensure_ascii=False)
        _resume(resultat)
        n.destroy_node()
        rclpy.try_shutdown()
    return 0


def _resume(resultat):
    for nom, essais in resultat.items():
        valeurs = [e.get("servo6", {}) for e in essais]
        for cle in ("apres_fermeture", "apres_levee", "deux_secondes_apres"):
            serie = [v.get(cle) for v in valeurs]
            print(f"{nom} {cle}: {serie}")
        perdus = [i + 1 for i, e in enumerate(essais) if e.get("tenu") is False]
        verdicts = [e.get("verdict_prise", "inconnu") for e in essais]
        print(f"{nom} tenus: {sum(1 for e in essais if e.get('tenu'))}/{len(essais)}"
              f" | perdus: {perdus} | verdicts: {verdicts}")


if __name__ == "__main__":
    sys.exit(main())
