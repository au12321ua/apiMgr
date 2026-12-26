#!/usr/bin/env python3
"""Local API credential manager."""

import argparse
import ctypes as ct
import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

WIN = os.name == "nt"
HOME = (
    Path(os.environ.get("LOCALAPPDATA", Path.home())) / "apiMgr"
    if WIN
    else Path.home() / ".local/share/apimgr"
)


def filename(name):
    name = name.removesuffix(".api")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name) or re.fullmatch(
        r"con|prn|aux|nul|com[0-9]|lpt[0-9]", name
    ):
        raise ValueError(
            "名称限 1–64 位英文小写字母、数字、- 和 _，以字母或数字开头，避开系统保留名"
        )
    return name + ".api"


def dpapi(data, decrypt):
    class Blob(ct.Structure):
        _fields_ = [("size", ct.c_uint32), ("ptr", ct.c_void_p)]

    buf = ct.create_string_buffer(data)
    src, dst = Blob(len(data), ct.addressof(buf)), Blob()
    lib = ct.windll.crypt32
    method = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    if not method(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise ValueError("Windows 无法处理该记录，请检查用户账户和文件完整性")
    try:
        return ct.string_at(dst.ptr, dst.size)
    finally:
        ct.memset(dst.ptr, 0, dst.size)
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.ptr))


