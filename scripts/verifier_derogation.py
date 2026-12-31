#!/usr/bin/env python3
"""Vérifie la dérogation de sécurité de bout en bout, dans le simulateur.

Le réflexe ne transmet une consigne que si le permis d'armement est frais : l'essai arme donc
l'arbitre en mode manuel et maintient l'homme-mort, puis publie la consigne sur `/cmd_vel/teleop`.
La garde bloquante choisie est celle de la tension : on publie 9,0 V sur `/voltage`, sous le
seuil de 10,5 V du réflexe, ce qui impose l'arrêt (`invalid_input`, vitesse nulle). C'est une
garde mesurable, reproductible, et sans effet mécanique — l'arbitre coupe lui aussi la base à
cette tension.

Phases vérifiées sur `/s1/reflex/decision` et `/safety/derogation_state` :
  1. tension fausse + consigne : le réflexe refuse, vitesse nulle ;
  2. dérogation accordée : la même consigne passe, `derogation: true` ;
  3. dérogation levée : la vitesse retombe à zéro ;
  4. dérogation à échéance courte : elle expire seule ;
  5. motif trop court : refusée, l'état publie la raison.

Usage : python3 scripts/verifier_derogation.py [--consigne 0.10] [--duree-courte 3]
Provenance : conteneur v8, ROS_DOMAIN_ID=78, IGN_PARTITION=essai78.
"""

import argparse
import json
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from std_msgs.msg import Bool, Float32, String
from std_srvs.srv import Trigger

CADENCE_S = 0.05          # 20 Hz : le permis du réflexe expire à 0,25 s
TENSION_FAUSSE_V = 9.0
TENSION_MIN_V = 10.5


class VerifDerogation(Node):
    def __init__(self):
        super().__init__("verif_derogation")
        self.pub_consigne = self.create_publisher(Twist, "/cmd_vel/teleop", 10)
        self.pub_deadman = self.create_publisher(Bool, "/teleop/deadman", 10)
        self.pub_tension = self.create_publisher(Float32, "/voltage", 10)
        self.pub_derogation = self.create_publisher(String, "/safety/derogation", 10)
        # L'arrêt d'urgence est latché côté réflexe : même durabilité, sinon l'abonné refuse
        # l'appairage et le test ne prouverait rien.
        self.pub_estop = self.create_publisher(
            Bool, "/safety/estop", rclpy.qos.QoSProfile(depth=1, reliability=1, durability=1))
        self.decision = None
        self.etat = None
        self.create_subscription(String, "/s1/reflex/decision", self._sur_decision, 10)
        self.create_subscription(String, "/safety/derogation_state", self._sur_etat, 10)

    def _sur_decision(self, m):
        try:
            self.decision = json.loads(m.data)
        except json.JSONDecodeError:
            pass

    def _sur_etat(self, m):
        try:
            self.etat = json.loads(m.data)
        except json.JSONDecodeError:
            pass

    def appel(self, nom, attente=10.0):
        client = self.create_client(Trigger, nom)
        if not client.wait_for_service(timeout_sec=attente):
            return None
        futur = client.call_async(Trigger.Request())
        fin = time.time() + attente
        while time.time() < fin and not futur.done():
            rclpy.spin_once(self, timeout_sec=0.05)
        return futur.result().message if futur.done() else None

    def tourne(self, duree, vx=None, tension=None):
        """Fait tourner le nœud en maintenant homme-mort, consigne et tension fausse.

        La tension fausse est publiée à 100 Hz : les capteurs factices du simulateur publient
        aussi sur /voltage, et à cadence égale le dernier arrivé gagne — donc la mesure. À
        100 Hz, la valeur d'essai est celle qu'atteint le réflexe dans son cycle de 20 ms.
        """
        fin = time.time() + duree
        prochain = 0.0
        while time.time() < fin:
            maintenant = time.time()
            self.pub_deadman.publish(Bool(data=True))
            if tension is not None:
                self.pub_tension.publish(Float32(data=tension))
            if vx is not None and maintenant >= prochain:
                m = Twist()
                m.linear.x = vx
                self.pub_consigne.publish(m)
                prochain = maintenant + 0.05
            rclpy.spin_once(self, timeout_sec=0.01)
        return self.decision

    def estop(self, actif):
        """Publie l'arrêt d'urgence matériel, latché comme l'attend le réflexe."""
        for _ in range(5):
            self.pub_estop.publish(Bool(data=actif))
            self.tourne(0.1)

    def derogation(self, actif, motif="verification de la derogation", duree_s=30.0):
        m = String()
        m.data = json.dumps({"actif": actif, "motif": motif,
                             "emetteur": "hermes", "duree_s": duree_s})
        for _ in range(5):
            self.pub_derogation.publish(m)
            self.tourne(0.1, tension=TENSION_FAUSSE_V)
        self.tourne(0.6, tension=TENSION_FAUSSE_V)
        return self.etat, self.decision


