# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Licence header compliance for every source module and static asset."""

from __future__ import annotations

from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent
PACKAGE_DIR = REPO_ROOT / "src" / "markdotserver"
COPYRIGHT = "# SPDX-FileCopyrightText: 2026 Alexey Agafonov"
LICENSE_ID = "# SPDX-License-Identifier: MIT"
BLOCK_COPYRIGHT = "/* SPDX-FileCopyrightText: 2026 Alexey Agafonov */"
BLOCK_LICENSE_ID = "/* SPDX-License-Identifier: MIT */"
# Templates use Jinja comments with whitespace control so the headers never
# reach rendered output, not even as blank lines.
TEMPLATE_COPYRIGHT = "{#- SPDX-FileCopyrightText: 2026 Alexey Agafonov -#}"
TEMPLATE_LICENSE_ID = "{#- SPDX-License-Identifier: MIT -#}"


def test_package_dir_is_where_the_build_backend_looks() -> None:
    """Guards the layout assumption every other path in this module makes."""
    assert (PACKAGE_DIR / "__init__.py").is_file()
    assert (REPO_ROOT / "pyproject.toml").is_file()


def test_every_module_declares_spdx_headers() -> None:
    modules = sorted(PACKAGE_DIR.glob("*.py")) + sorted(TESTS_DIR.glob("*.py"))
    assert modules, "expected source modules"

    for module in modules:
        lines = module.read_text(encoding="utf-8").splitlines()
        assert lines[0] == COPYRIGHT, module.name
        assert lines[1] == LICENSE_ID, module.name


def test_static_assets_declare_spdx_headers() -> None:
    assets = sorted(PACKAGE_DIR.glob("static/**/*.css")) + sorted(
        PACKAGE_DIR.glob("static/**/*.js")
    )
    assert assets, "expected static assets"

    for asset in assets:
        lines = asset.read_text(encoding="utf-8").splitlines()
        assert lines[0] == BLOCK_COPYRIGHT, asset.name
        assert lines[1] == BLOCK_LICENSE_ID, asset.name


def test_templates_declare_spdx_headers() -> None:
    templates = sorted(PACKAGE_DIR.glob("templates/**/*.html"))
    assert templates, "expected templates"

    for template in templates:
        lines = template.read_text(encoding="utf-8").splitlines()
        assert lines[0] == TEMPLATE_COPYRIGHT, template.name
        assert lines[1] == TEMPLATE_LICENSE_ID, template.name


def test_tests_are_not_shipped_inside_the_package() -> None:
    """Test modules in ``src/`` would be packaged into the wheel."""
    assert not list(PACKAGE_DIR.glob("*_test.py"))
    assert not list(PACKAGE_DIR.glob("test_*.py"))
