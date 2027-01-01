import json
import pathlib
import subprocess

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "essai_sil.sh"


def test_un_essai_rate_laisse_une_trace(tmp_path):
    r = subprocess.run(["bash", str(SCRIPT), str(tmp_path / "essai-01"), "--simuler-echec"],
                       capture_output=True, text=True,
                       env={"PATH": "/usr/local/bin:/usr/bin:/bin", "BACKEND": "hil"})
    assert r.returncode == 1, r.stderr
    meta = json.loads((tmp_path / "essai-01" / "meta.json").read_text())
    assert meta["code_sortie"] == 1 and meta["backend"] == "hil"
