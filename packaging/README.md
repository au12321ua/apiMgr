# Windows 便携版构建

在干净的 Windows x64 检出目录中，用带 Tk 的 64 位 CPython 3.12 执行。所有命令都从仓库根目录运行。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r packaging/requirements-windows.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m PyInstaller packaging/windows.spec
.\.venv\Scripts\python.exe packaging/release.py
.\.venv\Scripts\python.exe packaging/check_portable.py
```

- `dist/apiMgr-windows-x64.zip` 含图形入口、命令行入口、运行库、使用指南和可选 Codex 技能。构建脚本不会签名。
- `dist/apimgr.py` 是供 Linux 使用的单文件源码，需要 Python、cryptography，以及可选的 Tk。原始安装方式见[项目首页](../README.md)。
- `dist/SHA256SUMS.txt` 用于校验下载文件。Windows 可用 `Get-FileHash`，Linux 可用 `sha256sum`。

发布前只选择这三个文件。不要上传工作目录、虚拟环境、本机密钥库或备份。测试便携版时，脚本将临时覆盖子进程的 LOCALAPPDATA，使用虚构记录并在退出时清理临时目录。
