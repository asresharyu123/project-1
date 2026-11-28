"""Loads policy/data from config/. Nothing about policy is hard-coded in Python."""
import json
import pathlib
import yaml

CONFIG_DIR = pathlib.Path(__file__).resolve().parent.parent / "config"


def load(config_dir=CONFIG_DIR):
    d = pathlib.Path(config_dir)
    rules = yaml.safe_load((d / "rules.yaml").read_text(encoding="utf-8"))
    kb = json.loads((d / "kb.json").read_text(encoding="utf-8"))
    directory = json.loads((d / "directory.json").read_text(encoding="utf-8"))
    return {"rules": rules, "kb": kb, "directory": directory}
