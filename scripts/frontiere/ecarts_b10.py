"""Écarts B.10 : angle demandé (degrés servo, via le mapping) contre angle mesuré."""
import json
import sys

sys.path.insert(0, "/home/omar/ws-sim/clawbot_arm_controller")
from clawbot_arm_controller.servo_mapping import default_arm_specs  # noqa: E402

specs = default_arm_specs()
lignes = [json.loads(l) for l in
          open("/home/omar/ws-sim/tests/frontiere/b9-b10/b10-but.jsonl", encoding="utf-8")]
for ligne in lignes:
    q = [float(x) for x in ligne["demande"].split(",")]
    dem = [round(s.to_servo_deg(v), 1) for s, v in zip(specs, q)]
    mes = ligne["mesure"][:5]
    ecarts = [round(abs(d - m), 1) for d, m in zip(dem, mes)]
    print("but", ligne["but"], "| demande", dem, "| mesure", mes,
          "| ecart_max", max(ecarts))
