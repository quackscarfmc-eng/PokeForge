# PokeForge — project picker + new project wizard
# The integrated project manager: projects can be created on top of a fresh
# clone of the latest pokeemerald-expansion, an existing local checkout, or
# started blank. Mirrors web app project-picker.tsx plus the new clone flow.

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

from ..services import projects as project_mgr
from ..ui import theme
from ..ui.theme import BG, BORDER, DANGER, FG, MUTED, PRIMARY, SUCCESS, SURFACE, SURFACE_2, WARNING
from ..ui.widgets import PokeballIcon, PageHeader, ConfirmDialog, empty_state


class ProjectPickerView(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=BG)
        self.app = app
        header = PageHeader(
            self, "Projects",
            "Pick a project to work on, or create a new one based on the latest pokeemerald-expansion.",
            actions=[ttk.Button(self, text="+ New project...", style="Primary.TButton",
                                command=lambda: NewProjectWizard(app, app))],
        )
        header.pack(fill="x", padx=24, pady=(20, 12))

        self.list_wrap = tk.Frame(self, bg=BG)
        self.list_wrap.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        self.refresh()

    def refresh(self):
        for w in self.list_wrap.winfo_children():
            w.destroy()
        projects = self.app.db.list_projects()
        if not projects:
            es = empty_state(
                self.list_wrap,
                "No projects yet",
                "Create your first project — you can clone the latest pokeemerald-expansion "
                "straight from GitHub, use an existing local checkout, or start blank.",
            )
            es.pack(fill="both", expand=True)
            return

        for p in projects:
            counts = self.app.db.project_counts(p["id"])
            total = (counts["species"] + counts["moves"] + counts["types"] +
                     counts["abilities"] + counts["items"] + counts["statuses"] +
                     counts["encounters"] + counts["trainers"])
            card = theme.card(self.list_wrap)
            card.pack(fill="x", pady=6)

            row = tk.Frame(card, bg=SURFACE)
            row.pack(fill="x", padx=16, pady=12)
            PokeballIcon(row, 30).pack(side="left", padx=(0, 12))

            info = tk.Frame(row, bg=SURFACE)
            info.pack(side="left", fill="x", expand=True)
            name_row = tk.Frame(info, bg=SURFACE)
            name_row.pack(anchor="w")
            tk.Label(name_row, text=p["name"], bg=SURFACE, fg=FG,
                     font=("DejaVu Sans", 12, "bold")).pack(side="left")
            if p.get("expansion_version"):
                tk.Label(name_row, text="  expansion %s" % p["expansion_version"],
                         bg=SURFACE, fg=PRIMARY, font=("DejaVu Sans", 8, "bold")).pack(side="left")
            desc = p.get("description") or "No description"
            tk.Label(info, text=desc, bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 9)).pack(anchor="w")
            stats = ("%d Pokémon · %d moves · %d types · %d abilities · %d items · "
                     "%d statuses · %d encounters · %d trainers" % (
                         counts["species"], counts["moves"], counts["types"],
                         counts["abilities"], counts["items"], counts["statuses"],
                         counts["encounters"], counts["trainers"]))
            tk.Label(info, text=stats, bg=SURFACE, fg=MUTED,
                     font=("DejaVu Sans", 8)).pack(anchor="w")

            actions = tk.Frame(row, bg=SURFACE)
            actions.pack(side="right")
            ttk.Button(actions, text="Open", style="Primary.TButton",
                       command=lambda pid=p["id"]: self.app.set_project(pid)).pack(side="left")
            ttk.Button(actions, text="Delete", style="Danger.TButton",
                       command=lambda pid=p["id"], pn=p["name"]: self._delete(pid, pn)
                       ).pack(side="left", padx=(6, 0))

    def _delete(self, project_id: str, name: str):
        ConfirmDialog(
            self, "Delete project?",
            'This permanently deletes "%s" and ALL its custom content and backups. '
            "This cannot be undone." % name,
            confirm_label="Delete forever", destructive=True,
            on_confirm=lambda: self._do_delete(project_id),
        )

    def _do_delete(self, project_id: str):
        self.app.db.delete_project(project_id)
        if self.app.current_project_id == project_id:
            self.app.current_project_id = None
        self.app.toast("Project deleted", "success")
        self.refresh()
        self.app._refresh_topbar()


