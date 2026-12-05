import shutil
from pathlib import Path

import yaml

from turret.config import DEFAULT_PATH
from turret.simple_pd import PDConfig
from turret.tuning_ui import TuningUI


def make_ui(pan, tilt):
    ui = object.__new__(TuningUI)  # skip __init__: no OpenCV window in tests
    ui.cfgs = {"pan": pan, "tilt": tilt}
    return ui


def test_config_loads_per_axis_gains():
    trk = yaml.safe_load(DEFAULT_PATH.read_text())["tracking"]
    pan, tilt = PDConfig.pan_tilt_from_config(trk["pd"])
    assert pan.kp > 0 and tilt.kp > 0


def test_save_replaces_only_pd_block(tmp_path: Path):
    cfg_copy = tmp_path / "config.yaml"
    shutil.copy(DEFAULT_PATH, cfg_copy)
    before = yaml.safe_load(cfg_copy.read_text())
    ui = make_ui(PDConfig(kp=1.25, kd=0.3), PDConfig(kp=0.8, ki=0.2, max_dps=40))
    ui.save(cfg_copy)
    after = yaml.safe_load(cfg_copy.read_text())
    pan, tilt = PDConfig.pan_tilt_from_config(after["tracking"]["pd"])
    assert (pan.kp, pan.kd, tilt.kp, tilt.ki, tilt.max_dps) == (1.25, 0.3, 0.8, 0.2, 40)
    for section in ("link", "camera", "detector"):
        assert after[section] == before[section]
    assert after["tracking"]["controller"] == before["tracking"]["controller"]
    assert after["tracking"]["pan_sign"] == before["tracking"]["pan_sign"]
