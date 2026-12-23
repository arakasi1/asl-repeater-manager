"""Fork feature (operators' Action log, arakasi1/sm-elite#303): every kind of action the server can record is sorted.

The kinds are read from the code, so a new route or a new ``record`` call fails here until someone decides whether
operators see it. They come from two places: what ``guard`` calls each route's refusals, and every call that writes the
log, in any module. A name handed on through a parameter is followed to the callers. One that is made in a way
``Kinds.names`` can't read has to be listed in ``MADE``, so it can't go by unseen either.
"""

import ast
import inspect
import re
import unittest
from importlib import import_module
from pathlib import Path

from smelite import access_hubs_api, action_kinds, commands, schedule, server
from smelite.config import Settings
from smelite.monitor import Engine

PACKAGE = Path(server.__file__).resolve().parent
WRITES = ("POST", "PUT", "DELETE", "PATCH")

LISTS = ("allow list", "deny list")
# The control bar's actions: all that action_command turns into a command. A test below checks that it knows no other.
CONTROL_BAR = ("connect", "monitor", "local_monitor", "disconnect", "disconnect_all", "dtmf", "custom")
# Names that aren't plain in the code, by module, function and expression: every one it can come to. A name made from
# what a client sent can be anything besides; whatever isn't in here is hidden, as test_operator_action_log.py checks.
MADE = {
    ("server", "_access_label", """f"{list_name} {'add' if str(body.get('action') or 'add') == 'add' else 'remove'}" """):
        {f"{which} {what}" for which in LISTS for what in ("add", "remove")},
    ("access_hubs_api", "_label", """f"{access.log_name(body.get('list'))} {action if action in ACTIONS else 'change'}" """):
        {f"{which} {what}" for which in LISTS for what in access_hubs_api.ACTIONS},
    ("monitor", "run_scheduled", 'f"scheduled {ACTIONS.get(job.action, job.action).lower()}"'):
        {f"scheduled {label.lower()}" for label in schedule.ACTIONS.values()},
    ("server", "_record_unfinished", "label"): set(),  # what guard calls each route: routes() reads those
}
# As this Python writes them, for comparing: the quotes in an f-string differ by version.
MADE = {(module, function, ast.unparse(ast.parse(made.strip(), mode="eval"))): names for (module, function, made), names in MADE.items()}


class Unreadable(Exception):
    """An expression whose value can't be told from the code."""


class Module:
    def __init__(self, path):
        self.name = ".".join(path.relative_to(PACKAGE).with_suffix("").parts)
        self.tree = ast.parse(path.read_text(encoding="utf-8"))
        self.parents = {child: node for node in ast.walk(self.tree) for child in ast.iter_child_nodes(node)}

    def functions_around(self, node):
        """The functions a node is in, innermost first."""
        while node := self.parents.get(node):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                yield node


def parameters(function):
    return [arg.arg for arg in (*function.args.posonlyargs, *function.args.args)]


def called(call):
    """The bare name a call calls: ``record`` for ``self.engine.record(...)``."""
    return getattr(call.func, "attr", None) or getattr(call.func, "id", None)