def publish(path, data, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            tmp_path.unlink()
            raise
    try:
        if replace:
            os.replace(tmp_path, path)
        else:
            os.link(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


class Vault:
    def __init__(self, root=HOME):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not WIN:
            if self.root.is_symlink() or self.root.stat().st_uid != os.getuid():
                raise ValueError("存储目录所有者或路径异常")
            self.root.chmod(0o700)

    def names(self):
        return sorted(p.name for p in self.root.glob("*.api") if p.is_file())

    def crypt(self, data, decrypt=False):
        if WIN:
            return dpapi(data, decrypt)
        from cryptography.fernet import Fernet, InvalidToken

        key = self.root / ".key"
        if not key.exists():
            if decrypt or self.names():
                raise ValueError("缺少 .key，请从备份恢复")
            try:
                publish(key, Fernet.generate_key())
            except FileExistsError:
                pass
        if key.is_symlink() or key.stat().st_mode & 0o077:
            raise ValueError("请检查 .key 权限，应为 600")
        try:
            cipher = Fernet(key.read_bytes())
            return cipher.decrypt(data) if decrypt else cipher.encrypt(data)
        except (ValueError, InvalidToken) as exc:
            raise ValueError("密钥不匹配或记录损坏") from exc

    def read(self, name):
        path = self.root / filename(name)
        if not path.is_file() or path.is_symlink():
            raise ValueError("找不到记录 " + path.name)
        record = json.loads(self.crypt(path.read_bytes(), True))
        if record["name"] != path.name:
            raise ValueError("文件名与记录不一致")
        return record

    def save(self, name, secret, source="", note="", replace=False):
        name = filename(name)
        if not secret.strip() or any(c in secret for c in "\r\n\0"):
            raise ValueError("密钥须为非空单行文本")
        data = {"name": name, "secret": secret, "source": source, "note": note}
        try:
            publish(self.root / name, self.crypt(json.dumps(data).encode()), replace)
        except FileExistsError:
            raise ValueError("名称已存在，请使用 edit") from None

    def delete(self, name):
        (self.root / filename(name)).unlink()


# Version 1 fixes the KDF parameters. Never take memory or iteration counts from a file.
MAGIC = b"apiMgr\x00\x01"
MAX_ARCHIVE = 32 * 1024 * 1024


def archive_cipher(password, salt):
    if WIN:
        deps = Path(__file__).resolve().parent / ".deps"
        if deps.is_dir() and str(deps) not in sys.path:
            sys.path.insert(0, str(deps))
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError:
        raise ValueError("导入导出需要 cryptography 45 或更高版本") from None
    kdf = Scrypt(salt=salt, length=32, n=2**16, r=8, p=2)
    return AESGCM(kdf.derive(password.encode("utf-8")))


def validate_records(records):
    seen = set()
    if not isinstance(records, list) or not records:
        raise ValueError("没有可导入或导出的记录")
    for row in records:
        if (
            not isinstance(row, dict)
            or set(row) != {"name", "secret", "source", "note"}
            or not all(isinstance(v, str) and "\0" not in v for v in row.values())
        ):
            raise ValueError("记录字段无效")
        n = filename(row["name"])
        if n != row["name"] or n in seen:
            raise ValueError("备份中有重复或无效的文件名")
        seen.add(n)
        if not row["secret"].strip() or any(c in row["secret"] for c in "\r\n"):
            raise ValueError("备份中有无效密钥")
        for value in row.values():
            value.encode("utf-8")
    return records


def export_archive(vault, path, password, only=None):
    path = Path(path)
    if path.suffix.lower() != ".apimgr":
        raise ValueError("备份文件须以 .apimgr 结尾")
    if path.exists() or path.is_symlink():
        raise ValueError("目标文件已存在，请换一个文件名")
    if len(password.strip()) < 12 or any(c in password for c in "\r\n\0"):
        raise ValueError("密码请使用至少 12 个字符的单行文本")
    names = [filename(n) for n in only] if only else vault.names()
    records = validate_records([vault.read(n) for n in names])
    payload = json.dumps(records, ensure_ascii=False).encode()
    salt, nonce = os.urandom(16), os.urandom(12)
    header = MAGIC + salt + nonce
    if len(header) + len(payload) + 16 > MAX_ARCHIVE:
        raise ValueError("备份超过 32 MiB，请分批导出")
    encrypted = archive_cipher(password, salt).encrypt(nonce, payload, header)
    publish(path, header + encrypted)
    return len(records)


def open_archive(path, password):
    with Path(path).open("rb") as f:
        data = f.read(MAX_ARCHIVE + 1)
    size = len(MAGIC) + 28
    if len(data) > MAX_ARCHIVE or len(data) < size + 16 or not data.startswith(MAGIC):
        raise ValueError("备份格式或版本不支持，或文件已损坏")
    header = data[:size]
    cipher = archive_cipher(password, header[-28:-12])
    from cryptography.exceptions import InvalidTag

    try:
        raw = cipher.decrypt(header[-12:], data[size:], header)
        return validate_records(json.loads(raw))
    except (InvalidTag, ValueError, RecursionError):
        raise ValueError("密码错误、备份损坏或记录无效，未导入") from None


def import_plan(vault, records):
    existing = set(vault.names())
    new = [r["name"] for r in records if r["name"] not in existing]
    conflicts = [r["name"] for r in records if r["name"] in existing]
    return new, conflicts


def restore(vault, records, replace_names=()):
    validate_records(records)
    allowed = set(replace_names)
    pending = []
    skipped = 0
    for r in records:
        path = vault.root / r["name"]
        if path.is_symlink():
            raise ValueError("目标包含符号链接，已取消导入")
        previous = None
        if path.exists():
            if path.name not in allowed:
                skipped += 1
                continue
            previous = path.read_bytes()
        pending.append((path, previous, vault.crypt(json.dumps(r).encode())))
    written = []
    try:
        for path, previous, data in pending:
            if previous is not None and path.read_bytes() != previous:
                raise ValueError("目标文件已变化，请重新导入")
            publish(path, data, previous is not None)
            written.append((path, previous, data))
    except BaseException:
        failed = False
        for path, previous, data in reversed(written):
            try:
                if path.read_bytes() != data:
                    failed = True
                elif previous is None:
                    path.unlink()
                else:
                    publish(path, previous, True)
            except OSError:
                failed = True
        if failed:
            raise ValueError("导入中断，部分文件未能回滚，请检查本机记录") from None
        raise
    return len(written), skipped


def transfer_cli(vault, a):
    if not sys.stdin.isatty():
        raise ValueError("请在交互终端输入备份密码，通过 SSH 时请使用 ssh -t")
    if a.action == "export":
        pw = getpass.getpass("新备份密码（至少 12 个字符）: ")
        if pw != getpass.getpass("再次输入密码: "):
            raise ValueError("两次输入的密码不一致")
        count = export_archive(vault, a.file, pw, a.only)
        print(f"已加密导出 {count} 条记录")
    else:
        records = open_archive(a.file, getpass.getpass("备份密码: "))
        new, conflicts = import_plan(vault, records)
        print(f"新增 {len(new)} 条，同名 {len(conflicts)} 条")
        if conflicts:
            print("同名文件：" + "、".join(conflicts))
        if a.dry_run:
            print("仅预览，未写入记录")
            return
        written, skipped = restore(vault, records, conflicts if a.overwrite else ())
        print(f"已导入 {written} 条，跳过 {skipped} 条")


def agent_example(name):
    name = filename(name)
    var = name[:-4].upper().replace("-", "_") + "_API_KEY"
    if len(var) > 30:
        var = "API_KEY"
    if var[0].isdigit():
        var = "KEY_" + var
    return f"apimgr run {name} {var} -- {'python' if WIN else 'python3'} task.py"


def agent_prompt(name):
    return (
        f"请用本机 apiMgr 中的 {filename(name)} 完成任务。示例：{agent_example(name)}。"
        "请按实际程序调整环境变量名和命令，仅运行可信程序，不读取密钥文件，不输出密钥或认证头。"
    )


def linux_fonts(root, *, allow_restart=False):
    """Detect legacy X11 bitmap Tk before creating any visible window."""
    from tkinter import font as tkfont

    families = set(tkfont.families(root))
    choices = (
        "Noto Sans CJK SC",
        "Source Han Sans SC",
        "WenQuanYi Micro Hei",
        "WenQuanYi Zen Hei",
        "Droid Sans Fallback",
    )
    family = next((f for f in choices if f in families), "sans-serif")
    mono = next(
        (
            f
            for f in ("DejaVu Sans Mono", "Liberation Mono", "Noto Sans Mono CJK SC")
            if f in families
        ),
        "monospace",
    )
    actual = tkfont.Font(root=root, family=family, size=-14).actual("family")
    system = Path("/usr/bin/python3")
    if (
        allow_restart
        and actual.lower() == "fixed"
        and system.is_file()
        and not system.samefile(sys.executable)
    ):
        # Conda's non-Xft Tk may silently map every family to the bitmap font.
        probe = (
            "import tkinter as tk, tkinter.font as f; root=tk.Tk(); root.withdraw(); "
            "import cryptography.fernet; "
            "raise SystemExit(f.Font(family='sans-serif').actual('family').lower()=='fixed')"
        )
        if (
            subprocess.run(
                [str(system), "-I", "-c", probe], stderr=subprocess.DEVNULL, check=False
            ).returncode
            == 0
        ):
            root.destroy()
            os.execv(str(system), [str(system), "-I", str(Path(__file__).resolve()), "gui"])
    return family, mono


def linux_scale(root):
    # XWayland and remote desktops can publish a logical DPI different from X11's.
    dpi = root.winfo_fpixels("1i")
    try:
        xrdb = subprocess.run(["xrdb", "-query"], capture_output=True, timeout=1, check=False)
        setting = re.search(rb"(?mi)^Xft\.dpi:\s*([\d.]+)", xrdb.stdout)
        if setting:
            dpi = float(setting[1])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    try:
        return max(1.0, float(os.environ.get("APIMGR_SCALE", dpi / 96)))
    except ValueError:
        return max(1.0, dpi / 96)


def gui(vault):
    import tkinter as tk
    from tkinter import messagebox, ttk

    if WIN:
        ct.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.title("apiMgr    /    本地密钥库")
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    family = "Microsoft YaHei UI" if WIN else "sans-serif"
    mono = "Consolas" if WIN else "monospace"
    dpi_scale = max(root.winfo_fpixels("1i") / 96, 1)
    linux = sys.platform.startswith("linux")
    mask_char = "•" if linux else "●"
    if linux:
        root.withdraw()
        family, mono = linux_fonts(root, allow_restart=__name__ == "__main__")
        dpi_scale = linux_scale(root)
    scale = min(dpi_scale, sw / 880, (sh - 90) / 640)

    def px(size):
        return max(1, round(size * scale))

    root.geometry(f"{min(px(1020), sw - 40)}x{min(px(740), sh - 90)}")
    root.minsize(px(820), px(640))
    if linux:
        from tkinter import font as tkfont

        for key in (
            "TkDefaultFont",
            "TkTextFont",
            "TkMenuFont",
            "TkHeadingFont",
            "TkCaptionFont",
            "TkIconFont",
            "TkTooltipFont",
        ):
            tkfont.nametofont(key, root=root).configure(family=family, size=-px(14))
        root.option_add("*Entry.highlightThickness", 0)
        root.option_add("*Text.highlightThickness", 0)
        root.deiconify()

    def font(size=14, bold=False, face=family):
        return (face, -px(size), "bold" if bold else "normal")

    ink, muted, border = "#172e38", "#586e78", "#d7e1e5"
    accent, hover, tint = "#007568", "#005f55", "#e5f5f1"
    navy, dim, surface = "#132c37", "#a9c4ce", "#f4f7f8"
    white = "#ffffff"

    def frame(parent, bg=None, **kw):
        return tk.Frame(parent, bg=bg or parent["bg"], **kw)

    def label(parent, text="", size=14, color=ink, bold=False, **kw):
        return tk.Label(
            parent,
            text=text,
            font=font(size, bold),
            fg=color,
            bg=parent["bg"],
            anchor="w",
            bd=0,
            padx=0,
            pady=0,
            **kw,
        )

    def button(parent, text, callback, bg=white, fg=accent, over=tint):
        b = tk.Button(
            parent,
            text=text,
            command=callback,
            font=font(13, True),
            bg=bg,
            fg=fg,
            activebackground=over,
            activeforeground=fg,
            relief="flat",
            bd=0,
            cursor="hand2",
            highlightthickness=0,
            disabledforeground="#869ca3",
            padx=px(15),
            pady=px(6 if linux else 8),
        )
        b.bind("<Enter>", lambda e: b.config(bg=over) if b["state"] == "normal" else None)
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    def box(parent, bg=white):
        return frame(
            parent, bg, highlightbackground=border, highlightcolor=border, highlightthickness=px(1)
        )

    def field(parent, variable, mask="", face=family):
        outer = box(parent)
        outer.pack(fill="x", pady=(px(6), px(13)))
        entry = tk.Entry(
            outer,
            textvariable=variable,
            font=font(15, face=face),
            bd=0,
            bg=white,
            fg=ink,
            readonlybackground=white,
            insertbackground=accent,
            selectbackground=accent,
            relief="flat",
            show=mask,
            width=1,
        )
        entry.pack(side="left", fill="x", expand=True, padx=px(12), pady=px(8 if linux else 10))
        for event, color in (("<FocusIn>", accent), ("<FocusOut>", border)):
            entry.bind(
                event, lambda e, c=color: outer.configure(highlightbackground=c, highlightcolor=c)
            )
        return entry

    current, baseline = None, None
    query, name, source, secret = (tk.StringVar() for _ in range(4))
    side = frame(root, navy, width=px(264))
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    brand = frame(side)
    brand.pack(fill="x", padx=px(22), pady=(px(25), px(24)))
    logo = tk.Canvas(brand, bg=navy, width=px(36), height=px(36), highlightthickness=0)
    logo.pack(side="left")
    logo.create_oval(px(1), px(1), px(35), px(35), fill="#70e2c8", outline="")
    logo.create_oval(px(9), px(9), px(19), px(19), outline=navy, width=px(3))
    logo.create_line(*map(px, (18, 18, 26, 26, 29, 23)), fill=navy, width=px(3))
    label(brand, "apiMgr", 23, white, True).pack(side="left", padx=px(10))
    button(side, "＋   新增密钥", lambda: switch(None), accent, white, hover).pack(
        fill="x", padx=px(18)
    )
    searchbox = frame(side, "#213f4c")
    searchbox.pack(fill="x", padx=px(18), pady=(px(14), px(22)))
    label(searchbox, "搜索", 13, dim).pack(side="left", padx=px(10))
    search = tk.Entry(
        searchbox,
        textvariable=query,
        font=font(14),
        bg=searchbox["bg"],
        fg=white,
        insertbackground=white,
        bd=0,
        width=1,
    )
    search.pack(side="left", fill="x", expand=True, pady=px(10))
    clear = button(searchbox, "×", lambda: query.set(""), searchbox["bg"], dim, navy)
    clear.pack(side="right")
    count = label(side, "", 13, dim, True)
    count.pack(fill="x", padx=px(22), pady=(0, px(9)))
    label(side, "●    本机加密存储", 13, "#83dcc8").pack(
        side="bottom", anchor="w", padx=px(22), pady=px(20)
    )

    def backup_dialog(target, available=None):
        exporting = available is not None
        dialog = tk.Toplevel(root)
        dialog.withdraw()
        dialog.transient(root)
        dialog.resizable(False, False)
        dialog.title("apiMgr   /   " + ("加密导出" if exporting else "导入备份"))
        dialog.configure(bg=white)
        result = None
        first = tk.StringVar(dialog)
        repeat = tk.StringVar(dialog)
        single = tk.BooleanVar(dialog, False)
        showing = False
        busy = False

        banner = frame(dialog, navy, padx=px(26), pady=px(21))
        banner.pack(fill="x")
        icon = tk.Canvas(banner, width=px(50), height=px(50), bg=navy, highlightthickness=0)
        icon.pack(side="left", padx=(0, px(14)))
        icon.create_oval(px(1), px(1), px(49), px(49), fill="#214c53", outline="")
        mint = "#82e8ce"
        icon.create_arc(
            px(17),
            px(10),
            px(33),
            px(29),
            start=0,
            extent=180,
            style="arc",
            outline=mint,
            width=px(3),
        )
        for x in (17, 33):
            icon.create_line(px(x), px(19), px(x), px(24), fill=mint, width=px(3))
        icon.create_rectangle(px(13), px(21), px(37), px(38), fill=mint, outline="")
        icon.create_oval(px(22), px(25), px(28), px(31), fill=navy, outline="")
        icon.create_line(px(25), px(29), px(25), px(34), fill=navy, width=px(2))
        title = frame(banner)
        title.pack(side="left", fill="x", expand=True)
        label(title, "设置备份密码" if exporting else "解锁备份", 21, white, True).pack(anchor="w")
        file_name = Path(target).name
        if len(file_name) > 36:
            file_name = file_name[:19] + "…" + file_name[-15:]
        label(title, file_name, 13, dim, wraplength=px(330), justify="left").pack(
            anchor="w", pady=(px(3), 0)
        )

        body = frame(dialog, padx=px(27), pady=px(20))
        body.pack(fill="both", expand=True)
        if exporting:
            scope = frame(body)
            scope.pack(fill="x", pady=(0, px(18)))
            label(scope, "导出范围", 14, ink, True).pack(side="left", padx=(0, px(12)))
            if current in available and len(available) > 1:
                segments = frame(scope, surface, padx=px(3), pady=px(3))
                segments.pack(side="left", fill="x", expand=True)
                choices = []

                def mark_scope():
                    for index, item in enumerate(choices):
                        selected = single.get() == bool(index)
                        item.configure(fg=white if selected else muted, font=font(13, selected))

                for value, text in ((False, f"全部记录（{len(available)}）"), (True, "仅当前记录")):
                    option = tk.Radiobutton(
                        segments,
                        text=text,
                        variable=single,
                        value=value,
                        indicatoron=False,
                        bg=surface,
                        activebackground=hover,
                        activeforeground=white,
                        selectcolor=accent,
                        relief="flat",
                        offrelief="flat",
                        borderwidth=0,
                        cursor="hand2",
                        pady=px(6),
                        width=14,
                        command=mark_scope,
                        highlightthickness=0,
                    )
                    option.pack(side="left", fill="x", expand=True)
                    choices.append(option)
                mark_scope()
            else:
                label(scope, f"全部记录（{len(available)}）", 13, muted).pack(side="left")
        label(body, "备份密码", 14, ink, True).pack(anchor="w")
        password = field(body, first, mask_char)
        entries = [password]

        def toggle():
            nonlocal showing
            showing = not showing
            for item in entries:
                item.configure(show="" if showing else mask_char)
            reveal.configure(text="隐藏" if showing else "显示")

        reveal = button(password.master, "显示", toggle, white)
        reveal.pack(side="right")
        if exporting:
            label(body, "确认密码", 14, ink, True).pack(anchor="w")
            confirm = field(body, repeat, mask_char)
            entries.append(confirm)

        feedback = label(body, "", 13, muted, wraplength=px(394), justify="left")
        feedback.pack(fill="x", pady=(0, px(15)))
        tip = frame(body, tint, padx=px(13), pady=px(11))
        tip.pack(fill="x")
        label(
            tip,
            "请单独保管密码。忘记密码将无法恢复这份备份。"
            if exporting
            else "解锁后可先检查记录数量和同名冲突，再决定是否导入。",
            13,
            accent,
            wraplength=px(369),
            justify="left",
        ).pack(anchor="w")
        actions = frame(body)
        actions.pack(fill="x", pady=(px(20), 0))
        action = "加密导出" if exporting else "解锁并预览"
        danger = "#ae3345"

        def validate(*_):
            value = first.get()
            valid = False
            color = muted
            if any(c in value for c in "\r\n\0"):
                text, color = "密码不能包含换行或空字符。", danger
            elif not exporting:
                text = "请输入创建这份备份时设置的密码。"
                valid = bool(value)
            elif len(value.strip()) < 12:
                text = "至少 12 个字符，首尾空格不计入长度。"
                if value:
                    text = f"还需 {12 - len(value.strip())} 个字符，首尾空格不计入长度。"
            elif not repeat.get():
                text, color = "长度符合要求，请再次输入密码。", accent
            elif value != repeat.get():
                text, color = "两次输入的密码不一致。", danger
            else:
                text, color, valid = "两次输入一致，可以导出。", accent, True
            feedback.configure(text=text, fg=color)
            submit.configure(
                state="normal" if valid else "disabled", bg=accent if valid else "#e2eaed"
            )
            return valid

        def cancel(event=None):
            if not busy:
                dialog.destroy()

        def accept(event=None):
            nonlocal result, busy
            if busy:
                return
            if event and isinstance(event.widget, tk.Radiobutton):
                return event.widget.invoke()
            if event and event.widget == cancel_btn:
                return cancel()
            if event and event.widget == reveal:
                return toggle()
            if exporting and event and event.widget == password:
                confirm.focus_set()
                return
            if not validate():
                return
            busy = True
            submit.configure(text="处理中…", state="disabled")
            dialog.update_idletasks()
            try:
                if exporting:
                    chosen = [current] if single.get() else available
                    result = export_archive(vault, target, first.get(), chosen)
                else:
                    result = open_archive(target, first.get())
            except (ValueError, OSError) as exc:
                feedback.configure(
                    text=str(exc)
                    if isinstance(exc, ValueError)
                    else "文件读写失败，请检查路径和权限。",
                    fg=danger,
                )
                password.focus_set()
                password.selection_range(0, "end")
                return
            finally:
                busy = False
                submit.configure(text=action, state="normal")
            dialog.destroy()

        submit = button(actions, action, accept, accent, white, hover)
        submit.pack(side="right")
        cancel_btn = button(actions, "取消", cancel, white, muted, surface)
        cancel_btn.pack(side="right", padx=px(10))
        traces = [(var, var.trace_add("write", validate)) for var in (first, repeat)]
        validate()
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", cancel)
        dialog.bind("<Return>", accept)
        dialog.bind("<KP_Enter>", accept)
        dialog.update_idletasks()
        w, h = max(dialog.winfo_reqwidth(), px(458)), dialog.winfo_reqheight()
        x = max(0, min(sw - w, root.winfo_rootx() + (root.winfo_width() - w) // 2))
        y = max(px(35), min(sh - h - px(45), root.winfo_rooty() + (root.winfo_height() - h) // 2))
        dialog.geometry(f"{w}x{h}+{x}+{y}")
        dialog.deiconify()
        if not dialog.winfo_viewable():
            dialog.wait_visibility()
        dialog.grab_set()
        password.focus_set()
        try:
            root.wait_window(dialog)
        finally:
            for var, token in traces:
                var.trace_remove("write", token)
                var.set("")
        return result

    def transfer(export):
        from datetime import datetime
        from tkinter import filedialog

        if dirty():
            messagebox.showinfo("尚未保存", "请先保存当前修改，或放弃修改后再操作。", parent=root)
            return
        opts = {"parent": root, "filetypes": [("apiMgr 加密备份", "*.apimgr")]}
        if export:
            available = vault.names()
            if not available:
                notify("请先保存至少一条记录。", "#97511a")
                return
            target = filedialog.asksaveasfilename(
                **opts,
                title="导出加密备份",
                defaultextension=".apimgr",
                initialfile=datetime.now().strftime("apiMgr-%Y%m%d-%H%M%S.apimgr"),
                confirmoverwrite=False,
            )
            if not target:
                return
            if Path(target).exists():
                raise ValueError("目标文件已存在，请换一个文件名")
            count = backup_dialog(target, available)
            if count is None:
                return
            notify(f"已加密导出 {count} 条记录。")
        else:
            target = filedialog.askopenfilename(**opts, title="导入加密备份")
            if not target:
                return
            records = backup_dialog(target)
            if records is None:
                return
            new, conflicts = import_plan(vault, records)
            replace = ()
            if conflicts:
                summary = "、".join(conflicts[:5]) + (" …" if len(conflicts) > 5 else "")
                answer = messagebox.askyesnocancel(
                    "发现同名记录",
                    f"新增 {len(new)} 条，同名 {len(conflicts)} 条。\n{summary}\n\n是否用备份覆盖同名记录？\n选择“否”仅导入新增记录。",
                    default="no",
                    parent=root,
                )
                if answer is None:
                    return
                if answer:
                    replace = conflicts
            elif not messagebox.askokcancel(
                "确认导入", f"将新增 {len(new)} 条本机记录，继续吗？", parent=root
            ):
                return
            written, skipped = restore(vault, records, replace)
            query.set("")
            refresh()
            load(current if current in names else records[0]["name"])
            notify(f"已导入 {written} 条，跳过 {skipped} 条。")

    transfers = frame(side)
    transfers.pack(side="bottom", fill="x", padx=px(18))
    for text, export in (("导入备份", False), ("加密导出", True)):
        button(transfers, text, lambda x=export: transfer(x), "#213f4c", white, "#2e5362").pack(
            side="left", fill="x", expand=True, padx=px(2)
        )

    area = frame(side)
    area.pack(fill="both", expand=True, padx=px(12))
    style = ttk.Style(root)
    style.layout("Keys.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure(
        "Keys.Treeview",
        background=navy,
        fieldbackground=navy,
        foreground=white,
        rowheight=px(41),
        font=font(15, face=mono),
        borderwidth=0,
    )
    style.map(
        "Keys.Treeview", background=[("selected", "#235854")], foreground=[("selected", "#94f4df")]
    )
    items = ttk.Treeview(area, style="Keys.Treeview", show="tree", selectmode="browse")
    items.column("#0", width=px(190), minwidth=1)
    scroll = ttk.Scrollbar(area, command=items.yview)

    def scroll_state(lo, hi):
        scroll.set(lo, hi)
        if float(lo) > 0 or float(hi) < 1:
            scroll.pack(side="right", fill="y", before=items)
        else:
            scroll.pack_forget()

    lock = tk.PhotoImage(width=px(23), height=px(16))
    for x, y, w, h in ((4, 2, 7, 2), (3, 3, 2, 5), (10, 3, 2, 5), (2, 7, 11, 8)):
        lock.put("#80bdb5", to=(px(x), px(y), px(x + w), px(y + h)))
    lock.put(navy, to=(px(7), px(10), px(9), px(13)))
    items.configure(yscrollcommand=scroll_state)
    items.pack(fill="both", expand=True)
    empty = label(area, "", 13, dim, justify="center")

    main = frame(root, surface, padx=px(30), pady=px(22))
    main.pack(fill="both", expand=True)
    top = frame(main)
    top.pack(fill="x", pady=(0, px(17)))
    save_btn = button(top, "保存密钥", lambda: save(), accent, white, hover)
    save_btn.pack(side="right")
    heading = label(top, "", 24, ink, True)
    heading.pack(side="left")
    remove = button(top, "删除", lambda: delete(), surface, "#ad3d48", "#fce9eb")
    remove.pack(side="right", padx=px(9))

    status = label(main, "", 12, muted)
    status.pack(side="bottom", fill="x", pady=(px(12), 0))
    agent = frame(main, tint, padx=px(18), pady=px(14))
    agent.pack(side="bottom", fill="x", pady=(px(15), 0))
    row = frame(agent)
    row.pack(fill="x")
    label(row, "Agent 调用", 16, accent, True).pack(side="left")
    send = button(row, "复制指令", lambda: copy_prompt())
    send.pack(side="right")
    code = label(agent, "", color="#15584e", justify="left")
    code.config(font=font(14, face=mono))
    code.pack(fill="x", pady=(px(6), px(4)))
    code.bind("<Configure>", lambda e: code.config(wraplength=max(1, e.width - 2)))
    label(agent, "仅复制文件名和用法，不含密钥。变量名和程序可按需替换。", 12, muted).pack(fill="x")

    card = box(main)
    card.pack(fill="both", expand=True)
    form = frame(card, padx=px(21), pady=px(18))
    form.pack(fill="both", expand=True)

    def caption(text, hint):
        row = frame(form)
        row.pack(fill="x")
        label(row, text, 14, ink, True).pack(side="left")
        detail = label(row, hint, 12, muted)
        detail.pack(side="left", padx=px(12))
        return detail

    name_hint = caption("文件名", "")
    name_box = field(form, name, face=mono)
    caption("来源", "服务商、控制台网址或 API 地址")
    field(form, source)
    key_hint = caption("API Key", "")
    key_box = field(form, secret, mask_char, mono)
    copy = button(key_box.master, "复制密钥", lambda: copy_key(), surface)
    dots = label(key_box.master, "  ".join([mask_char] * 8), 11, muted)
    dots.bind("<Button-1>", lambda e: key_box.focus_set())

    def mask(*_):
        if current and not secret.get() and root.focus_get() != key_box:
            dots.place(x=px(12), rely=0.5, anchor="w")
        else:
            dots.place_forget()
        copy.configure(state="disabled" if secret.get() else "normal")

    secret.trace_add("write", mask)
    key_box.bind("<FocusIn>", mask, add="+")
    key_box.bind("<FocusOut>", mask, add="+")
    caption("备注", "可选，避免填写敏感信息")
    note_border = box(form)
    note_border.pack(fill="both", expand=True, pady=(px(6), 0))
    note = tk.Text(
        note_border,
        wrap="word",
        font=font(),
        height=2,
        width=1,
        fg=ink,
        bd=0,
        padx=px(12),
        pady=px(9),
        selectbackground=accent,
        insertbackground=accent,
    )
    note.pack(fill="both", expand=True)
    note.bind(
        "<FocusIn>", lambda e: note_border.config(highlightbackground=accent, highlightcolor=accent)
    )
    note.bind(
        "<FocusOut>",
        lambda e: note_border.config(highlightbackground=border, highlightcolor=border),
    )

    def fields():
        return name.get(), source.get(), note.get("1.0", "end-1c")

    def dirty():
        return baseline != fields() or bool(secret.get())

    def discard():
        return not dirty() or messagebox.askyesno("未保存的修改", "放弃当前修改？", parent=root)

    def notify(text, color=accent):
        status.configure(text=text, fg=color)

    def preview(*_):
        try:
            sample = agent_example(name.get().strip())
        except ValueError:
            sample = agent_example("deepseek")
        if len(sample) > 90:
            parts = sample.split()
            parts[2] = parts[2][:12] + "…" + parts[2][-10:]
            sample = " ".join(parts)
        code.configure(text=sample)

    def highlight():
        if current and items.exists(current):
            items.selection_set(current)
            items.focus(current)
            items.see(current)
        else:
            items.selection_remove(*items.selection())

    names = []

    def refresh(event=None):
        nonlocal names
        names = vault.names()
        if current and current not in names and not dirty():
            load()
        filter_names()

    def filter_names(*_):
        term = query.get().lower().strip()
        visible = [n for n in names if term in n]
        count.config(
            text=f"密钥库    {len(visible)} / {len(names)}"
            if query.get()
            else f"密钥库    {len(names)}"
        )
        items.delete(*items.get_children())
        for n in visible:
            display = n if len(n) <= 21 else n[:10] + "…" + n[-10:]
            items.insert("", "end", iid=n, text=display, image=lock)
        if visible:
            empty.place_forget()
        else:
            empty.config(text="未找到匹配的文件名" if names else "还没有密钥\n在右侧添加第一条记录")
            empty.place(relx=0.5, y=px(30), anchor="n")
        highlight()

    def load(n=None):
        nonlocal current, baseline
        record = vault.read(n) if n else {}
        record.pop("secret", None)
        current = n
        name.set(n or "")
        source.set(record.get("source", ""))
        secret.set("")
        note.delete("1.0", "end")
        note.insert("1.0", record.get("note", ""))
        baseline = fields()
        heading.configure(text="密钥详情" if n else "新增密钥")
        name_box.configure(state="readonly" if n else "normal")
        name_hint.configure(text="已保存，供 Agent 引用" if n else "例如 deepseek.api，后缀可省略")
        key_hint.configure(text="已加密保存，留空保留原值" if n else "粘贴单行密钥，输入内容将隐藏")
        save_btn.configure(text="保存修改" if n else "保存密钥")
        if n:
            remove.pack(side="right", padx=px(9))
            copy.pack(side="right")
        else:
            remove.pack_forget()
            copy.pack_forget()
            name_box.focus_set()
        mask()
        send.configure(
            state="normal" if n else "disabled", text="复制指令" if n else "保存后可复制"
        )
        highlight()
        notify(
            "Ctrl + N   新增      Ctrl + F   搜索      Ctrl + S   保存      F5   刷新列表", muted
        )

    def switch(n):
        try:
            if discard():
                load(n)
        finally:
            highlight()

    def select(event):
        chosen = items.selection()
        if chosen and chosen[0] != current:
            switch(chosen[0])

    def save():
        n = filename(name.get().strip())
        if current and not (vault.root / current).is_file():
            raise ValueError("该记录已从本机移除，请刷新列表。")
        key = secret.get() or (vault.read(current)["secret"] if current else "")
        vault.save(n, key, source.get(), note.get("1.0", "end-1c"), bool(current))
        if query.get():
            query.set("")
        refresh()
        load(n)
        notify("已保存到本机   ·   " + n)

    def clipboard(value):
        root.clipboard_clear()
        root.clipboard_append(value)

    def copy_prompt():
        clipboard(agent_prompt(current))
        notify("已复制给 Agent 的指令，不含密钥。")

    def copy_key():
        clipboard(vault.read(current)["secret"])
        notify("已复制已保存的密钥，请留意剪贴板历史。", "#97511a")

    def delete():
        if messagebox.askyesno("确认删除", f"永久删除 {current} 及未保存的修改？", parent=root):
            vault.delete(current)
            load()
            refresh()
            notify("已删除记录")

    def changed(*_):
        if baseline is not None:
            title = "密钥详情" if current else "新增密钥"
            heading.configure(text=title + ("  *" if dirty() else ""))

    def note_changed(event):
        if note.edit_modified():
            note.edit_modified(False)
            changed()

    for value in (name, source, secret):
        value.trace_add("write", changed)
    note.bind("<<Modified>>", note_changed)

    def error(kind, exc, trace):
        notify(
            str(exc)
            if isinstance(exc, (ValueError, OSError))
            else "操作失败，请检查记录或运行环境",
            "#ae3345",
        )

    def focus_search():
        search.focus_set()
        search.selection_range(0, "end")

    root.report_callback_exception = error
    root.protocol("WM_DELETE_WINDOW", lambda: discard() and root.destroy())
    root.bind("<Control-n>", lambda e: switch(None))
    root.bind("<Control-f>", lambda e: focus_search())
    root.bind("<Control-s>", lambda e: save())
    items.bind("<<TreeviewSelect>>", select)
    root.bind("<F5>", refresh)
    query.trace_add("write", filter_names)
    name.trace_add("write", preview)
    refresh()
    load()
    root.mainloop()


def main(argv=None, root=HOME):
    if WIN and sys.stdout and not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(
        prog="apimgr",
        description="本地 API 密钥库",
        epilog="Agent 示例：apimgr run deepseek.api DEEPSEEK_API_KEY -- python task.py",
    )
    help_text = {
        "gui": "打开管理窗口",
        "export": "导出带密码的 .apimgr 备份",
        "import": "导入 .apimgr 备份，默认跳过同名记录",
        "list": "仅列出文件名",
        "info": "查看来源和备注",
        "add": "创建记录",
        "edit": "修改记录",
        "delete": "确认后删除记录",
        "run": "通过指定环境变量运行程序",
        "pipe": "向程序标准输入传入密钥",
        "agent": "生成不含密钥的 Agent 使用指令",
    }
    subs = p.add_subparsers(dest="action")
    for op, desc in help_text.items():
        sub = subs.add_parser(op, help=desc, description=desc)
        if op in ("export", "import"):
            sub.add_argument("file", type=Path, help="备份文件路径")
            if op == "export":
                sub.add_argument(
                    "--only", nargs="+", type=filename, help="仅导出指定记录，默认全部"
                )
            else:
                sub.add_argument("--overwrite", action="store_true", help="覆盖同名记录")
                sub.add_argument("--dry-run", action="store_true", help="仅预览冲突，不写入记录")
        elif op not in ("gui", "list"):
            sub.add_argument("name", type=filename)
        if op in ("add", "edit"):
            sub.add_argument("--source")
            sub.add_argument("--note")
            sub.add_argument("--stdin", action="store_true", help="从标准输入读取密钥")
            if op == "edit":
                sub.add_argument("--rotate", action="store_true", help="更换密钥")
        if op == "run":
            sub.add_argument("variable", help="子进程环境变量名")
        if op in ("run", "pipe"):
            sub.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    if a.action == "agent":
        print(agent_prompt(a.name))
        return 0
    v = Vault(root)
    if a.action in (None, "gui"):
        gui(v)
    elif a.action in ("import", "export"):
        transfer_cli(v, a)
    elif a.action == "list":
        for n in v.names():
            print(n)
    elif a.action in ("add", "edit"):
        old = v.read(a.name) if a.action == "edit" else {}
        if a.stdin:
            key = sys.stdin.read().rstrip("\r\n")
        elif not old or a.rotate:
            if not sys.stdin.isatty():
                p.error("请在终端输入或使用 --stdin")
            key = getpass.getpass("API Key: ")
        else:
            key = old["secret"]
        v.save(
            a.name,
            key,
            a.source if a.source is not None else old.get("source", ""),
            a.note if a.note is not None else old.get("note", ""),
            bool(old),
        )
        print(a.name)
    elif a.action == "delete":
        if input("输入完整文件名以删除 " + a.name + " > ").rstrip("\r") == a.name:
            v.delete(a.name)
        else:
            return 1
    else:
        rec = v.read(a.name)
        if a.action == "info":
            del rec["secret"]
            print(json.dumps(rec, ensure_ascii=False, indent=2))
        else:
            cmd = a.command
            if cmd[:1] == ["--"]:
                cmd = cmd[1:]
            if not cmd:
                p.error("缺少子进程命令")
            if a.action == "pipe":
                return subprocess.run(cmd, check=False, input=rec["secret"].encode()).returncode
            if not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", a.variable):
                p.error("无效的环境变量名")
            return subprocess.run(
                cmd, check=False, env={**os.environ, a.variable: rec["secret"]}
            ).returncode
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, EOFError, ImportError) as error:
        print("apimgr:", error, file=sys.stderr)
        sys.exit(1)
