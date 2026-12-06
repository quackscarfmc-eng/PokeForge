# PokeForge — Project Files view (in-app file explorer)
#
# Browses the project's pokeemerald-expansion checkout — the ACTUAL folder
# on disk, also openable in the OS file explorer — so the whole demo
# project (expansion source + PokeForge patches + built ROM) is accessible
# in its entirety:
#
#   * lazy directory tree (huge trees like build/ load on demand),
#   * "patched" badge on every file that carries PokeForge marker blocks,
#   * text preview for source/JSON files,
#   * a quick file-name search across the whole checkout,
#   * "Open in file manager" reveals the folder with xdg-open & friends.

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List, Optional, Tuple

from ...services import projects as project_mgr
from ..theme import (BG, BORDER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2,
                     WARNING)
from ..widgets import PageHeader

# text extensions safe to preview
_TEXT_EXTS = {
    ".c", ".h", ".s", ".inc", ".txt", ".md", ".json", ".mk", ".ld", ".py",
    ".sh", ".ps1", ".bat", ".xml", ".ini", ".cfg", ".toml", ".yml", ".yaml",
    ".map", "", ".gitignore", ".jinja",
}
_PREVIEW_CAP = 400 * 1024          # preview at most 400 KB of a file
_SEARCH_CAP = 60_000               # walk at most 60k files when searching
_PATCH_MARKERS = ("// >>> PokeForge:", "// <<< PokeForge:", "/* PokeForge:")
# directories that are pure noise in the tree
_SKIP_DIRS = {".git"}
_DUMMY = "\u2026"                  # placeholder child while a node is closed


def _is_text_file(name: str) -> bool:
    ext = os.path.splitext(name)[1].lower()
    if ext in _TEXT_EXTS:
        return True
    return name in (".gitignore", ".gitattributes", "Makefile", "README",
                    "CHANGELOG", "INSTALL", "LICENSE")


def _human_size(n: Optional[int]) -> str:
    if n is None:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return "%d B" % n


