from setuptools import setup

setup(
    name="clawbot_sim", version="0.1.0", packages=["clawbot_sim"],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/clawbot_sim"]),
        ("share/clawbot_sim", ["package.xml"]),
        # Le monde, le modèle, le pont et le lancement sont installés : `clawbot sim` doit
        # fonctionner depuis un clone neuf, sans chemin en dur.
        ("share/clawbot_sim/worlds", ["worlds/vide.sdf", "worlds/piece.sdf",
                                      "worlds/profondeur.sdf", "worlds/pince.sdf",
                                      "worlds/mission.sdf", "worlds/mission_saisie.sdf"]),
        ("share/clawbot_sim/launch", ["launch/sim.launch.py",
                                      "launch/navigation.launch.py",
                                      "launch/perception.launch.py"]),
        ("share/clawbot_sim/config", ["config/pont.yaml", "config/pont_mcu.yaml", "config/slam.yaml",
                                      "config/nav2.yaml", "config/controleurs.yaml",
                                      "config/saisie_sim.yaml"]),
        ("share/clawbot_sim/models/clawbot",
         ["models/clawbot/model.sdf", "models/clawbot/model.config"]),
    ],
    entry_points={"console_scripts": [
        "fake_inputs = clawbot_sim.fake_inputs:main",
        "capteurs_factices = clawbot_sim.capteurs_factices:main",
        "materiel_factice = clawbot_sim.materiel_factice:main",
        "tf_odom = clawbot_sim.tf_odom:main",
        "scan_cadre = clawbot_sim.scan_cadre:main",
        "perception_balle = clawbot_sim.perception_balle:main",
        "mimic_pince = clawbot_sim.mimic_pince:main",
        "servos_simules = clawbot_sim.servos_simules:main",
        "mcu_simule = clawbot_sim.mcu_simule:main",
    ]},
)
