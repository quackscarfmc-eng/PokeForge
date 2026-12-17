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
#       def my_check(kind, data):
#           # kind is the SINGULAR entity kind ("move", "species", ...)
#           if kind == "move" and data.get("power", 0) > 200:
#               return ["warning: power above 200 is unusual"]
#           return []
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
        # PF-106: structured per-plugin failure records (consumed by the
        # apply engine + the plan UI: a failed validation hook marks the
        # plan's validation as DEGRADED)
        self.failures: List[Dict[str, Any]] = []
        self.quarantined_hooks: List[Dict[str, Any]] = []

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
        """Run every registered hook; a raising hook is recorded,
        QUARANTINED (removed from dispatch for the rest of the session) and
        reported through `failures` — plugins must never break the host,
        but a failed validation rule is DEGRADED, never invisible (PF-106).
        """
        results: List[Any] = []
        for fn in list(self.hooks.get(hook, [])):
            try:
                results.append(fn(*args, **kwargs))
            except Exception as e:
                tb_text = traceback.format_exc(limit=3)
                self.errors.append("%s in %s:\n%s" % (hook, self.manifest.get("name", "?"), tb_text))
                # quarantine: disable THIS hook for the rest of the session
                try:
                    self.hooks[hook].remove(fn)
                except ValueError:
                    pass
                self.failures.append({
                    "plugin": self.manifest.get("name", "?"),
                    "version": str(self.manifest.get("version", "")),
                    "validation_critical": bool(self.manifest.get("validation_critical")),
                    "hook": hook,
                    "error": "%s: %s" % (type(e).__name__, e),
                    "traceback": tb_text,
                })
        return results


class PluginManager:
    """Loads plugins from the well-known directories and owns their
    registries."""

    def __init__(self, extra_dirs: Optional[List[str]] = None):
        self.registries: List[PluginRegistry] = []
        self.quarantined: List[Dict[str, str]] = []
        # PF-106: every failure (load-time + hook-run-time), structured
        self.load_failures: List[Dict[str, Any]] = []

    def plugin_failures(self) -> List[Dict[str, Any]]:
        """All plugin failures from THIS session (load + hook), for plan
        degradation reporting (PF-106)."""
        out: List[Dict[str, Any]] = list(self.load_failures)
        for reg in self.registries:
            out.extend(reg.failures)
        return out

    def reset(self) -> None:
        """Forget everything (used by tests + the Settings reload button)."""
        self.registries = []
        self.quarantined = []
        self.load_failures = []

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
        self.load_failures = []
        for directory in self.plugin_dirs():
            # a stale POKEFORGE_PLUGIN_PATH (or a removed user dir) must
            # never take the app down: plugins are optional
            if not os.path.isdir(directory):
                continue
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
        except Exception as e:
            self.quarantined.append({
                "plugin": path,
                "error": traceback.format_exc(limit=4),
            })
            self.load_failures.append({
                "plugin": os.path.basename(path),
                "version": "",
                "validation_critical": False,
                "hook": "load",
                "error": "%s: %s" % (type(e).__name__, e),
                "traceback": traceback.format_exc(limit=4),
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
            "failures": self.plugin_failures(),
            "dirs": self.plugin_dirs(),
        }


_manager: Optional[PluginManager] = None
_manager_env: Optional[str] = None


def manager() -> PluginManager:
    """Process-wide plugin manager.

    Created lazily once, but RELOADED whenever POKEFORGE_PLUGIN_PATH
    changes: tests swap plugin sets in one process, and the Settings "reload
    plugins" action can too. Without this, a manager bootstrapped before the
    variable was set would silently keep running with zero plugins — a
    validate_entity rule the user believes is active would be skipped
    invisibly (exactly what PF-106 forbids)."""
    global _manager, _manager_env
    env = os.environ.get("POKEFORGE_PLUGIN_PATH") or ""
    if _manager is None or _manager_env != env:
        _manager = PluginManager()
        _manager.load_all()
        _manager_env = env
    return _manager


def reset_manager() -> None:
    """Forget the cached manager + its env snapshot (Settings reload)."""
    global _manager, _manager_env
    _manager = None
    _manager_env = None