class FilesView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        project = app.project or {}
        base = project.get("base_path") or ""

        PageHeader(
            self, "Project Files",
            "The project's pokeemerald-expansion base, exactly as it lives on "
            "disk - open it in your OS file explorer, browse it here, and see "
            "which files carry PokeForge patches.",
            actions=[
                ttk.Button(self, text="Open in file manager", style="Primary.TButton",
                           command=self.on_open_manager),
                ttk.Button(self, text="Refresh", command=self.on_refresh),
            ],
        ).pack(fill="x", padx=24, pady=(20, 8))

        if not base or not project_mgr.is_expansion_checkout(base):
            self._no_base_card(base)
            return

        self.base_path = base
        self._patched_cache: Dict[str, bool] = {}

        # search row
        search = tk.Frame(self, bg=BG)
        search.pack(fill="x", padx=24, pady=(0, 6))
        tk.Label(search, text="Find file:", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9)).pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.on_search())
        ttk.Entry(search, textvariable=self.search_var, width=42).pack(
            side="left", padx=(6, 8))
        self.search_hint = tk.Label(search, text="", bg=BG, fg=MUTED,
                                    font=("DejaVu Sans", 8))
        self.search_hint.pack(side="left")

        split = tk.Frame(self, bg=BG)
        split.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        split.grid_columnconfigure(0, weight=2)
        split.grid_columnconfigure(1, weight=3)
        split.grid_rowconfigure(0, weight=1)

        # left: tree + search results
        left = tk.Frame(split, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)
        tk.Label(left, text=os.path.basename(base.rstrip("/")) + "  (expansion base)",
                 bg=SURFACE, fg=FG, font=("DejaVu Sans", 10, "bold"),
                 anchor="w").grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 4))
        tk.Label(left, text=base, bg=SURFACE, fg=MUTED,
                 font=("DejaVu Sans", 7), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=10, pady=(24, 4))

        self.tree = ttk.Treeview(left, selectmode="browse",
                                 columns=("size", "note"), show="tree headings")
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("size", text="Size", anchor="w")
        self.tree.heading("note", text="", anchor="w")
        self.tree.column("#0", width=300, minwidth=180, stretch=True)
        self.tree.column("size", width=70, minwidth=60, stretch=False,
                         anchor="w")
        self.tree.column("note", width=70, minwidth=70, stretch=False, anchor="w")
        ysb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=1, column=0, sticky="nsew", padx=(8, 0), pady=(0, 8))
        ysb.grid(row=1, column=1, sticky="ns", pady=(0, 8))
        self.tree.tag_configure("dir", foreground=FG)
        self.tree.tag_configure("file", foreground="#c7cede")
        self.tree.tag_configure("patched", foreground=SUCCESS)
        self.tree.bind("<<TreeviewOpen>>", lambda e: self._on_open_node())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())

        # right: preview
        right = tk.Frame(split, bg=SURFACE, highlightthickness=1,
                         highlightbackground=BORDER)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)
        head = tk.Frame(right, bg=SURFACE)
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 2))
        self.file_label = tk.Label(head, text="Select a file to preview",
                                   bg=SURFACE, fg=FG, font=("DejaVu Sans", 10, "bold"),
                                   anchor="w")
        self.file_label.pack(fill="x")
        self.file_meta = tk.Label(head, text="", bg=SURFACE, fg=MUTED,
                                  font=("DejaVu Sans", 8), anchor="w")
        self.file_meta.pack(fill="x")
        btns = tk.Frame(right, bg=SURFACE)
        btns.grid(row=0, column=0, sticky="ne", padx=10, pady=(8, 2))
        ttk.Button(btns, text="Copy path", width=10,
                   command=self.on_copy_path).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Diff", width=6,
                   command=self.on_show_diff).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Reveal", width=8,
                   command=self.on_reveal).pack(side="left")

        self.preview = tk.Text(right, bg="#101318", fg="#d8dee9", relief="flat",
                               font=("DejaVu Sans Mono", 8), wrap="none",
                               state="disabled", undo=False)
        pysb = ttk.Scrollbar(right, orient="vertical", command=self.preview.yview)
        pxsb = ttk.Scrollbar(right, orient="horizontal", command=self.preview.xview)
        self.preview.configure(yscrollcommand=pysb.set, xscrollcommand=pxsb.set)
        self.preview.grid(row=1, column=0, sticky="nsew", padx=(10, 0), pady=(0, 10))
        pysb.grid(row=1, column=1, sticky="ns", pady=(0, 10))
        pxsb.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.preview.tag_configure("marker", foreground=SUCCESS)
        self.preview.tag_configure("muted", foreground=MUTED)
        self.preview.tag_configure("hotline", background="#3d2b12", foreground=WARNING)

        self._populate_root()
        self._populate_patched_summary()

        # F0.1 error-to-source jump: the app may have asked us to open a
        # specific file (and line) before this view was created
        target = getattr(self.app, "_reveal_target", None)
        if target:
            self.app._reveal_target = None
            rel, line = target
            full = os.path.join(self.base_path, rel) if rel else ""
            if full and os.path.isfile(full):
                self.after(80, lambda: self.navigate_to(full, line))

    # ------------------------------------------------------------------ no base

    def _no_base_card(self, base: str):
        card = tk.Frame(self, bg=SURFACE, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        tk.Label(card, text="No expansion checkout bound", bg=SURFACE, fg=FG,
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w", padx=16,
                                                        pady=(16, 4))
        tk.Label(card, text=("This project has no pokeemerald-expansion base, so "
                             "there are no project files to browse.%s\n\n"
                             "Bind the shipped Axolote Demo Hack folder (or any "
                             "expansion checkout) in Settings, or when running the "
                             "smart build."
                             % ("\nConfigured path: %s" % base if base else "")),
                 bg=SURFACE, fg=MUTED, font=("DejaVu Sans", 9), wraplength=640,
                 justify="left").pack(anchor="w", padx=16, pady=(0, 16))
        ttk.Button(card, text="Open Settings", style="Primary.TButton",
                   command=lambda: self.app.show_view("settings")).pack(
            anchor="w", padx=16, pady=(0, 16))

    # ------------------------------------------------------------------ tree

    def _populate_root(self):
        for iid in self.tree.get_children(""):
            self.tree.delete(iid)
        try:
            entries = sorted(os.scandir(self.base_path),
                             key=lambda e: (not e.is_dir(), e.name.lower()))
        except OSError:
            return
        for entry in entries:
            if entry.name in _SKIP_DIRS:
                continue
            self._insert_node("", entry.path, entry.name,
                              entry.is_dir(follow_symlinks=False),
                              self._entry_size(entry))

    def _entry_size(self, entry: os.DirEntry) -> Optional[int]:
        try:
            return entry.stat(follow_symlinks=False).st_size
        except OSError:
            return None

    def _insert_node(self, parent: str, path: str, name: str, is_dir: bool,
                     size: Optional[int]) -> str:
        patched = (not is_dir) and self._is_patched(path)
        tags = []
        note = ""
        if is_dir:
            tags.append("dir")
        elif patched:
            tags.append("patched")
            note = "PokeForge"
        iid = self.tree.insert(parent, "end", text=name, open=False, tags=tags,
                               values=(_human_size(size) if not is_dir else "",
                                       note))
        if is_dir:
            self.tree.insert(iid, "end", text=_DUMMY, open=False)
        return iid

    def _on_open_node(self):
        """Lazy-load a directory the first time it is expanded."""
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        children = self.tree.get_children(iid)
        if len(children) == 1 and self.tree.item(children[0], "text") == _DUMMY:
            self.tree.delete(children[0])
            path = self._path_of(iid)
            try:
                entries = sorted(os.scandir(path),
                                 key=lambda e: (not e.is_dir(), e.name.lower()))
            except OSError:
                return
            for entry in entries:
                if entry.name in _SKIP_DIRS:
                    continue
                self._insert_node(iid, entry.path, entry.name,
                                  entry.is_dir(follow_symlinks=False),
                                  self._entry_size(entry))

    def _path_of(self, iid: str) -> str:
        parts = [self.tree.item(iid, "text")]
        parent = self.tree.parent(iid)
        while parent:
            parts.append(self.tree.item(parent, "text"))
            parent = self.tree.parent(parent)
        return os.path.join(self.base_path, *reversed(parts))

    def _is_patched(self, path: str) -> bool:
        cached = self._patched_cache.get(path)
        if cached is not None:
            return cached
        result = False
        try:
            with open(path, "rb") as f:
                head = f.read(_PREVIEW_CAP)
            result = any(m.encode("utf-8") in head for m in _PATCH_MARKERS)
        except OSError:
            result = False
        self._patched_cache[path] = result
        return result

    def _populate_patched_summary(self):
        """Quick banner: how many of the well-known patch targets are
        currently patched (cheap, no full-tree walk)."""
        targets = [
            "include/constants/species.h", "include/constants/moves.h",
            "include/constants/pokemon.h", "include/constants/abilities.h",
            "include/constants/items.h", "include/constants/battle.h",
            "src/data/moves_info.h", "src/data/types_info.h",
            "src/data/abilities.h", "src/data/items.h",
            "src/data/pokemon/species_info.h", "src/pokemon.c",
            "src/starter_choose.c", "src/data/trainers.party",
            "src/data/wild_encounters.json",
            "src/data/pokemon/species_info/custom_pokeforge.h",
        ]
        patched = [t for t in targets
                   if os.path.isfile(os.path.join(self.base_path, t))
                   and self._is_patched(os.path.join(self.base_path, t))]
        note = ("%d PokeForge-patched file(s) in this checkout (green in the "
                "tree)" % len(patched)) if patched else \
               "No PokeForge patches found in this checkout yet"
        self.file_meta.configure(text=note)

    # ------------------------------------------------------------------ F0.1 navigate

    def navigate_to(self, path: str, line: int = 0) -> bool:
        """Select `path` in the tree (expanding ancestors), load the preview
        and highlight `line`. Returns True when the file was found."""
        try:
            rel = os.path.relpath(path, self.base_path)
        except ValueError:
            return False
        parts = rel.split(os.sep)
        iid = ""
        for i, part in enumerate(parts):
            child = None
            for c in self.tree.get_children(iid):
                if self.tree.item(c, "text") == part:
                    child = c
                    break
            if child is None:
                return False
            iid = child
            if i < len(parts) - 1:
                self.tree.item(iid, open=True)
                self._on_open_node()
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.tree.focus(iid)
        self._on_select()
        if line and line > 0:
            self.after(60, lambda: self._highlight_line(line))
        return True

    def _highlight_line(self, line: int):
        """Scroll the preview to `line` and highlight the offending region."""
        self.preview.tag_remove("hotline", "1.0", "end")
        try:
            last = int(self.preview.index("end-1c").split(".")[0])
        except (ValueError, AttributeError):
            return
        if line > last:
            return
        start = "%d.0" % line
        end = "%d.end" % line
        self.preview.tag_add("hotline", start, end)
        self.preview.mark_set("insert", start)
        self.preview.see(start)
        self.file_meta.configure(text=self.file_meta.cget("text") + "   |   line %d highlighted" % line)

    # ------------------------------------------------------------------ preview

    def _on_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        iid = sel[0]
        path = self._path_of(iid)
        values = self.tree.item(iid, "values")
        size_note = values[0] if values else ""
        if os.path.isdir(path):
            self.file_label.configure(text=os.path.basename(path) + "/")
            self.file_meta.configure(text="directory - %s" % path)
            self._set_preview("(directory)", muted=True)
            return
        name = os.path.basename(path)
        self.file_label.configure(text=name)
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        patched = self._is_patched(path)
        self.file_meta.configure(text="%s  -  %s%s" % (
            path, _human_size(size), "  -  PokeForge-patched" if patched else ""))
        if not _is_text_file(name):
            self._set_preview("(binary file - not previewable: %s)"
                              % (os.path.splitext(name)[1] or "no extension"),
                              muted=True)
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read(_PREVIEW_CAP)
        except OSError as e:
            self._set_preview("(could not read: %s)" % e, muted=True)
            return
        self._set_preview(text, patched=patched)

    def _set_preview(self, text: str, muted: bool = False, patched: bool = False):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if muted:
            self.preview.insert("1.0", text, "muted")
        else:
            # highlight PokeForge marker lines
            lines = text.split("\n")
            tag_starts: List[str] = []
            for i, line in enumerate(lines, 1):
                if "PokeForge" in line and (">>>" in line or "<<<" in line):
                    tag_starts.append("%d.0" % i)
            self.preview.insert("1.0", text)
            for start in tag_starts:
                self.preview.tag_add("marker", start, start + " lineend")
        self.preview.configure(state="disabled")

    # ------------------------------------------------------------------ search

    def on_search(self, *_args):
        q = self.search_var.get().strip().lower()
        if len(q) < 2:
            self.search_hint.configure(text="")
            return
        hits: List[str] = []
        try:
            count = 0
            for root, dirs, files in os.walk(self.base_path):
                dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
                for name in files:
                    count += 1
                    if count > _SEARCH_CAP:
                        raise StopIteration
                    if q in name.lower():
                        hits.append(os.path.join(root, name))
                if len(hits) >= 200:
                    break
        except StopIteration:
            pass
        self.search_hint.configure(text="%d match(es)" % len(hits))
        self._search_hits = hits[:200]
        self._show_search_hits()

    def _show_search_hits(self):
        """Select the first hit in the tree by expanding its ancestors."""
        if not getattr(self, "_search_hits", None):
            return
        target = self._search_hits[0]
        rel = os.path.relpath(target, self.base_path)
        parts = rel.split(os.sep)
        iid = ""
        for i, part in enumerate(parts):
            child = None
            for c in self.tree.get_children(iid):
                if self.tree.item(c, "text") == part:
                    child = c
                    break
            if child is None:
                # not loaded yet - give up silently (user can expand manually)
                self.file_label.configure(text=os.path.basename(target))
                self.file_meta.configure(text=target)
                return
            iid = child
            if i < len(parts) - 1:
                self.tree.item(iid, open=True)
                self._on_open_node()
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.tree.focus(iid)

    # ------------------------------------------------------------------ actions

    def _open_path_in_manager(self, path: str) -> bool:
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            return True
        except OSError:
            return False

    def on_open_manager(self):
        if not getattr(self, "base_path", ""):
            return
        if not self._open_path_in_manager(self.base_path):
            self.app.toast("Could not open the file manager", "error")
        else:
            self.app.toast("Opened %s in the file manager" % self.base_path,
                           "success")

    def on_reveal(self):
        sel = self.tree.selection()
        if not sel:
            self.on_open_manager()
            return
        path = self._path_of(sel[0])
        if not os.path.isdir(path):
            path = os.path.dirname(path)
        if not self._open_path_in_manager(path):
            self.app.toast("Could not open the file manager", "error")

    def on_copy_path(self):
        sel = self.tree.selection()
        if not sel:
            return
        path = self._path_of(sel[0])
        self.clipboard_clear()
        self.clipboard_append(path)
        self.app.toast("Path copied", "success")

    def on_show_diff(self):
        """F4.2 diff viewer: unified diff of the selected patched file against
        its git HEAD version (marker-aware highlight in the dialog)."""
        import difflib
        sel = self.tree.selection()
        if not sel:
            return
        path = self._path_of(sel[0])
        if not os.path.isfile(path):
            self.app.toast("Select a file first", "info")
            return
        rel = os.path.relpath(path, self.base_path)
        old_text = None
        if os.path.isdir(os.path.join(self.base_path, ".git")):
            try:
                proc = subprocess.run(["git", "show", "HEAD:%s" % rel],
                                      cwd=self.base_path, capture_output=True,
                                      text=True, timeout=30)
                if proc.returncode == 0:
                    old_text = proc.stdout
            except (OSError, subprocess.TimeoutExpired):
                old_text = None
        if old_text is None:
            self.app.toast("No git baseline for %s - not a tracked file" % rel,
                           "info")
            return
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                new_text = f.read()
        except OSError as e:
            self.app.toast("Could not read file: %s" % e, "error")
            return
        diff_lines = list(difflib.unified_diff(
            old_text.splitlines(), new_text.splitlines(),
            fromfile="HEAD/%s" % rel, tofile="working/%s" % rel, lineterm=""))
        win = tk.Toplevel(self)
        win.title("Diff - %s" % rel)
        win.configure(bg=BG)
        win.geometry("860x600")
        text = tk.Text(win, bg="#101318", fg="#d8dee9", relief="flat",
                       font=("DejaVu Sans Mono", 8), wrap="none")
        ysb = ttk.Scrollbar(win, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=ysb.set)
        text.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        text.tag_configure("add", foreground=SUCCESS)
        text.tag_configure("del", foreground=DANGER)
        text.tag_configure("meta", foreground=MUTED)
        text.tag_configure("marker", foreground=WARNING)
        for line in diff_lines:
            if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                text.insert("end", line + "\n", "meta")
            elif line.startswith("+"):
                text.insert("end", line + "\n", "add")
            elif line.startswith("-"):
                text.insert("end", line + "\n", "del")
            else:
                tag = "marker" if "PokeForge" in line and (">>>" in line or "<<<" in line) else ()
                text.insert("end", line + "\n", tag or ())
        text.configure(state="disabled")
        if not diff_lines:
            text.configure(state="normal")
            text.insert("1.0", "(no difference against git HEAD)")
            text.configure(state="disabled")

    def on_refresh(self):
        self._patched_cache.clear()
        self._populate_root()
        if hasattr(self, "file_meta"):
            self._populate_patched_summary()
        self.app.toast("File tree refreshed", "success")
