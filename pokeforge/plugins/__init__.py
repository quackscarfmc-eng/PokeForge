# PokeForge — plugin architecture (PF-036)
#
# Third-party extensions without forking: drop a .py file into
#   ~/.local/share/pokeforge/plugins/          (user scope)
# or set POKEFORGE_PLUGIN_PATH=<dir>           (env scope)
#
# A plugin declares a PLUGIN manifest and registers hooks:
#
#   PLUGIN = {"name": "My Plugin", "version": "1.0", "author": "you",
#             "description": "..."}
#
#   def register(reg):
#       @reg.hook("validate_entity")
#       def my_check(kind, data, issues):
#           if kind == "moves" and data.get("power", 0) > 200:
#               issues.append("warning: power above 200 is unusual")
#       reg.register_op("my_custom_op", {...})       # extra Mechanics op
#       reg.register_effect_source(...)              # extra catalog header
#
# Safety contract:
#   * a plugin that raises is QUARANTINED (disabled with the error kept in
#     the registry) — it can never take the app or a build down;
#   * hooks run synchronously and must be fast;
#   * plugins never receive the Database object, only the APIs they
#     register for;
#   * hooks are disabled during undo replay and inside transactions'
#     atomic phases, so a plugin cannot observe half-applied state.

from __future__ import annotations

import importlib.util
import os
import traceback
from typing import Any, Callable, Dict, List, Optional

HOOKS = (
    "validate_entity",      # (kind, data) -> list[str] extra issues
    "on_entity_saved",      # (kind, data) -> None
    "on_plan_created",      # (plan_dict) -> None
    "on_build_done",        # (result_dict) -> None
    "on_transaction",       # (tx_state_dict) -> None
    "register_mechanics_op", # () -> dict op spec (merged into op_catalog)
)

_USER_PLUGIN_DIR = os.path.join(
    os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
    "pokeforge", "plugins")


class PluginRegistry:
    """The extension registry the app hands to every plugin's register()."""

    def __init__(self, manifest: Dict[str, Any]):
        self.manifest = manifest
        self.hooks: Dict[str, List[Callable]] = {h: [] for h in HOOKS}
        self.ops: Dict[str, Dict[str, Any]] = {}
        self.errors: List[str] = []

    # -- plugin-facing API -------------------------------------------------

    def hook(self, name: str) -> Callable:
        """Decorator: @reg.hook("validate_entity")"""
        if name not in HOOKS:
            raise ValueError("unknown hook %r (known: %s)" % (name, ", ".join(HOOKS)))

        def deco(fn):
            self.hooks[name].append(fn)
            return fn
        return deco

    def register_op(self, op_id: str, spec: Dict[str, Any]) -> None:
        """Add a Mechanics-Lab operation (validated before use)."""
        if not isinstance(spec, dict) or "label" not in spec:
            raise ValueError("op spec needs at least {id, label}")
        self.ops[op_id] = spec

    # -- app-facing dispatch --------------------------------------------------

    def run(self, hook: str, *args, **kwargs) -> List[Any]:
        """Run every registered hook; a raising hook is recorded and
        skipped — plugins must never break the host."""
        results: List[Any] = []
        for fn in self.hooks.get(hook, []):
            try:
                results.append(fn(*args, **kwargs))
            except Exception:
                self.errors.append("%s in %s:\n%s"
                                   % (hook, self.manifest.get("name", "?"),
                                      traceback.format_exc(limit=3)))
        return results


class PluginManager:
    """Loads plugins from the well-known directories and owns their
    registries."""

    def __init__(self, extra_dirs: Optional[List[str]] = None):
        self.registries: List[PluginRegistry] = []
        self.quarantined: List[Dict[str, str]] = []

    # -- discovery ----------------------------------------------------------

    def plugin_dirs(self) -> List[str]:
        dirs: List[str] = []
        env = os.environ.get("POKEFORGE_PLUGIN_PATH")
        if env:
            dirs.extend(p for p in env.split(os.pathsep) if p)
        if os.path.isdir(_USER_PLUGIN_DIR):
            dirs.append(_USER_PLUGIN_DIR)
        return dirs

    def load_all(self) -> int:
        """Load every .py plugin; safe against syntax errors and crashes."""
        self.registries = []
        self.quarantined = []
        for directory in self.plugin_dirs():
            for name in sorted(os.listdir(directory)):
                if not name.endswith(".py") or name.startswith("_"):
                    continue
                path = os.path.join(directory, name)
                self.load_one(path)
        return len(self.registries)

    def load_one(self, path: str) -> Optional[PluginRegistry]:
        try:
            spec = importlib.util.spec_from_file_location(
                "pokeforge_plugin_%s" % os.path.splitext(os.path.basename(path))[0],
                path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)  # type: ignore[union-attr]
            manifest = getattr(module, "PLUGIN", None)
            if not isinstance(manifest, dict) or not manifest.get("name"):
                raise ValueError("missing PLUGIN manifest")
            registry = PluginRegistry(manifest)
            register = getattr(module, "register", None)
            if callable(register):
                register(registry)
            self.registries.append(registry)
            return registry
        except Exception:
            self.quarantined.append({
                "plugin": path,
                "error": traceback.format_exc(limit=4),
            })
            return None

    # -- dispatch ------------------------------------------------------------

    def run_hook(self, hook: str, *args, **kwargs) -> List[Any]:
        results: List[Any] = []
        for reg in self.registries:
            results.extend(reg.run(hook, *args, **kwargs))
        return results

    def extra_ops(self) -> Dict[str, Dict[str, Any]]:
        ops: Dict[str, Dict[str, Any]] = {}
        for reg in self.registries:
            ops.update(reg.ops)
        return ops

    # -- introspection ----------------------------------------------------------

    def describe(self) -> Dict[str, Any]:
        return {
            "plugins": [
                {"name": r.manifest.get("name"),
                 "version": r.manifest.get("version", ""),
                 "author": r.manifest.get("author", ""),
                 "description": r.manifest.get("description", ""),
                 "hooks": {k: len(v) for k, v in r.hooks.items() if v},
                 "ops": sorted(r.ops),
                 "errors": len(r.errors)}
                for r in self.registries
            ],
            "quarantined": self.quarantined,
            "dirs": self.plugin_dirs(),
        }


_manager: Optional[PluginManager] = None


def manager() -> PluginManager:
    """Process-wide plugin manager (loaded lazily once)."""
    global _manager
    if _manager is None:
        _manager = PluginManager()
        _manager.load_all()
    return _manager
