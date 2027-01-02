"""Chaîne du bras en simulation : format des consignes, puis mouvement MESURÉ de bout en bout.

Le 2027-01-01, toute la chaîne était franchie et le bras ne bougeait pas : `servos_simules`
lisait `[servo, angle]` comme six angles et envoyait deux axes à un contrôleur qui refuse les
trajectoires partielles. Le second test utilise les vrais contrôleurs et `controleurs.yaml` ;
seul le matériel est remplacé (mock_components), donc ni Gazebo ni GPU ne sont nécessaires.
"""
import json
import math
import os
import shutil
import signal
import subprocess
import threading
import time

import pytest

rclpy = pytest.importorskip("rclpy")
from clawbot_arm_controller.servo_mapping import default_arm_specs, default_gripper_spec  # noqa: E402
from clawbot_sim.servos_simules import CibleServos, VITESSE_RAD_S  # noqa: E402

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TRANSPORT = {"arm_joint1": 0.0, "arm_joint2": math.pi / 2, "arm_joint3": -math.pi / 2,
             "arm_joint4": -math.pi / 2, "arm_joint5": 0.0, "grip_joint": -0.265}
AXES = [f"arm_joint{i}" for i in range(1, 6)]


def cible():
    c = CibleServos(default_arm_specs(), default_gripper_spec())
    c.amorcer(list(TRANSPORT), list(TRANSPORT.values()))
    return c


def jusqu_au_bout(c, groupe):
    pas = []
    while (r := c.avancer(groupe, 0.05)) is not None:
        pas.append(r)
        assert len(pas) < 1000
    return pas


def test_un_message_commande_un_servo_et_garde_les_autres():
    c = cible()
    c.consigne([2, 120])
    noms, q = jusqu_au_bout(c, "bras")[-1]
    assert noms == AXES, "tous les axes : les buts partiels sont refusés"
    assert q[1] == pytest.approx(math.radians(30))
    assert [q[i] for i in (0, 2, 3, 4)] == [TRANSPORT[AXES[i]] for i in (0, 2, 3, 4)]
    assert c.avancer("pince", 0.05) is None


def test_la_pince_est_le_servo_6():
    c = cible()
    c.consigne([6, 180])
    assert jusqu_au_bout(c, "pince")[-1] == (["grip_joint"], [0.0])
    assert c.avancer("bras", 0.05) is None


def test_la_pince_pousse_sans_se_figer_puis_se_referme_si_l_objet_part():
    """Objet à -0,5 rad : la consigne attend 0,04 rad plus loin. Objet parti : elle repart."""
    c, butee, q = cible(), -0.5, 0.0
    c.amorcer(["grip_joint"], [-1.0])
    c.commande["grip_joint"] = q = -1.0
    c.consigne([6, 180])                                     # fermeture complète : 0 rad
    for _ in range(200):
        c.mesurer(["grip_joint"], [q])
        _, (commande,) = c.avancer("pince", 0.05)
        assert abs(commande - q) <= 0.04 + 1e-9
        q = min(commande, butee)
    assert q == pytest.approx(butee) and commande == pytest.approx(butee + 0.04)
    for _ in range(200):                                     # l'objet a disparu
        c.mesurer(["grip_joint"], [q])
        r = c.avancer("pince", 0.05)
        q = r[1][0] if r else q
    assert q == pytest.approx(0.0)


def test_un_grand_saut_reste_a_vitesse_limitee():
    c = cible()
    c.consigne([3, 101])
    suite = [TRANSPORT["arm_joint3"]] + [q[2] for _, q in jusqu_au_bout(c, "bras")]
    assert max(abs(b - a) for a, b in zip(suite, suite[1:])) <= VITESSE_RAD_S["bras"] * 0.05 + 1e-9


def test_des_consignes_rapprochees_ne_font_pas_repartir_de_zero():
    """Le défaut du 2027-01-01 : plus il arrivait de messages, moins le bras avançait."""
    c = cible()
    for k in range(20):
        for servo in range(1, 6):
            c.consigne([servo, 90])
        c.avancer("bras", 0.05)
    assert c.commande["arm_joint3"] == pytest.approx(TRANSPORT["arm_joint3"] + 20 * 0.045)


@pytest.mark.parametrize("donnees", [[90, 180, 0, 0, 90, 149], [7, 90], [0, 90], [2]])
def test_format_inattendu_refuse(donnees):
    with pytest.raises(ValueError):
        cible().consigne(donnees)


def test_sans_mesure_rien_ne_part():
    with pytest.raises(ValueError):
        CibleServos(default_arm_specs(), default_gripper_spec()).consigne([2, 120])


# ── chaîne complète ─────────────────────────────────────────────────────────────────────────
MANQUE = not all(shutil.which(x) for x in ("ros2",)) or subprocess.run(
    ["ros2", "pkg", "prefix", "joint_trajectory_controller"], capture_output=True).returncode


