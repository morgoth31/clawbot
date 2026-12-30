from setuptools import setup

setup(
    name="clawbot_sim", version="0.1.0", packages=["clawbot_sim"],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/clawbot_sim"]),
        ("share/clawbot_sim", ["package.xml"]),
        # Le monde et le lancement doivent être installés : `ros2 launch clawbot_sim
        # sim.launch.py` doit fonctionner depuis un clone neuf, sans chemin en dur.
        ("share/clawbot_sim/worlds", ["worlds/vide.sdf"]),
        ("share/clawbot_sim/launch", ["launch/sim.launch.py"]),
    ],
    entry_points={"console_scripts": ["fake_inputs = clawbot_sim.fake_inputs:main"]},
)