class Kinds:
    """Every name the package's code can record an action by."""

    def __init__(self, modules):
        self.modules = {module.name: module for module in modules}
        self.unread = set()  # what has to be in MADE
        self.used = set()  # what of MADE was
        self.calls = {}
        for module in modules:
            for node in ast.walk(module.tree):
                if isinstance(node, ast.Call):
                    self.calls.setdefault(called(node), []).append((module, node))

    def recorded(self):
        """The names given to ``Engine.record``, by where."""
        found = {}
        # Every record call, whatever it is called on: the engine's own, and the one it hands its background modules.
        for module, call in self.calls["record"]:
            for name in self.names(module, self.argument(call, "action", 1)):
                found.setdefault(name, f"{module.name}.py:{call.lineno}")
        return found

    def handed_on(self):
        """Where ``record`` is used in a way ``recorded`` can't follow, by where: anything but calling it, handing it to a
        module as its ``record``, and keeping it there under that name."""
        found = {}
        for module in self.modules.values():
            for node in ast.walk(module.tree):
                if isinstance(node, ast.Attribute):
                    named = node.attr == "record" and isinstance(node.ctx, ast.Load)
                elif isinstance(node, ast.Name):  # what a function was handed as its record
                    named = node.id == "record" and any(
                        arg.arg == "record" for item in module.functions_around(node) for arg in ast.walk(item.args) if isinstance(arg, ast.arg))
                else:
                    named = isinstance(node, ast.Constant) and node.value == "record"  # getattr(engine, "record")
                parent = module.parents.get(node)
                called_here = isinstance(parent, ast.Call) and parent.func is node
                handed = isinstance(parent, ast.keyword) and parent.arg == "record"
                kept = isinstance(parent, ast.Assign) and [ast.unparse(target) for target in parent.targets] == ["self.record"]
                if named and not (called_here or handed or kept):
                    found[f"{module.name}.py:{node.lineno}"] = ast.unparse(parent)
        return found

    def argument(self, call, name, place):
        for keyword in call.keywords:
            if keyword.arg == name:
                return keyword.value
        if len(call.args) <= place or any(isinstance(arg, ast.Starred) for arg in call.args[:place + 1]):
            raise AssertionError(f"line {call.lineno}: {ast.unparse(call)} names no action")
        return call.args[place]

    def names(self, module, node, seen=()):
        """Every string an expression can be."""
        function = next(module.functions_around(node), None)
        key = (module.name, getattr(function, "name", ""), ast.unparse(node))
        if key in MADE:
            self.used.add(key)
            return MADE[key]
        if key in seen:
            return set()
        try:
            return self.read(module, node, (*seen, key))
        except Unreadable:
            self.unread.add(key)
            return set()

    def read(self, module, node, seen):
        def all_of(nodes):
            return set().union(*(self.names(module, item, seen) for item in nodes))

        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.IfExp):
            return all_of((node.body, node.orelse))
        if isinstance(node, ast.BoolOp):
            return all_of(value for value in node.values if not (isinstance(value, ast.Constant) and not value.value))
        if isinstance(node, ast.Name):
            return self.variable(module, node, seen)
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            return self.table(module, node.value.id)
        if isinstance(node, ast.Call) and called(node) == "get" and isinstance(node.func.value, ast.Name) and len(node.args) == 2:
            return self.table(module, node.func.value.id) | self.names(module, node.args[1], seen)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            value = getattr(import_module(f"smelite.{module.name}"), node.func.id, None)
            if inspect.isfunction(value):
                return self.returned(value, seen)
        raise Unreadable

    def table(self, module, name):
        """The values of a module's own dict of names."""
        value = getattr(import_module(f"smelite.{module.name}"), name, None)
        if not isinstance(value, dict) or not all(isinstance(item, str) for item in value.values()):
            raise Unreadable
        return set(value.values())

    def returned(self, function, seen=()):
        """What a function that makes a name can return."""
        module = self.modules[function.__module__.removeprefix("smelite.")]
        (found,) = [node for node in ast.walk(module.tree)
                    if isinstance(node, (ast.FunctionDef, ast.Lambda)) and node.lineno == function.__code__.co_firstlineno
                    and getattr(node, "name", "<lambda>") == function.__name__]
        given = [found.body] if isinstance(found, ast.Lambda) else [
            node.value for node in ast.walk(found) if isinstance(node, ast.Return)]
        return set().union(*(self.names(module, node, seen) for node in given))

    def variable(self, module, node, seen):
        for function in module.functions_around(node):
            stored = [item for item in ast.walk(function)
                      if isinstance(item, ast.Name) and item.id == node.id and isinstance(item.ctx, ast.Store)]
            assigned = [module.parents[item] for item in stored]
            if not all(isinstance(item, ast.Assign) for item in assigned):
                raise Unreadable  # set by a loop, a with or an unpacking
            if assigned:
                return set().union(*(self.names(module, item.value, seen) for item in assigned))
            if node.id in parameters(function):
                return self.passed(module, function, node.id, seen)
        if (looped := self.looped(module, node)) is not None:
            return looped
        value = getattr(import_module(f"smelite.{module.name}"), node.id, None)
        if isinstance(value, str):
            return {value}
        raise Unreadable

    @staticmethod
    def looped(module, node):
        """A name set by a comprehension outside any function, as in ``VERB_ROUTES``: what the module's own data gives it."""
        outer = node
        while outer := module.parents.get(outer):
            for loop in getattr(outer, "generators", ()):
                if any(isinstance(item, ast.Name) and item.id == node.id for item in ast.walk(loop.target)):
                    given = ast.fix_missing_locations(ast.Expression(ast.SetComp(ast.Name(node.id, ast.Load()), [loop])))
                    values = eval(compile(given, module.name, "eval"), vars(import_module(f"smelite.{module.name}")))
                    if not all(isinstance(value, str) for value in values):
                        raise Unreadable
                    return values
        return None

    @staticmethod
    def calls_its_own(module, call):
        """Whether a plain call, or one on ``self``, is of a function that the calling module has under that name itself."""
        plain = isinstance(call.func, ast.Name) or ast.unparse(call.func.value) in ("self", "cls")
        return plain and any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == called(call)
                             for node in ast.walk(module.tree))

    def passed(self, home, function, name, seen):
        """What the callers of ``function``, which is in ``home``, give it for ``name``."""
        given = parameters(function)
        found, place = set(), given.index(name) - (given[0] in ("self", "cls"))
        calls = [(module, call) for module, call in self.calls.get(getattr(function, "name", None), ())
                 if module is home or not self.calls_its_own(module, call)]
        if not calls:
            raise Unreadable
        for module, call in calls:
            found |= self.names(module, self.argument(call, name, place), seen)
        return found


