"""Packaging contract: canonical package name, entry point, no top-level generic names."""
import importlib


def test_canonical_package_importable():
    mod = importlib.import_module("fusion_provision")
    assert mod is not None


def test_cli_entry_importable():
    from fusion_provision.cli import main
    assert callable(main)


def test_top_level_generic_packages_gone():
    import importlib.util
    for name in ("app", "adapters", "domain", "store"):
        assert importlib.util.find_spec(name) is None, f"generic top-level package leaked: {name}"
