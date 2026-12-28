"""Select GDI classes for isolated API tests without running application startup."""

import ast
from pathlib import Path


def drawing_nodes(source, legacy_title=False):
    tree = ast.parse(source)
    nodes = []
    for module in ("gdi_surface", "gdi_window"):
        if any(isinstance(n, ast.ImportFrom) and n.module == module for n in tree.body):
            content = Path(__file__).with_name(module + ".py").read_text(encoding="utf-8")
            if module == "gdi_window" and legacy_title:
                content = content.replace(
                    'f"Retro Native Saver {APP_VERSION}"', '"Retro Native Saver v0.20.100"'
                )
            nodes.extend(ast.parse(content).body)
    return [*nodes, *tree.body]


def drawing_classes(source, keep, legacy_title=False):
    classes = [
        n
        for n in drawing_nodes(source, legacy_title)
        if isinstance(n, ast.ClassDef) and n.name in ("GDIDrawingSurface", "GDIWindow")
    ]
    for cls in classes:
        cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in keep]
        if not cls.body:
            cls.body = [ast.Pass(lineno=cls.lineno, col_offset=4)]
    return classes