def _urdf():
    axes = list(TRANSPORT) + ["rlink_joint2", "rlink_joint3", "llink_joint1", "llink_joint2",
                              "llink_joint3"]
    liens, rc = '<link name="base"/>', ""
    for a in axes:
        liens += (f'<link name="l_{a}"/><joint name="{a}" type="revolute"><parent link="base"/>'
                  f'<child link="l_{a}"/><axis xyz="0 0 1"/>'
                  '<limit lower="-3.2" upper="4.8" effort="10" velocity="10"/></joint>')
        rc += (f'<joint name="{a}"><command_interface name="position"/>'
               f'<state_interface name="position"><param name="initial_value">'
               f'{TRANSPORT.get(a, 0.0)}</param></state_interface>'
               '<state_interface name="velocity"/></joint>')
    return ('<robot name="b">' + liens + '<ros2_control name="s" type="system"><hardware><plugin>'
            'mock_components/GenericSystem</plugin><param name="calculate_dynamics">true</param>'
            '</hardware>' + rc + '</ros2_control></robot>')


@pytest.mark.skipif(bool(MANQUE), reason="ros2_control absent")
def test_le_bras_bouge_vraiment_par_toute_la_chaine(tmp_path):
    from control_msgs.action import FollowJointTrajectory
    from nav_msgs.msg import Odometry
    from rclpy.action import ActionClient
    from rclpy.context import Context
    from rclpy.executors import MultiThreadedExecutor
    from sensor_msgs.msg import Imu, JointState, LaserScan
    from std_msgs.msg import Float32, Int32MultiArray, String
    from std_srvs.srv import Trigger
    from trajectory_msgs.msg import JointTrajectoryPoint

    from clawbot_arm_controller import arm_trajectory_server as ats
    from clawbot_safety.arbitrator import Arbitrator
    from clawbot_safety.arm_guard_node import ArmGuardNode
    from clawbot_sim.etat_bras_sim import angles_depuis_joints
    from clawbot_sim.servos_simules import ServosSimules

    env = dict(os.environ, ROS_DOMAIN_ID="96")
    (tmp_path / "u.yaml").write_text(
        "controller_manager:\n  ros__parameters:\n    robot_description: '" + _urdf() + "'\n")
    conf = os.path.join(RACINE, "clawbot_sim", "config", "controleurs.yaml")
    procs = [subprocess.Popen(
        ["ros2", "run", "controller_manager", "ros2_control_node", "--ros-args",
         "--params-file", str(tmp_path / "u.yaml"), "--params-file", conf],
        env=env, start_new_session=True, stdout=open(tmp_path / "cm.log", "w"),
        stderr=subprocess.STDOUT)]
    avant = os.environ.get("ROS_DOMAIN_ID")
    os.environ["ROS_DOMAIN_ID"] = "96"
    jeton = tmp_path / "jeton"
    ctx = Context()
    fini = threading.Event()
    try:
        subprocess.run(["ros2", "run", "controller_manager", "spawner", "joint_state_broadcaster",
                        "bras_controller", "pince_controller"], env=env, check=True, timeout=60,
                       capture_output=True)
        rclpy.init(context=ctx, domain_id=96,
                   args=["--ros-args", "-p", f"operator_token_file:={jeton}"])
        etat = Arbitrator(context=ctx, avec_sortie_vitesse=False, nom="safety_state")
        garde, servos = ArmGuardNode(context=ctx), ServosSimules(context=ctx)
        bras = ats.ArmTrajectoryServer(context=ctx)
        n = rclpy.create_node("banc", context=ctx)
        ex = MultiThreadedExecutor(6, context=ctx)
        noeuds = [etat, garde, servos, bras, n]
        for x in noeuds:
            ex.add_node(x)
        threading.Thread(target=ex.spin, daemon=True).start()

        q, surete, historique = {}, {}, []
        p_ang = n.create_publisher(Int32MultiArray, "/arm/servo_angles", 10)
        specs = [*default_arm_specs(), default_gripper_spec()]

        def sur_joints(m):
            q.update(zip(m.name, m.position))
            p_ang.publish(Int32MultiArray(data=[int(a) for a in angles_depuis_joints(
                m.name, m.position, specs)]))

        def sur_etat(m):
            surete.update(json.loads(m.data))
            historique.append((surete.get("bras_reserve"), surete.get("permis_base")))
        n.create_subscription(JointState, "/joint_states", sur_joints, 10)
        n.create_subscription(String, "/safety/state", sur_etat, 10)
        demandes = []
        n.create_subscription(Int32MultiArray, "/arm/servo_cmd_req",
                              lambda m: demandes.append(tuple(m.data)), 50)
        po, ps = n.create_publisher(Odometry, "/odom", 10), n.create_publisher(LaserScan, "/scan", 10)
        pi, pv = n.create_publisher(Imu, "/imu/data_raw", 10), n.create_publisher(Float32, "/voltage", 10)
        base = {"v": 0.0}

        def capteurs():
            while not fini.wait(0.05):
                o = Odometry()
                o.twist.twist.linear.x = base["v"]
                po.publish(o)
                s = LaserScan(angle_min=-3.14, angle_max=3.14, angle_increment=0.0175,
                              range_min=0.1, range_max=8.0, ranges=[3.0] * 360)
                s.header.stamp = n.get_clock().now().to_msg()
                ps.publish(s)
                i = Imu()
                i.header.stamp = s.header.stamp
                i.linear_acceleration.z = 9.81
                pi.publish(i)
                pv.publish(Float32(data=12.0))
        threading.Thread(target=capteurs, daemon=True).start()

        def attendre(f, t=5.0):
            fin = time.monotonic() + t
            while time.monotonic() < fin and not f():
                time.sleep(0.02)
            return f()

        def appeler(nom):
            c = n.create_client(Trigger, nom)
            assert c.wait_for_service(5.0)
            f = c.call_async(Trigger.Request())
            assert attendre(f.done)
            return f.result()
        action = ActionClient(n, FollowJointTrajectory, "arm_controller/follow_joint_trajectory")
        assert action.wait_for_server(5.0)

        def geste(points):
            b = FollowJointTrajectory.Goal()
            b.trajectory.joint_names = AXES
            for t, pos in points:
                p = JointTrajectoryPoint(positions=[float(v) for v in pos])
                p.time_from_start.sec = int(t)
                b.trajectory.points.append(p)
            f = action.send_goal_async(b)
            assert attendre(f.done)
            r = f.result().get_result_async()
            assert attendre(r.done, 20.0)
            return r.result().result

        assert attendre(lambda: len(q) >= 6)
        time.sleep(1.0)
        assert appeler("/safety/complete_pbit").success
        jeton.write_text("jeton-de-test-0123456789")
        assert appeler("/safety/arm_autonomous").success
        assert attendre(lambda: surete.get("permis_base") == "autonomous")

        depart = [TRANSPORT[a] for a in AXES]
        sortie = [0.3, 1.0, -1.2, -1.0, 0.2]

        # Base en mouvement : refus explicite, aucun axe ne bouge.
        base["v"] = 0.1
        time.sleep(0.4)
        r = geste([(0, depart), (2, sortie)])
        assert r.error_code != 0 and "BASE_EN_MOUVEMENT" in r.error_string
        assert q["arm_joint2"] == pytest.approx(depart[1], abs=0.01)

        # La base vient de s'arrêter et le geste part aussitôt, comme dans une mission : le
        # serveur attend l'immobilité au lieu de refuser. Le bras atteint la pose MESURÉE, base
        # bloquée tout du long.
        base["v"] = 0.0
        time.sleep(0.1)
        historique.clear()
        assert geste([(0, depart), (2, sortie)]).error_code == 0
        assert attendre(lambda: all(abs(q[a] - v) < 0.02 for a, v in zip(AXES, sortie)), 3.0), q
        assert surete["bras_reserve"] and surete["hold"] is False
        assert all(p == "blocked" for res, p in historique if res)

        # But à un SEUL point : le serveur part de la pose mesurée, aucune consigne ne saute.
        demandes.clear()
        pose2 = [0.35, -0.3, 0.2, 0.0, 0.0]
        bras.tolerance_arrivee_deg = 3.0
        assert geste([(3, pose2)]).error_code == 0
        assert all(abs(q[a] - v) < 0.06 for a, v in zip(AXES, pose2)), q
        for servo in range(1, 6):
            suite = [a for s, a in demandes if s == servo]
            assert max((abs(b - a) for a, b in zip(suite, suite[1:])), default=0) <= 6

        # Bras bloqué à mi-course : l'action échoue au lieu d'annoncer un succès.
        servos.cible.consigne = lambda donnees: (_ for _ in ()).throw(ValueError("bloqué"))
        r = geste([(2, sortie)])
        # Pince bloquée par un objet : succès, mais l'arrêt avant la consigne est rendu au client.
        ap = ActionClient(n, FollowJointTrajectory, "grip_controller/follow_joint_trajectory")
        assert ap.wait_for_server(5.0)
        b = FollowJointTrajectory.Goal()
        b.trajectory.joint_names = ["grip_joint"]
        b.trajectory.points = [JointTrajectoryPoint(positions=[-0.9])]
        b.trajectory.points[0].time_from_start.sec = 1
        f = ap.send_goal_async(b)
        assert attendre(f.done)
        rp = f.result().get_result_async()
        assert attendre(rp.done, 10.0)
        serrage = rp.result().result
        assert serrage.error_code == 0 and "arretee avant la consigne" in serrage.error_string
        del servos.cible.consigne
        assert r.error_code == ats.GOAL_TOLERANCE_VIOLATED and "arm_joint2" in r.error_string

        # Retour : la base retrouve son permis.
        assert geste([(2, depart)]).error_code == 0
        assert attendre(lambda: surete["permis_base"] == "autonomous", 5.0)
        assert not surete["bras_reserve"]
    finally:
        fini.set()
        if ctx.ok():
            rclpy.shutdown(context=ctx)
        for p in procs:
            os.killpg(p.pid, signal.SIGINT)
            p.wait(10)
        if avant is None:
            os.environ.pop("ROS_DOMAIN_ID", None)
        else:
            os.environ["ROS_DOMAIN_ID"] = avant