def package():
    return Kinds([Module(path) for path in sorted(PACKAGE.rglob("*.py"))])


def routes(kinds):
    """What ``guard`` calls the refused or failed writes of each route."""
    app = server.create_app(Engine(Settings(demo=True, nodes=[]), auth=None, directory=None))
    found = {}
    for route in app.router.routes():
        if route.method not in (*WRITES, "*") or route.handler in server.UNAUDITED:
            continue
        # As guard names it: a route without a label goes by its handler's name.
        label = server.AUDIT_LABELS.get(route.handler) or route.handler.__name__.replace("_", " ")
        for name in kinds.returned(label) if callable(label) else {label}:
            found.setdefault(name, f"{route.method} {route.resource.canonical}")
    return found


class ActionKindTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kinds = package()
        cls.found = {**routes(cls.kinds), **cls.kinds.recorded()}

    def test_every_kind_the_server_can_record_is_allowed_or_forbidden(self):
        new = {name: where for name, where in self.found.items() if name not in action_kinds.ALLOWED | action_kinds.FORBIDDEN}
        self.assertEqual(new, {}, "may an operator see these? Add each to ALLOWED or FORBIDDEN in smelite/action_kinds.py")

    def test_every_name_could_be_read(self):
        self.assertEqual(self.kinds.unread, set(), "say in MADE what each of these can come to")
        self.assertEqual(set(MADE) - self.kinds.used, set(), "nothing makes these names any more")

    def test_no_kind_is_in_two_lists_or_in_one_for_nothing(self):
        lists = (action_kinds.ALLOWED, action_kinds.FORBIDDEN, action_kinds.ALLOWED_OLD)
        self.assertEqual(sum(map(len, lists)), len(frozenset().union(*lists)))
        self.assertEqual(action_kinds.ALLOWED | action_kinds.FORBIDDEN, set(self.found))

    def test_the_log_is_written_only_through_the_engine(self):
        """Or a name could get in without passing ``record``, which the tests above follow."""
        written = [(module.name, called(call)) for module in self.kinds.modules.values() for call in ast.walk(module.tree)
                   if isinstance(call, ast.Call) and called(call) == "add" and ast.unparse(call.func).endswith("actions.add")]
        self.assertEqual(written, [("monitor", "add")])
        inserting = [path.name for path in PACKAGE.rglob("*.py") if "INTO actions" in path.read_text(encoding="utf-8")]
        self.assertEqual(inserting, ["actions.py"])

    def test_record_is_only_called_or_handed_on_as_record(self):
        """Or a call by another name could record a kind that the tests above don't see."""
        self.assertEqual(self.kinds.handed_on(), {})

    def test_the_control_bar_has_no_other_actions(self):
        tree = ast.parse(inspect.getsource(commands.action_command))
        compared = {item.value for node in ast.walk(tree) if isinstance(node, ast.Compare) and ast.unparse(node.left) == "name"
                    for item in ast.walk(node) if isinstance(item, ast.Constant)}
        self.assertEqual(compared, set(CONTROL_BAR))
        self.assertEqual(set(server.COMMAND_LABELS), compared - {"custom"})


