"""Product-specific Tk editor for the shared favorites document."""

from copy import deepcopy
import json
from pathlib import Path

from favorite_titles import load_titles, display_title, title_database, choose_roms
from favorites import load_favorites_snapshot, save_favorites, validate_favorites
from ui_text import tr as _tr


def _append_items(items, system_id, paths, auto_input):
    """Validate and deduplicate the existing list in place, retaining entry order."""
    items.extend(
        dict(
            system=system_id,
            rom=str(Path(p)),
            **({"startup_input": deepcopy(auto_input)} if auto_input else {}),
        )
        for p in paths
    )
    items[:] = validate_favorites({"items": items})["items"]


def _apply_startup_input(items, selection, value):
    """Set or clear startup input; each changed item owns a distinct copy."""
    for selected in selection:
        entry = items[int(selected)]
        if value is None:
            entry.pop("startup_input", None)
        else:
            entry["startup_input"] = deepcopy(value)


def _remove_items(items, selection):
    """Delete selected indices in descending order to avoid index shifts."""
    selected = sorted((int(i) for i in selection), reverse=True)
    for i in selected:
        del items[i]
    return bool(selected)


def show_favorites_editor(app_dir, systems_dir, favorites_path):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    root = tk.Tk()
    root.title(_tr("Retro Native Saver — お気に入り設定"))
    root.geometry("1160x670")
    root.minsize(950, 540)
    try:
        data, original = load_favorites_snapshot(favorites_path)
        systems = []
        for path in sorted(Path(systems_dir).glob("*.json")):
            system = json.loads(path.read_text(encoding="utf-8-sig"))
            if system.get("enabled", True):
                systems.append(system)
    except Exception as exc:
        messagebox.showerror(_tr("設定を読み込めません"), str(exc), parent=root)
        root.destroy()
        return
    title_maps = {str(s["id"]).casefold(): load_titles(app_dir, s) for s in systems}
    frame = ttk.Frame(root, padding=16)
    frame.pack(fill="both", expand=True)
    enabled = tk.BooleanVar(value=data["enabled"])
    ttk.Checkbutton(
        frame, text=_tr("毎サイクル、お気に入りからランダムに1本を必ず選ぶ"), variable=enabled
    ).pack(anchor="w")
    ttk.Label(frame, text=_tr("先頭の1枠に表示します。残りの枠は通常のランダム表示です。")).pack(
        anchor="w", pady=(4, 12)
    )
    row = ttk.Frame(frame)
    row.pack(fill="x")
    ttk.Label(row, text=_tr("機種：")).pack(side="left")
    names = [f"{s.get('name', s['id'])}  ({s['id']})" for s in systems]
    choice = ttk.Combobox(row, values=names, state="readonly", width=40)
    choice.pack(side="left", padx=6)
    if names:
        choice.current(0)
    from favorite_input_editor import InputEditor
    from favorite_input import input_summary

    input_editor = InputEditor(frame)
    input_editor.pack(fill="x", pady=(12, 0))
    items = list(data["items"])
    area = ttk.Frame(frame)
    area.pack(fill="both", expand=True, pady=12)
    table = ttk.Treeview(
        area, columns=("system", "title", "input", "rom"), show="headings", selectmode="extended"
    )
    table.heading("system", text=_tr("機種"))
    table.heading("title", text=_tr("タイトル"))
    table.heading("input", text=_tr("自動入力"))
    table.heading("rom", text=_tr("ROMファイル"))
    table.column("input", width=210, stretch=False)
    table.column("system", width=130, stretch=False)
    table.column("title", width=310)
    table.column("rom", width=380)
    scroll = ttk.Scrollbar(area, orient="vertical", command=table.yview)
    table.configure(yscrollcommand=scroll.set)
    table.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    dirty = False

    def refresh():
        table.delete(*table.get_children())
        for i, entry in enumerate(items):
            title = display_title(entry["rom"], title_maps.get(entry["system"].casefold(), {}))
            table.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    entry["system"],
                    title,
                    input_summary(entry.get("startup_input")),
                    entry["rom"],
                ),
            )

    def add():
        nonlocal dirty
        if choice.current() < 0:
            return
        try:
            auto_input = input_editor.value()
        except ValueError as exc:
            messagebox.showerror(_tr("自動入力の設定を確認してください"), str(exc), parent=root)
            return
        system = systems[choice.current()]
        folder = Path(system.get("rom_dir", app_dir))
        if title_database(system):
            paths = choose_roms(
                root, app_dir, system, title_maps.get(str(system["id"]).casefold(), {})
            )
        else:
            paths = filedialog.askopenfilenames(
                parent=root,
                title=_tr("お気に入りにするROMを選択（複数選択可）"),
                initialdir=str(folder if folder.exists() else app_dir),
            )
        if paths:
            _append_items(items, system["id"], paths, auto_input)
            dirty = True
            refresh()

    def load_selected(event=None):
        selection = table.selection()
        if selection:
            input_editor.load(items[int(selection[0])].get("startup_input"))

    def apply_input():
        nonlocal dirty
        selection = table.selection()
        if not selection:
            messagebox.showinfo(
                _tr("項目を選択してください"),
                _tr("自動入力を変更するお気に入りを選択してください。"),
                parent=root,
            )
            return
        try:
            value = input_editor.value()
        except ValueError as exc:
            messagebox.showerror(_tr("自動入力の設定を確認してください"), str(exc), parent=root)
            return
        _apply_startup_input(items, selection, value)
        dirty = True
        refresh()

    table.bind("<<TreeviewSelect>>", load_selected)

    def remove():
        nonlocal dirty
        removed = _remove_items(items, table.selection())
        dirty = dirty or removed
        refresh()

    def save():
        nonlocal dirty, original
        try:
            original = save_favorites(
                favorites_path, {"enabled": enabled.get(), "items": items}, expected=original
            )
        except Exception as exc:
            messagebox.showerror(_tr("保存できません"), str(exc), parent=root)
            return False
        dirty = False
        data["enabled"] = enabled.get()
        messagebox.showinfo(
            _tr("保存しました"), _tr("次の表示サイクルから反映されます。"), parent=root
        )
        return True

    def close():
        if dirty or enabled.get() != data["enabled"]:
            answer = messagebox.askyesnocancel(
                _tr("変更の保存"), _tr("変更を保存して閉じますか？"), parent=root
            )
            if answer is None or (answer and not save()):
                return
        root.destroy()

    ttk.Button(row, text=_tr("ROMを追加…"), command=add).pack(side="left")
    buttons = ttk.Frame(frame)
    buttons.pack(side="bottom", fill="x", before=area)
    ttk.Button(buttons, text=_tr("自動入力を適用"), command=apply_input).pack(
        side="left", padx=(0, 8)
    )
    ttk.Button(buttons, text=_tr("選択した項目を削除"), command=remove).pack(side="left")
    ttk.Button(buttons, text=_tr("閉じる"), command=close).pack(side="right")
    ttk.Button(buttons, text=_tr("保存"), command=save).pack(side="right", padx=8)
    ttk.Label(
        frame,
        text=_tr(
            "お気に入り枠ではブラックリストを無視します。負荷上限・起動条件・実行中の障害隔離は維持します。\n全件利用できない場合は通常表示を続け、理由をログに記録します。"
        ),
    ).pack(anchor="w", pady=(12, 0))
    refresh()
    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()
