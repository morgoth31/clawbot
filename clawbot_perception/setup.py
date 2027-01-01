from setuptools import setup

PACKAGE = "clawbot_perception"

setup(
    name=PACKAGE,
    version="1.0.0",
    packages=[PACKAGE],
    data_files=[
        ("share/ament_index/resource_index/packages", [f"resource/{PACKAGE}"]),
        (f"share/{PACKAGE}", ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    entry_points={"console_scripts": [
        "localisateur_3d = clawbot_perception.localisateur:main",
    ]},
)
