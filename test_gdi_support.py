"""Select GDI classes for isolated API tests without running application startup."""

import ast
from pathlib import Path


def drawing_nodes(source):
    tree = ast.parse(source)
    if any(isinstance(n, ast.ImportFrom) and n.module == "gdi_surface" for n in tree.body):
        surface = ast.parse(Path(__file__).with_name("gdi_surface.py").read_text(encoding="utf-8"))
        return [*surface.body, *tree.body]
    return tree.body


def drawing_classes(source, keep):
    classes = [
        n
        for n in drawing_nodes(source)
        if isinstance(n, ast.ClassDef) and n.name in ("GDIDrawingSurface", "GDIWindow")
    ]
    for cls in classes:
        cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in keep]
        if not cls.body:
            cls.body = [ast.Pass(lineno=cls.lineno, col_offset=4)]
    return classes
