"""Every CLI subcommand reaches its own branch (#49). An option that shares
the `cmd` destination silently turns a subcommand into a no-op (#46)."""
import argparse

import pytest

from minga.cli import build_parser

SAMPLES = {
    "serve": [],
    "init": [],
    "demo": [],
    "seed-demo": ["--logins-file", "l.txt"],
    "agent": ["--brain", "command", "--cmd", "x", "--require-sandbox", "--task", "t1"],
    "mcp": [],
    "volunteer": ["review", "t1", "--edit"],
    "db": ["status"],
    "sweep": [],
    "notify": ["status"],
    "registry": ["import", "us_irs", "f.csv"],
    "sandbox": ["check", "--allow", "h"],
    "task": ["check", "t.json", "-", "--json"],
}


def _subcommands():
    ap = build_parser()
    action = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    return set(action.choices)


def test_every_subcommand_has_a_sample():
    assert _subcommands() == set(SAMPLES)


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_subcommand_keeps_its_name(name):
    args = build_parser().parse_args([name, *SAMPLES[name]])
    assert args.cmd == name
