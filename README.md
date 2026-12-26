# apiMgr

轻量的本地 API 密钥管理器，支持 **Windows 和 Linux**。用桌面窗口整理密钥、来源和备注，用命令行把一条密钥传给脚本或 Agent。窗口关闭后仍能调用，无需后台服务。

[下载最新版本](https://github.com/au12321ua/apiMgr/releases/latest) · [使用指南](docs/guide.md) · [Codex 技能](skills/apimgr/SKILL.md)

![apiMgr 桌面窗口，使用示例数据](docs/images/apiMgr.png)

## 快速开始

### Windows x64

从 [Releases](https://github.com/au12321ua/apiMgr/releases/latest) 下载 `apiMgr-windows-x64.zip`，解压整个目录。双击 `API-Manager.exe` 打开窗口，或在解压目录运行 `.\apimgr.exe --help`。两个入口共用 `_internal`，请保留该文件夹。便携版无需安装 Python。

需要在任意目录调用时，将包含 `apimgr.exe` 的文件夹加入用户 PATH，再重新打开终端和 Agent。下文假定可以直接运行 `apimgr`。

### Linux

从同一 Release 下载 `apimgr.py`，使用 Python 3.10+，在对应的 Python 环境安装 `cryptography>=45`。图形窗口还需 Tk、桌面环境和中文字体。无桌面的服务器可以只用命令行。

```sh
# 在下载目录执行，若已安装，先确认是否要替换旧版本
install -Dm700 apimgr.py ~/.local/bin/apimgr
export PATH="$HOME/.local/bin:$PATH"
apimgr --help
```

### 添加一条记录

```sh
apimgr add demo.api --source "Example" --note "个人测试"
apimgr list
apimgr info demo.api
```

在提示时输入密钥。文件名可省略 .api 后缀。用 `apimgr gui` 打开窗口，导入导出时可在窗口内选择范围和设置密码。

## 脚本与 Agent

假设脚本从环境变量 `DEMO_API_KEY` 读取密钥：

```sh
apimgr run demo.api DEMO_API_KEY -- python task.py
```

密钥只传入子进程环境，父终端无需设置该变量。支持从标准输入接收密钥的程序可使用 `apimgr pipe demo.api -- mytool --token-stdin`。在 Linux 上按需将 python 换成 python3。

将 [skills/apimgr](skills/apimgr/SKILL.md) 目录复制到 `~/.codex/skills/apimgr` 后，新 Codex 会话可以使用 `$apimgr`。其他 Agent 可粘贴窗口中 **复制指令** 的内容，或运行 `apimgr agent demo.api` 生成不含密钥的示例。

## 迁移与权限

```sh
apimgr export backup.apimgr
# 将加密文件复制到另一台机器，再执行
apimgr import backup.apimgr --dry-run
apimgr import backup.apimgr
```

导入默认跳过同名记录，显式添加 `--overwrite` 才会覆盖。两台机器各自保存，修改不会自动同步。详见[备份与迁移](docs/guide.md#导入和导出)。

- Windows 使用当前账户的 DPAPI。Linux 使用 Fernet，解密文件与记录放在同一个私有目录，整个目录都需要保护。
- 文件名可见，来源和备注可通过 `info` 查看。不要把凭据写进这些字段。复制密钥时注意剪贴板历史。
- **只向可信程序注入密钥。** 子进程可以读取和输出密钥，apiMgr 不过滤程序输出。同账户下拥有任意命令执行权限的 Agent 仍有能力获取密钥。

## 从源码运行

在 Python 3.10+ 环境中执行：

```sh
python -m pip install -r requirements.txt
python apimgr.py --help
python apimgr.py gui
python -m unittest discover -s tests -v
```

Windows 也可使用 `API-Manager.pyw` 或 `apimgr.cmd`。Linux 没有 DISPLAY 时测试会跳过图形部分。测试使用临时目录和虚构记录。

| 路径 | 内容 |
| --- | --- |
| `apimgr.py` | 可单独分发的程序，含命令行、图形窗口和存储逻辑 |
| `tests/` | 存储、备份、进程调用和界面测试 |
| `docs/` | 使用指南和界面截图 |
| `skills/apimgr/` | 可选的 Codex 技能 |
| `packaging/` | [Windows 构建与发布说明](packaging/README.md) |
