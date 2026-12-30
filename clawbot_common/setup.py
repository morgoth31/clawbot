from setuptools import setup

setup(
    name="clawbot_common", version="0.1.0", packages=["clawbot_common"],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/clawbot_common"]),
        ("share/clawbot_common", ["package.xml", "share/clawbot_common/errors.json"]),
        # L'enveloppe du bras est une règle de sécurité, pas un fichier de test : elle doit
        # être installée avec le module qui la lit, sinon `charger()` ne la trouve que dans
        # l'arbre source et échoue dès qu'on exécute depuis l'espace d'installation.
        ("share/clawbot_common/config", ["../config/preconditions.yaml"]),
        ("share/clawbot_common/schemas",
         ["share/clawbot_common/schemas/failure_report.schema.json"]),
    ],
)