class NewProjectWizard(tk.Toplevel):
    """3 ways to create a project:
    1. Clone the latest pokeemerald-expansion from GitHub (master or release tag)
    2. Use an existing local checkout
    3. Start blank (no checkout; record-only mode)
    """

    def __init__(self, app, parent):
        super().__init__(parent)
        self.title("New project")
        self.configure(bg=BG)
        self.app = app
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.geometry("640x620")

        container = tk.Frame(self, bg=BG, padx=20, pady=16)
        container.pack(fill="both", expand=True)
        tk.Label(container, text="New project", bg=BG, fg=FG,
                 font=("DejaVu Sans", 16, "bold")).pack(anchor="w")
        tk.Label(container, text="Base every project on the latest pokeemerald-expansion.",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 9)).pack(anchor="w", pady=(2, 14))

        # --- shared fields ---
        tk.Label(container, text="Project name", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.name_var = tk.StringVar(value="My Emerald Hack")
        ttk.Entry(container, textvariable=self.name_var, width=44).pack(anchor="w", pady=(2, 10))

        tk.Label(container, text="Description (optional)", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.desc_var = tk.StringVar()
        ttk.Entry(container, textvariable=self.desc_var, width=44).pack(anchor="w", pady=(2, 10))

        # F4.1 project template picker
        from ..services.templates import TEMPLATES
        tk.Label(container, text="Content template", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        self.template_var = tk.StringVar(value="Empty project")
        template_row = tk.Frame(container, bg=BG)
        template_row.pack(fill="x", pady=(2, 14))
        self.template_combo = ttk.Combobox(
            template_row, textvariable=self.template_var, state="readonly",
            width=24, values=list(TEMPLATES.keys()))
        self.template_combo.pack(side="left")
        self.template_note = tk.Label(template_row, text="", bg=BG, fg=MUTED,
                                      font=("DejaVu Sans", 8))
        self.template_note.pack(side="left", padx=(10, 0))

        def _template_note(*_args):
            self.template_note.configure(
                text=TEMPLATES.get(self.template_var.get(), {}).get("description", ""))
        self.template_combo.bind("<<ComboboxSelected>>", _template_note)
        _template_note()

        # --- mode selection ---
        self.mode = tk.StringVar(value="clone")
        modes = tk.Frame(container, bg=BG)
        modes.pack(fill="x")
        for text, value in [
            ("Clone latest pokeemerald-expansion", "clone"),
            ("Use existing local checkout", "existing"),
            ("Start blank (code export only)", "blank"),
        ]:
            ttk.Radiobutton(modes, text=text, value=value, variable=self.mode,
                            command=self._on_mode).pack(anchor="w", pady=2)

        # --- clone options ---
        self.clone_frame = tk.Frame(container, bg=BG)
        tk.Label(self.clone_frame, text="Clone into folder", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        path_row = tk.Frame(self.clone_frame, bg=BG)
        path_row.pack(fill="x", pady=(2, 4))
        default_dir = os.path.join(os.path.expanduser("~"), "PokeForgeProjects",
                                   self.name_var.get().replace(" ", "_") or "expansion")
        self.clone_dir_var = tk.StringVar(value=default_dir)
        ttk.Entry(path_row, textvariable=self.clone_dir_var, width=46).pack(side="left",
                                                                            fill="x", expand=True)
        ttk.Button(path_row, text="Browse...", command=self._browse_clone_dir).pack(side="left", padx=(6, 0))

        ref_row = tk.Frame(self.clone_frame, bg=BG)
        ref_row.pack(fill="x", pady=(4, 0))
        tk.Label(ref_row, text="Version", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(side="left")
        self.ref_var = tk.StringVar(value=project_mgr.EXPANSION_DEFAULT_REF + "  (latest)")
        self.ref_combo = ttk.Combobox(ref_row, textvariable=self.ref_var, width=30,
                                      state="readonly",
                                      values=[project_mgr.EXPANSION_DEFAULT_REF + "  (latest)"])
        self.ref_combo.pack(side="left", padx=(6, 0))
        ttk.Button(ref_row, text="Fetch release tags...", command=self._fetch_tags).pack(
            side="left", padx=(6, 0))
        tk.Label(self.clone_frame,
                 text="Cloning downloads ~1 GB of history with a shallow clone it is far smaller.\n"
                      "Requires git and an internet connection.",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", pady=(6, 0))

        # --- existing options ---
        self.existing_frame = tk.Frame(container, bg=BG)
        tk.Label(self.existing_frame, text="Checkout folder", bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        ex_row = tk.Frame(self.existing_frame, bg=BG)
        ex_row.pack(fill="x", pady=(2, 0))
        self.existing_var = tk.StringVar()
        ttk.Entry(ex_row, textvariable=self.existing_var, width=46).pack(side="left",
                                                                         fill="x", expand=True)
        ttk.Button(ex_row, text="Browse...", command=self._browse_existing).pack(side="left", padx=(6, 0))
        tk.Label(self.existing_frame,
                 text="A folder containing a pokeemerald-expansion checkout "
                      "(Makefile + include/ + src/).",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 8)).pack(anchor="w", pady=(6, 0))

        # --- blank info ---
        self.blank_frame = tk.Frame(container, bg=BG)
        tk.Label(self.blank_frame,
                 text="No checkout: PokeForge manages content and exports code bundles.\n"
                      "You can attach a checkout later in Settings.",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 9), justify="left").pack(anchor="w")

        # --- progress area ---
        self.progress_text = tk.Text(self, height=8, bg="#101318", fg="#d8dee9",
                                     font=("DejaVu Sans Mono", 8), relief="flat",
                                     state="disabled")
        self.progress_bar = ttk.Progressbar(self, mode="indeterminate")

        footer = tk.Frame(container, bg=BG)
        footer.pack(fill="x", side="bottom", pady=(12, 0))
        ttk.Button(footer, text="Cancel", command=self.destroy).pack(side="right")
        self.create_btn = ttk.Button(footer, text="Create project", style="Primary.TButton",
                                     command=self._create)
        self.create_btn.pack(side="right", padx=(0, 8))

        self._on_mode()

    # ------------------------------------------------------------------

    def _on_mode(self):
        self.clone_frame.pack_forget()
        self.existing_frame.pack_forget()
        self.blank_frame.pack_forget()
        mode = self.mode.get()
        if mode == "clone":
            self.clone_frame.pack(fill="x", pady=(8, 0))
        elif mode == "existing":
            self.existing_frame.pack(fill="x", pady=(8, 0))
        else:
            self.blank_frame.pack(fill="x", pady=(8, 0))

    def _browse_clone_dir(self):
        d = filedialog.askdirectory(parent=self, title="Choose clone destination")
        if d:
            self.clone_dir_var.set(d)

    def _browse_existing(self):
        d = filedialog.askdirectory(parent=self, title="Choose pokeemerald-expansion checkout")
        if d:
            self.existing_var.set(d)

    def _fetch_tags(self):
        self._log("Fetching release tags from %s ..." % project_mgr.EXPANSION_REPO_URL)
        try:
            tags = project_mgr.list_remote_tags()
            values = [project_mgr.EXPANSION_DEFAULT_REF + "  (latest)"] + tags
            self.ref_combo.configure(values=values)
            self._log("Found %d release tags (newest first): %s ..."
                      % (len(tags), ", ".join(tags[:5])))
        except Exception as e:
            self._log("Could not fetch tags: %s" % e)

    def _log(self, text: str):
        self.progress_text.pack(fill="x", padx=20, pady=(0, 4), side="bottom")
        self.progress_text.configure(state="normal")
        self.progress_text.insert("end", text + "\n")
        self.progress_text.see("end")
        self.progress_text.configure(state="disabled")
        self.update_idletasks()

    # ------------------------------------------------------------------

    def _create(self):
        name = self.name_var.get().strip()
        if not name:
            messagebox.showwarning("Missing name", "Please give the project a name.", parent=self)
            return
        mode = self.mode.get()
        if mode == "clone":
            self._create_with_clone(name)
        elif mode == "existing":
            self._create_existing(name)
        else:
            project = self.app.db.create_project(
                name=name, description=self.desc_var.get().strip() or None)
            self._finish(project)

    def _create_existing(self, name: str):
        path = self.existing_var.get().strip()
        if not path:
            messagebox.showwarning("Missing path", "Choose a checkout folder.", parent=self)
            return
        try:
            project = project_mgr.create_project_for_checkout(
                self.app.db, name, path, self.desc_var.get().strip() or None)
        except ValueError as e:
            messagebox.showerror("Not a checkout", str(e), parent=self)
            return
        self._finish(project)

    def _create_with_clone(self, name: str):
        dest = self.clone_dir_var.get().strip()
        if not dest:
            messagebox.showwarning("Missing folder", "Choose a clone destination.", parent=self)
            return
        ref = self.ref_var.get().split("  ")[0].strip()
        self.create_btn.configure(state="disabled")
        self.progress_bar.pack(fill="x", padx=20, pady=(4, 6), side="bottom")
        self.progress_bar.start(20)
        self._log("Cloning %s (%s) into %s ..." % (project_mgr.EXPANSION_REPO_URL, ref, dest))

        def worker():
            try:
                project_mgr.clone_expansion(dest, ref=ref, depth=1,
                                            progress_cb=lambda line: self.after(0, self._log, line))
                version = project_mgr.detect_expansion_version(dest) or ref
                def done():
                    project = self.app.db.create_project(
                        name=name, description=self.desc_var.get().strip() or None,
                        base_path=dest, expansion_version=version)
                    self._finish(project)
                self.after(0, done)
            except Exception as e:
                def fail():
                    self.progress_bar.stop()
                    self.create_btn.configure(state="normal")
                    self._log("Clone failed: %s" % e)
                    messagebox.showerror("Clone failed", str(e), parent=self)
                self.after(0, fail)

        threading.Thread(target=worker, daemon=True).start()

    def _finish(self, project):
        self.progress_bar.stop()
        # F4.1: seed the selected content template
        template = self.template_var.get() if hasattr(self, "template_var") else ""
        if template and template != "Empty project":
            try:
                from ..services.templates import apply_template
                result = apply_template(self.app.db, project["id"], template)
                n = len(result.get("created") or [])
                self.app.toast("Template '%s' applied (%d content item(s))"
                               % (template, n), "success")
            except Exception as e:
                self.app.toast("Template failed: %s" % e, "error")
        self.destroy()
        self.app.set_project(project["id"])
        self.app.toast('Project "%s" created' % project["name"], "success")
