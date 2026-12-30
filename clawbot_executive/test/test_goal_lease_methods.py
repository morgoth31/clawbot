"""Extract exact methods from patched serveur.py to exercise local contracts.
No ROS runtime is emulated or claimed. Actual action server tests are separate.
Run with CLAWBOT_L10_TREE pointing to the patched candidate root.
"""
import ast
import importlib.util
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import pytest

root=Path(os.environ.get('CLAWBOT_L10_TREE') or Path(__file__).resolve().parents[2])/'clawbot_executive/clawbot_executive'
spec=importlib.util.spec_from_file_location('d004_goal_lease',root/'goal_lease.py');lease=importlib.util.module_from_spec(spec);sys.modules[spec.name]=lease;spec.loader.exec_module(lease)
cls=next(n for n in ast.parse((root/'serveur.py').read_text()).body if isinstance(n,ast.ClassDef) and n.name=='ServeurSkills')
names={'_rendre_bail','reconcilier','_refuser'}
node=ast.Module(body=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in names],type_ignores=[])
ns={'Path':Path,'Resultat':object};exec(compile(ast.fix_missing_locations(node),'candidate_methods','exec'),ns)
class Server:
    def __init__(self,status):
        self._bail=lease.GoalLease();self._bail.reserve('g');self._bail.response('g',accepted=True);self._verrou=threading.Lock();self._preemption=threading.Event();self._preemption.set();self._en_cours=SimpleNamespace(status=status);self.skill_courant='move_relative';self.messages=[]
    def get_logger(self):return SimpleNamespace(error=self.messages.append)
for name in names:setattr(Server,name,ns[name])

@pytest.mark.parametrize('status',[None,0,1,2,3,7,True,'5',6])
def test_missing_or_mismatched_terminal_holds(status):
    s=Server(status);h=s._en_cours;s._rendre_bail(h,'g',5);assert s._bail.snapshot().phase==lease.Phase.UNCERTAIN;assert s._en_cours is h and s._preemption.is_set();assert not s._bail.reserve('other')

@pytest.mark.parametrize('status',[4,5,6])
def test_actual_terminal_releases(status):
    s=Server(status);s._rendre_bail(s._en_cours,'g',status);assert s._bail.snapshot().last_terminal==status;assert s._en_cours is None;assert not s._preemption.is_set();assert s._bail.reserve('other')

def test_file_and_digest_are_not_reconciliation(tmp_path):
    s=Server(2);s._bail.transport_lost('g');p=tmp_path/'report';p.write_text('any content');assert not s.reconcilier(p)['ok'];assert not s._bail.reconcile('g',evidence='digest');assert s._bail.snapshot().phase==lease.Phase.UNCERTAIN

def test_refusal_keeps_lease_until_observed_terminal():
    s=Server(2);h=s._en_cours
    def terminal(*a,**k):
        assert not s._bail.reserve('other');h.status=6;return 'failure-result'
    s._terminer=terminal;assert s._refuser(h,None,None,'g')=='failure-result';assert s._bail.snapshot().last_terminal==6

def test_refusal_transport_exception_retains_lease():
    s=Server(2);h=s._en_cours
    def fail(*a,**k):raise RuntimeError('transport')
    s._terminer=fail
    with pytest.raises(RuntimeError):s._refuser(h,None,None,'g')
    assert s._bail.snapshot().phase==lease.Phase.UNCERTAIN
