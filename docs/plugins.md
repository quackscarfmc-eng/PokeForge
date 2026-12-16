# Plugins (PF-036)

PokeForge can be extended without forking: drop a Python file into the
plugins directory and it is loaded at startup.

## Where plugins live

- `~/.local/share/pokeforge/plugins/*.py` (user scope), or
- any directory listed in `POKEFORGE_PLUGIN_PATH` (colon-separated).

## Writing a plugin

```python
# ~/.local/share/pokeforge/plugins/my_rules.py

PLUGIN = {
    "name": "My House Rules",
    "version": "1.0",
    "author": "you",
    "description": "Extra validation + a custom Mechanics-Lab op",
}

def register(reg):
    # extra validation rules — appended to every change plan
    @reg.hook("validate_entity")
    def no_absurd_power(kind, data):
        issues = []
        if kind == "move" and int(data.get("power") or 0) > 500:
            issues.append("error: power above 500 is not balanced")
        if kind == "species" and not (data.get("description") or "").strip():
            issues.append("warning: every species deserves a dex entry")
        return issues

    # observe finished builds (e.g. notify another tool)
    @reg.hook("on_build_done")
    def on_build(result):
        if result.get("ok"):
            print("build OK:", result.get("rom", {}).get("path"))

    # extra operations in the Mechanics Lab
    reg.register_op("my_custom_op", {
        "label": "My custom op",
        "kinds": ["move_effect", "ability"],
        "description": "Does something the built-in library cannot",
        "params": {"strength": {"type": "int", "min": 1, "max": 10,
                                "default": 5}},
    })
```

## Available hooks

| hook | called with | notes |
| --- | --- | --- |
| `validate_entity` | `(kind, data)` → list of issue strings | prefix `error:` to block a plan; anything else is a warning |
| `on_build_done` | `(result_dict)` | after every smart build |
| `on_entity_saved` | `(kind, data)` | after every entity save |
| `on_plan_created` | `(plan_dict)` | after every plan is built |

## The safety contract

- **Plugins never receive the Database object** — only the data passed to
  the hook and the registry API.
- **A raising hook is quarantined, never fatal**: the error is recorded in
  the registry (visible in Settings → External tools & plugins) and
  remaining plugins still run.
- **A crashing `register()` quarantines the whole plugin** with its
  traceback in the Settings view.
- Hooks are skipped during undo replay and inside transactions' atomic
  phases, so a plugin can never observe half-applied state.

## Managing plugins

Settings → **External tools & plugins** lists every loaded plugin with its
hooks, and every quarantined plugin with its error. Remove a plugin by
deleting its file.
