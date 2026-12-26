import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import apimgr as app


class TestVault(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.v = app.Vault(self.root)
        self.key = "fake-demo-123456"
        self.v.save("demo", self.key, "服务", "测试")

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = app.main(list(args), self.root)
        self.assertNotIn(self.key, out.getvalue())
        return code, out.getvalue()

    def test_archive(self):
        path = self.root / "backup.apimgr"
        password = "演示用密码-12345678"
        self.v.save("second", "second-key", "demo-source", "line1\nline2")
        with self.assertRaises(ValueError):
            app.export_archive(self.v, path, "short")
        self.assertFalse(path.exists())
        self.assertEqual(app.export_archive(self.v, path, password), 2)
        with self.assertRaises(ValueError):
            app.export_archive(self.v, path, password)
        data = path.read_bytes()
        for token in (self.key, "demo.api", "demo-source", "测试"):
            self.assertNotIn(token.encode(), data)
        with self.assertRaises(ValueError):
            app.open_archive(path, "wrong")
        records = app.open_archive(path, password)
        dest = app.Vault(self.root / "dest")
        dest.save("demo", "existing")
        self.assertEqual(app.import_plan(dest, records), (["second.api"], ["demo.api"]))
        self.assertEqual(app.restore(dest, records), (1, 1))
        self.assertEqual(dest.read("demo")["secret"], "existing")
        self.assertEqual(app.restore(dest, records, ["demo.api"]), (1, 1))
        for n in self.v.names():
            self.assertEqual(dest.read(n), self.v.read(n))
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(ValueError):
            app.open_archive(path, password)
        path.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            app.open_archive(path, password)

    def test_archive_cli(self):
        path = str(self.root / "subset.apimgr")
        self.v.save("extra", "extra-key")
        with (
            patch("sys.stdin.isatty", return_value=True),
            patch("getpass.getpass", return_value="long-demo-password"),
        ):
            self.cli("export", path, "--only", "demo")
            self.v.save("demo", "new", replace=True)
            self.cli("import", path, "--dry-run", "--overwrite")
            self.assertEqual(self.v.read("demo")["secret"], "new")
            self.cli("import", path)
            self.assertEqual(self.v.read("demo")["secret"], "new")
            self.cli("import", path, "--overwrite")
            self.assertEqual(self.v.read("demo")["secret"], self.key)
            self.assertEqual(len(app.open_archive(path, "long-demo-password")), 1)

    def test_import_rollback(self):
        demo = self.v.read("demo")
        data = [
            dict(demo, secret="replacement"),
            dict(demo, name="new.api"),
            dict(demo, name="last.api"),
        ]
        real = app.publish

        def fail_last(path, *args):
            if path.name == "last.api":
                raise OSError("test")
            real(path, *args)

        with patch.object(app, "publish", fail_last), self.assertRaises(OSError):
            app.restore(self.v, data, ["demo.api"])
        self.assertEqual(self.v.names(), ["demo.api"])
        self.assertEqual(self.v.read("demo"), demo)
        for invalid in (dict(demo, name="../bad.api"), dict(demo, secret=""), demo):
            with self.assertRaises(ValueError):
                app.restore(self.v, [demo, invalid])

    def test_linux_scale(self):
        from unittest.mock import Mock

        screen = Mock()
        screen.winfo_fpixels.return_value = 144
        with patch.dict(os.environ, clear=True), patch.object(app.subprocess, "run") as read:
            read.return_value.stdout = b"Xft.dpi:\t120\n"
            self.assertEqual(app.linux_scale(screen), 1.25)
            read.side_effect = FileNotFoundError
            self.assertEqual(app.linux_scale(screen), 1.5)
            os.environ["APIMGR_SCALE"] = "2"
            self.assertEqual(app.linux_scale(screen), 2)
            os.environ["APIMGR_SCALE"] = "invalid"
            self.assertEqual(app.linux_scale(screen), 1.5)

    def test_metadata(self):
        self.assertEqual(self.cli("list")[1], "demo.api\n")
        self.assertIn("服务", self.cli("info", "demo.api")[1])
        self.cli("edit", "demo", "--note", "new")
        self.assertEqual(self.v.read("demo")["secret"], self.key)
        self.assertEqual(self.v.read("demo")["note"], "new")
        with patch("sys.stdin", io.StringIO("new-key\n")):
            self.cli("edit", "demo", "--stdin")
        self.assertEqual(self.v.read("demo")["secret"], "new-key")
        with patch("builtins.input", return_value="demo.api\r"):
            self.cli("delete", "demo")
        self.assertFalse(self.v.names())

    def test_files(self):
        path = self.root / "demo.api"
        self.assertNotIn(self.key.encode(), path.read_bytes())
        with self.assertRaises(ValueError):
            self.v.save("demo.api", "second")
        if not app.WIN:
            for p in self.root.iterdir():
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        path.write_bytes(path.read_bytes()[:12])
        with self.assertRaises(ValueError):
            self.v.read("demo")

    def test_inputs(self):
        for n in ("../x", "a/b", "COM1", "con", "a.txt", "X", "", r"..\bad"):
            with self.assertRaises(ValueError):
                self.v.read(n)
        for key in ("", "a\nb", "a\0b"):
            with self.assertRaises(ValueError):
                self.v.save("x", key)

    def test_child(self):
        for args, expr in [
            (("run", "demo.api", "DEMO_TEST_KEY"), "os.environ['DEMO_TEST_KEY']"),
            (("pipe", "demo"), "sys.stdin.read()"),
        ]:
            import hashlib

            digest = hashlib.sha256(self.key.encode()).hexdigest()
            code = f"import os,sys,hashlib;sys.exit(17 if hashlib.sha256({expr}.encode()).hexdigest()=='{digest}' else 1)"
            self.assertEqual(self.cli(*args, "--", sys.executable, "-c", code)[0], 17)
        self.assertNotIn("DEMO_TEST_KEY", os.environ)

    def test_agent(self):
        with patch.object(app.Vault, "read", side_effect=AssertionError):
            for name in ("demo.api", "my-project.api", "1test.api", "a" * 64 + ".api"):
                result = self.cli("agent", name)[1]
                self.assertIn("apimgr run " + name + " ", result)
                self.assertFalse("测试" in result)
                self.assertRegex(result, r" [A-Z_][A-Z_0-9]* -- python3? task.py")
        with self.assertRaises(ValueError):
            app.agent_prompt("bad;name")

    @unittest.skipUnless(app.WIN or os.getenv("DISPLAY"), "desktop required")
    def test_gui(self):
        import tkinter as tk

        def visit(root):
            def widgets(w):
                for c in w.winfo_children():
                    yield c
                    yield from widgets(c)

            errors = []
            root.report_callback_exception = lambda kind, exc, trace: errors.append(exc)
            try:
                root.update()
                controls = list(widgets(root))
                entries = [w for w in controls if w.winfo_class() == "Entry"]
                buttons = {w.cget("text"): w for w in controls if w.winfo_class() == "Button"}
                entries[1].insert(0, "gui")
                entries[3].insert(0, self.key)
                buttons["保存密钥"].invoke()
                self.assertEqual(self.v.read("gui")["secret"], self.key)
                root.update()
                self.assertEqual(entries[3].get(), "")
                tree = next(w for w in controls if w.winfo_class() == "Treeview")
                self.assertEqual(tree.selection(), ("gui.api",))
                with (
                    patch.object(root, "clipboard_clear"),
                    patch.object(root, "clipboard_append") as copied,
                ):
                    agent = next(
                        w
                        for w in controls
                        if w.winfo_class() == "Button" and w.cget("text") == "复制指令"
                    )
                    agent.invoke()
                    copied.assert_called_once_with(app.agent_prompt("gui"))
                    self.assertNotIn(self.key, copied.call_args.args[0])
                    buttons["复制密钥"].invoke()
                    copied.assert_called_with(self.key)
                with patch.object(self.v, "names", side_effect=AssertionError):
                    entries[0].insert(0, "demo")
                    root.update()
                self.assertEqual(tree.get_children(), ("demo.api",))
                tree.selection_set("demo.api")
                root.update()
                self.assertEqual(entries[2].get(), "服务")
                entries[2].insert("end", "2")
                with patch("tkinter.messagebox.askyesno", return_value=False):
                    buttons["＋   新增密钥"].invoke()
                    self.assertEqual(entries[2].get(), "服务2")
                entries[0].delete(0, "end")
                root.update()
                with patch("tkinter.messagebox.askyesno", return_value=True):
                    buttons["删除"].invoke()
                    root.update()
                    self.assertEqual(self.v.names(), ["gui.api"])
                file = str(self.root / "gui.apimgr")
                self.v.save("outside", "ignored")
                tree.selection_set("gui.api")
                root.update()

                def fill(dialog):
                    controls = list(widgets(dialog))
                    fields = [w for w in controls if w.winfo_class() == "Entry"]
                    actions = {w.cget("text"): w for w in controls if w.winfo_class() == "Button"}
                    try:
                        password = "gui-demo-password"
                        self.assertTrue(all(w.cget("show") for w in fields))
                        actions["显示"].invoke()
                        self.assertTrue(all(not w.cget("show") for w in fields))
                        actions["显示"].invoke()
                        if len(fields) == 2:
                            options = [w for w in controls if w.winfo_class() == "Radiobutton"]
                            options[-1].invoke()
                            go = actions["加密导出"]
                            fields[0].insert(0, "short")
                            fields[1].insert(0, "short")
                            self.assertEqual(go.cget("state"), "disabled")
                            fields[0].delete(0, "end")
                            fields[0].insert(0, password)
                            self.assertEqual(go.cget("state"), "disabled")
                            fields[1].delete(0, "end")
                            fields[1].insert(0, password)
                        else:
                            go = actions["解锁并预览"]
                            fields[0].insert(0, "wrong")
                            go.invoke()
                            self.assertTrue(dialog.winfo_exists())
                            fields[0].delete(0, "end")
                            fields[0].insert(0, password)
                        self.assertEqual(go.cget("state"), "normal")
                        go.invoke()
                        self.assertFalse(dialog.winfo_exists())
                    finally:
                        if dialog.winfo_exists():
                            dialog.destroy()

                with (
                    patch("tkinter.filedialog.asksaveasfilename", return_value=file),
                    patch("tkinter.filedialog.askopenfilename", return_value=file),
                    patch.object(root, "wait_window", side_effect=fill),
                    patch("tkinter.messagebox.askokcancel", return_value=True),
                ):
                    with patch.object(
                        root, "wait_window", side_effect=lambda dlg: dlg.event_generate("<Escape>")
                    ):
                        buttons["加密导出"].invoke()
                        self.assertFalse(Path(file).exists())
                    buttons["加密导出"].invoke()
                    self.assertTrue(Path(file).is_file())
                    self.assertEqual(len(app.open_archive(file, "gui-demo-password")), 1)
                    self.v.delete("gui")
                    buttons["导入备份"].invoke()
                    root.update()
                    self.assertEqual(self.v.read("gui")["secret"], self.key)
                self.assertEqual(errors, [])
            finally:
                root.destroy()

        with patch.object(tk.Tk, "mainloop", visit), patch("tkinter.messagebox.showerror") as err:
            app.gui(self.v)
            err.assert_not_called()


if __name__ == "__main__":
    unittest.main()