class ActionPhraseTests(unittest.TestCase):
    """The History page says each kind in words (arakasi1/sm-elite#308): the table in web/js/history-phrases.js, as text."""

    def test_every_kind_has_a_phrase_and_no_phrase_is_for_nothing(self):
        script = (PACKAGE.parent / "web" / "js" / "history-phrases.js").read_text(encoding="utf-8")
        table = script.partition("const ACTION_PHRASES = {")[2].partition("\n};")[0]
        phrases = set(re.findall(r'^  "([^"]+)": "', table, re.MULTILINE))
        kinds = action_kinds.ALLOWED | action_kinds.ALLOWED_OLD | action_kinds.FORBIDDEN
        # One the schedule ran is said as the action it runs, unless it has words of its own.
        self.assertEqual({kind for kind in kinds if not {kind, kind.removeprefix("scheduled ")} & phrases}, set(),
                         "say it in ACTION_PHRASES")
        self.assertEqual(phrases - kinds, set(), "nothing is logged by these names")


class FindingNewKindsTests(unittest.TestCase):
    """That the search above would find a new kind: made-up modules, read as the package's are."""

    def kinds(self, source):
        module = object.__new__(Module)
        module.name = "server"  # whose names and helpers a made-up module may use
        module.tree = ast.parse(source)
        module.parents = {child: node for node in ast.walk(module.tree) for child in ast.iter_child_nodes(node)}
        return Kinds([module])

    def read(self, source):
        kinds = self.kinds(source)
        return set(kinds.recorded()), {expression for _module, _function, expression in kinds.unread}

    def test_a_new_name_is_found_however_it_gets_there(self):
        for source in (
            "def f(self): self.record(by, 'new', node=node)",
            "def f(engine): engine.record(user=by, action='new')",
            "def f(self):\n name = 'new'\n self.record(by, name)",
            "def f(self): self.tell('new')\ndef tell(self, name): self.record(by, name)",
            "def f(): g(1, 'new')\ndef g(a, name): h(name=name)\ndef h(name): record(by, name)",
            "def route(name):\n def handler(request): record(by, name)\n return handler\nx = route('new')",
            "def route(name, plan): record(by, name)\nx = {path: route(name, 1) for path, (name, _) in {'/': ('new', 2)}.items()}",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.read(source), ({"new"}, set()))
        self.assertEqual(self.read("def f(a): record(by, 'new' if a else 'newer')"), ({"new", "newer"}, set()))

    def test_a_record_that_goes_by_another_name_is_told(self):
        for source in (
            "def f(self):\n rec = self.record\n rec(by, 'new')",
            "def f(self): partial(self.record, by, 'new')()",
            "def f(self): getattr(self, 'record')(by, 'new')",
            "def f(engine): return Watch(engine.record)",
            "def f(engine): return Watch(write=engine.record)",
            "def f(self, record): self.write = record",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(self.kinds(source).handed_on()), 1)
        for source in ("def f(engine): return Watch(record=engine.record)", "def f(self, record): self.record = record",
                       "def f(record): record(by, 'known')", "def f(isp):\n record = isp.get()\n return record"):
            with self.subTest(source=source):
                self.assertEqual(self.kinds(source).handed_on(), {})

    def test_a_name_that_cannot_be_read_is_told(self):
        for expression in ("f'new {what}'", "what.lower()", "NAMES[what]", "self.name", "what + 's'", "what"):
            with self.subTest(expression=expression):
                self.assertEqual(self.read(f"def f(self, what): record(by, {expression})"), (set(), {expression}))
        self.assertEqual(self.read("def f():\n for name in names: record(by, name)"), (set(), {"name"}))
        self.assertEqual(self.read("def f():\n name = 'new'\n name, x = told()\n record(by, name)"), (set(), {"name"}))


if __name__ == "__main__":
    unittest.main()