def main(argv=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--consigne", type=float, default=0.10)
    analyseur.add_argument("--duree-courte", type=float, default=3.0)
    args = analyseur.parse_args(argv)

    rclpy.init()
    n = VerifDerogation()
    resultats = []
    try:
        n.tourne(2.0)
        print(f"pbit      : {n.appel('/safety/complete_pbit')}")
        print(f"armement  : {n.appel('/safety/arm_manual')}")
        n.tourne(1.0)
        if n.decision is None:
            print("ECHEC : aucune décision reçue sur /s1/reflex/decision")
            return 1

        # Phase 1 : garde de tension, le réflexe refuse.
        d1 = n.tourne(1.5, vx=args.consigne, tension=TENSION_FAUSSE_V)
        refus = d1.get("vx") == 0.0 and d1.get("status") != "allowed"
        resultats.append(("1. tension sous le seuil : refus", refus,
                          f"statut={d1.get('status')} vx={d1.get('vx')} "
                          f"alertes={d1.get('alertes')}"))

        # Phase 2 : dérogation accordée, la même consigne passe malgré la garde.
        n.derogation(True)
        etat = n.etat
        d2 = n.tourne(1.2, vx=args.consigne, tension=TENSION_FAUSSE_V)
        passe = (d2.get("derogation") is True and
                 abs((d2.get("vx") or 0.0) - args.consigne) < 1e-6)
        resultats.append(("2. derogation : consigne transmise malgre la garde", passe,
                          f"etat={etat.get('etat') if etat else None} "
                          f"vx={d2.get('vx')} statut={d2.get('status')} "
                          f"source={d2.get('source')} age={d2.get('age_consigne_s')} "
                          f"motif={d2.get('derogation_motif')}"))

        # Phase 3 : levée, la consigne retombe à zéro.
        n.derogation(False)
        d3 = n.tourne(0.8, vx=args.consigne, tension=TENSION_FAUSSE_V)
        retombe = d3.get("derogation") is False and d3.get("vx") == 0.0
        resultats.append(("3. derogation levee : vitesse nulle", retombe,
                          f"vx={d3.get('vx')} derogation={d3.get('derogation')}"))

        # Phase 4 : expiration automatique.
        n.derogation(True, duree_s=args.duree_courte)
        d4a = n.tourne(0.5, vx=args.consigne, tension=TENSION_FAUSSE_V)
        accordee = d4a.get("derogation") is True
        n.tourne(args.duree_courte + 1.5, vx=args.consigne, tension=TENSION_FAUSSE_V)
        d4b = n.tourne(0.6, vx=args.consigne, tension=TENSION_FAUSSE_V)
        expiree = d4b.get("derogation") is False and d4b.get("vx") == 0.0
        resultats.append(("4a. derogation courte : accordee", accordee,
                          f"vx={d4a.get('vx')} reste={d4a.get('derogation_reste_s')}"))
        resultats.append(("4b. apres echeance : expiree seule", expiree,
                          f"vx={d4b.get('vx')} derogation={d4b.get('derogation')} "
                          f"etat={n.etat.get('etat') if n.etat else None}"))

        # Phase 5 : une demande sans motif exploitable ne lève rien.
        m = String()
        m.data = json.dumps({"actif": True, "motif": "court", "duree_s": 30})
        for _ in range(3):
            n.pub_derogation.publish(m)
            n.tourne(0.1, tension=TENSION_FAUSSE_V)
        n.tourne(0.5, vx=args.consigne, tension=TENSION_FAUSSE_V)
        d5 = n.tourne(0.6, vx=args.consigne, tension=TENSION_FAUSSE_V)
        resultats.append(("5. motif trop court : refusee", d5.get("derogation") is False,
                          f"etat={n.etat.get('etat') if n.etat else None} "
                          f"refus={n.etat.get('refus') if n.etat else None}"))

        # Phase 6 : la dérogation ne lève jamais l'arrêt d'urgence matériel.
        n.derogation(True, motif="essai sous arret d'urgence")
        d6a = n.tourne(0.8, vx=args.consigne, tension=TENSION_FAUSSE_V)
        avant_estop = d6a.get("vx") == args.consigne
        n.estop(True)
        d6b = n.tourne(1.2, vx=args.consigne, tension=TENSION_FAUSSE_V)
        refuse = d6b.get("vx") == 0.0
        n.estop(False)
        n.tourne(0.5, tension=TENSION_FAUSSE_V)
        resultats.append(("6a. derogation active : consigne transmise", avant_estop,
                          f"vx={d6a.get('vx')}"))
        resultats.append(("6b. arret d'urgence : la derogation ne le leve pas", refuse,
                          f"vx={d6b.get('vx')} derogation={d6b.get('derogation')}"))

        print()
        for nom, ok, detail in resultats:
            print(f"{'OK  ' if ok else 'ECHEC'} {nom} ({detail})")
        echecs = sum(1 for _, ok, _ in resultats if not ok)
        print(f"\n{len(resultats) - echecs}/{len(resultats)} verifications OK")
        return 0 if echecs == 0 else 2
    finally:
        n.tourne(0.3)
        n.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
