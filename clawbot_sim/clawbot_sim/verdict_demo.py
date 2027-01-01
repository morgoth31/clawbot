"""Oracle du banc MCP SIM : mesures exprimées dans le repère du départ."""
import math


def effet_confirme(skill, params, avant, apres):
    if not all(math.isfinite(x) for x in (*avant, *apres)):
        return False
    dx, dy = apres[0]-avant[0], apres[1]-avant[1]
    c, s = math.cos(avant[2]), math.sin(avant[2])
    x, y = c*dx+s*dy, -s*dx+c*dy
    delta = (apres[2]-avant[2]+math.pi) % (2*math.pi)-math.pi
    if skill == 'move_relative':
        cible_x = float(params.get('dx_m', 0.))
        cible_y = float(params.get('dy_m', 0.))
        # Pas de succès immobile pour une consigne non nulle (même très courte).
        if math.hypot(cible_x, cible_y) > 0 and math.hypot(x, y) < 1e-4:
            return False
        return math.hypot(x-cible_x, y-cible_y) <= .03 and abs(delta) <= .1
    if skill == 'rotate':
        cible = float(params['angle_rad'])
        # L'oracle de pose finale ne peut pas mesurer un tour complet.
        if abs(cible) >= math.pi or (abs(cible) > 0 and abs(delta) < 1e-4):
            return False
        return abs(delta-cible) <= .1 and math.hypot(x,y) <= .03
    if skill == 'wait':
        return math.hypot(x,y) <= .01 and abs(delta) <= .02
    return False
