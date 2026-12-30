"""Guard the reviewed silent broad-exception boundaries without importing Windows code."""

import ast
from collections import Counter
from pathlib import Path
import unittest

from tools.check_shared_modules import runtime_modules


ROOT = Path(__file__).resolve().parent
BROAD_NAMES = frozenset(
    {"Exception", "BaseException", "builtins.Exception", "builtins.BaseException"}
)

# Keep the reasons in docs/REFACTOR_VALIDATION.md, RN39.
REVIEWED = Counter(
    {
        ("core_callbacks.py", "protect.decorate.guarded", ("BaseException",)): 1,
        ("core_interfaces.py", "_set_geometry", ("Exception",)): 1,
        ("core_interfaces.py", "_set_system_av_info", ("Exception",)): 1,
        ("core_lifecycle.py", "cleanup_failed_startup", ("Exception",)): 1,
        ("cycle_cleanup.py", "close_cycle", ("Exception",)): 1,
        ("diagnostic_io.py", "_DiagnosticStream.write", ("Exception",)): 2,
        ("diagnostic_io.py", "_DiagnosticStream.flush", ("Exception",)): 2,
        ("diagnostic_io.py", "write_runtime_trace", ("Exception",)): 1,
        ("native_saver.py", "hard_exit_process", ("Exception",)): 3,
        ("native_saver.py", "supervisor_main", ("Exception",)): 1,
        ("native_saver.py", "<module>", ("Exception",)): 1,
        ("process_cleanup.py", "_message", ("BaseException",)): 1,
        ("process_cleanup.py", "dispose_slot", ("Exception",)): 1,
        ("rom_state_store.py", "_save_state_locked", ("Exception",)): 1,
        ("startup_timing.py", "record", ("Exception",)): 1,
        ("startup_timing.py", "start", ("Exception",)): 1,
        ("startup_timing.py", "point", ("Exception",)): 1,
        ("startup_timing.py", "arm_presentation", ("Exception",)): 1,
        ("startup_timing.py", "presented", ("Exception",)): 1,
        ("supervisor_guard.py", "report", ("Exception",)): 1,
    }
)


class ExceptionAudit(ast.NodeVisitor):
    def __init__(self, filename):
        self.filename = filename
        self.scope = []
        self.bare = []
        self.silent = Counter()

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_ExceptHandler(self, node):
        scope = ".".join(self.scope) or "<module>"
        if node.type is None:
            self.bare.append((self.filename, scope, node.lineno))
        elif all(isinstance(statement, ast.Pass) for statement in node.body):
            types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
            names = tuple(sorted(ast.unparse(item) for item in types))
            if BROAD_NAMES.intersection(names):
                self.silent[(self.filename, scope, names)] += 1
        self.generic_visit(node)


class ExceptionPolicyTests(unittest.TestCase):
    def test_reviewed_runtime_handlers(self):
        bare = []
        silent = Counter()
        for filename in sorted(runtime_modules(ROOT)):
            audit = ExceptionAudit(filename)
            audit.visit(ast.parse((ROOT / filename).read_text(encoding="utf-8")))
            bare.extend(audit.bare)
            silent.update(audit.silent)
        self.assertEqual(bare, [], "Bare except is not allowed by CODING_STYLE.md")
        self.assertEqual(silent, REVIEWED, "Review changed handlers and update the RN39 record")

    def test_audit_detects_new_silent_and_bare_handlers_but_not_narrow_or_handled(self):
        source = """
def run():
    try:
        action()
    except:
        recover()
    try:
        action()
    except (ValueError, builtins.Exception):
        pass
    try:
        action()
    except Exception:
        recover()
    try:
        action()
    except ValueError:
        pass
"""
        audit = ExceptionAudit("sample.py")
        audit.visit(ast.parse(source))
        self.assertEqual(audit.bare, [("sample.py", "run", 5)])
        self.assertEqual(
            audit.silent,
            Counter({("sample.py", "run", ("ValueError", "builtins.Exception")): 1}),
        )
