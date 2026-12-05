from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load():
    with open(Path(__file__).with_name("config.yaml")) as f:
        return yaml.safe_load(f)


def save(data):
    path = Path(__file__).with_name("config.yaml")
    body = yaml.safe_dump(data, sort_keys=False, default_flow_style=False)
    path.write_text(
        "# Each entry is its own stream: usb index, video file, or rtsp url.\n"
        "# Two different sources is the normal case. The same source string is opened once.\n\n"
        + body
    )


def resolve(src):
    if src["kind"] == "file":
        p = Path(str(src["source"]))
        return str(p if p.is_absolute() else ROOT / p)
    return str(src["source"])
