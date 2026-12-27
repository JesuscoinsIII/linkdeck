"""Tool registry.

A tool is one module in linkdeck/tools that defines `TOOL = Tool(...)`.
It is picked up automatically: no list to edit. See CONTRIBUTING.md.
"""
import importlib
import pkgutil
from dataclasses import dataclass, field

from flask import Blueprint

from . import shell


@dataclass
class Tool:
    id: str                      # url prefix and blueprint name: /<id>/
    title: str
    icon: str                    # one emoji
    summary: str                 # one line for the home page
    blueprint: Blueprint
    order: int = 50              # position in the menu, low first
    needs: list = field(default_factory=list)       # programs it cannot work without
    optional: list = field(default_factory=list)    # programs that add features

    def missing(self):
        return [p for p in self.needs if not shell.have(p)]

    def missing_optional(self):
        return [p for p in self.optional if not shell.have(p)]


def discover():
    from . import tools as package
    found = []
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module("%s.%s" % (package.__name__, info.name))
        tool = getattr(module, "TOOL", None)
        if isinstance(tool, Tool):
            found.append(tool)
    return sorted(found, key=lambda t: (t.order, t.title))
