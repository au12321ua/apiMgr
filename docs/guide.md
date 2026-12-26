# apiMgr 使用指南

[返回项目首页](../README.md)

Windows 便携版双击 **API-Manager.exe**，已配置 PATH 的用户也可运行 `apimgr gui`。左侧按文件名查找，右侧录入来源、Key 和备注。编辑时密钥留空会保留旧值。复制按钮复制已保存的值，剪贴板可能保留历史，使用后请自行清理。Linux 无桌面时直接用命令行。

![apiMgr 界面示例，使用虚构的测试数据](images/apiMgr.png)

窗口和 Agent 调用互相独立。平时可以直接关闭窗口，命令按需启动，用完退出。也可以最小化保留窗口。没有后台服务、网络监听、定时轮询或开机启动项。搜索仅在内存中过滤文件名。用命令行新增或删除记录后，按 F5 刷新窗口列表。

| 快捷键 | 操作 |
| --- | --- |
| Ctrl + N | 新增密钥 |
| Ctrl + F | 聚焦搜索 |
| Ctrl + S | 保存 |
| F5 | 刷新文件名列表 |

## 日常管理

```sh
apimgr add deepseek.api --source https://api.deepseek.com --note "个人开发"
apimgr list
apimgr info deepseek.api
apimgr edit deepseek.api --note "仅用于测试"
apimgr edit deepseek.api --rotate
apimgr delete deepseek.api
```

add 和 --rotate 会隐藏输入。文件名用小写英文字母、数字、下划线和短横线，以字母或数字开头，最多 64 位。可省略 .api。list 只列文件名，info 显示来源和备注，请勿在这些字段放密钥。删除需输入带后缀的文件名。通过 SSH 交互录入时先运行 `ssh linux-host`（将 linux-host 换成你的 SSH 主机名）。

## 给 Agent 的使用说明

### Codex

安装 [apimgr 技能](../skills/apimgr/SKILL.md) 后，Codex 可以按文件名调用本机密钥。新会话可用自然语言，例如「用 deepseek.api 运行当前项目的 task.py」。要明确指定技能，可以写「$apimgr 用 deepseek.api 运行 task.py」。技能负责说明用法，不会给 Agent 增加权限。Windows 和 Linux 的密钥需分别保存。

安装时，将整个 skills/apimgr 文件夹复制到 Codex 用户技能目录，通常是 ~/.codex/skills/apimgr。还需要在该机器上安装 apimgr 命令。

### 其他 Agent

选中已保存的记录，点击下方 **复制指令**，再粘贴到会话并补充实际任务。也可以执行 `apimgr agent deepseek.api` 生成同样的说明。这一步只用文件名，既不打开记录，也不检查密钥是否存在。根据文件名生成的环境变量只是示例，实际使用时以目标程序要求为准。旁边表单中的 **复制密钥** 会把真实凭据放入剪贴板，请勿粘贴给 Agent。

示例指令如下。

> 使用 deepseek.api，通过 `apimgr run deepseek.api DEEPSEEK_API_KEY -- python task.py` 运行任务。程序从 DEEPSEEK_API_KEY 取值。只运行可信程序，不打印密钥、环境变量、请求认证头或含凭据的错误详情，不读取或修改密钥文件。

支持从标准输入接收凭据的程序可用 `apimgr pipe deepseek.api -- mytool --token-stdin`。输入为 UTF-8 密钥，无换行，随后 EOF。run 和 pipe 返回子进程退出码，不过滤子进程输出。请使用实际可执行文件，避免 shell 拼接。Windows 也可直接用 `python apimgr.py run ...`。

## 导入和导出

窗口左下角有 **加密导出** 和 **导入备份**。先保存表单。导出默认包含所有已保存的文件名、密钥、来源和备注，搜索条件不限制导出范围。选中一条且库中有多条时，可在密码窗口切换到 **仅当前记录**。

![设置备份密码（示例数据）](images/password.png)

在同一窗口输入两次密码。首尾空格不计入 12 个字符的最低长度，但会保留在密码中。点击 **显示** 可同时检查两栏，点击 **隐藏** 恢复遮挡。两次输入相同且满足长度要求后，**加密导出** 才可用。按 Esc 取消。

导入时输入密码并点击 **解锁并预览**，输错密码可以在原窗口重试。导入前会提示同名冲突，默认保留本机的版本。两端各自独立，修改后需重新导出、导入。

### Windows 到 linux-host

以下示例中的 linux-host 代表已配置 SSH 的 Linux 主机，请替换为自己的主机名。在 Windows PowerShell 的私人目录里执行，示例文件名每次请换新。输入独立的强密码（至少 12 个字符），不在命令行中写密码。

```powershell
apimgr export keys-01.apimgr
scp .\keys-01.apimgr linux-host:keys-01.apimgr
ssh -t linux-host apimgr import keys-01.apimgr
```

如果用窗口导出，直接从第二行开始，替换为实际文件名。导入时输入相同密码。scp 会覆盖远端同名备份，请使用未占用的文件名。导入不会删除目标机独有记录。用命令行导入后，在已打开的窗口里按 F5 刷新列表，重新选择记录查看更新。

### linux-host 到 Windows

同样从 Windows PowerShell 执行。

```powershell
ssh -t linux-host apimgr export linux-host-01.apimgr
scp linux-host:linux-host-01.apimgr .
apimgr import linux-host-01.apimgr
```

### 选择范围和处理冲突

```sh
apimgr export selected.apimgr --only deepseek.api openai.api
apimgr import selected.apimgr --dry-run
apimgr import selected.apimgr --overwrite
```

- 默认跳过同名记录。--dry-run 只预览数量和冲突文件名。--overwrite 用备份完整替换同名记录，包含密钥、来源和备注，建议先备份目标库。
- 请使用交互终端。备份密码无法找回。每个文件最多 32 MiB，超出时用 --only 分批处理。建议保存到本机支持硬链接的文件系统，例如 NTFS 或 ext4，随后复制到其他介质。
- .apimgr 包使用 scrypt 和 AES-256-GCM，含随机盐和随机 nonce。无需复制原机的 .key 文件。先校验整个包，再以目标机器的本地格式逐条重新加密。普通写入错误会尝试回滚，操作过程中请避免同时修改目标库。断电等情况下不保证整批原子性。
- 仅导入可信来源的备份，完成迁移后妥善保管或清理两端临时备份。密码请与文件分开保管。


## 单独复制密钥到 linux-host（不含来源和备注）

在 Windows PowerShell 中运行以下命令，按需替换两处文件名。

```powershell
apimgr pipe deepseek.api -- ssh linux-host apimgr add deepseek.api --stdin
ssh linux-host apimgr list
```

只传密钥，来源和备注在 linux-host 单独设置。目标同名时拒绝覆盖。明确要更新已有记录时把 add 换为 edit。两端独立，修改或删除不会同步。

## 存储与权限

- Windows 存在 `%LOCALAPPDATA%\apiMgr`，使用当前用户的 DPAPI。便携版更新时请替换整个程序目录，密钥库独立于程序目录。
- Linux 存在 `~/.local/share/apimgr`，目录 700，文件 600。Fernet 密钥为同目录的 .key。请将整个目录视为敏感数据，备份需另行加密，丢失 .key 将无法解密。
- 每个 .api 文件包含加密后的密钥、来源和备注。文件名公开，不要手动改名。run 和 pipe 只读记录，但能任意执行命令的同账户 Agent 仍可获取密钥。需要严格限制时应使用独立账户和仅允许特定请求的服务。沙箱可能需要授权或无法访问当前账户的存储。

## Linux 中文显示与缩放

在桌面终端运行 `apimgr gui`。优先使用 Noto Sans CJK SC，等宽内容使用 DejaVu Sans Mono。若当前 Tk 只能选到 fixed 位图字体，图形入口会检查 /usr/bin/python3 的 Tk 和 cryptography，条件满足时自动切换到系统 Python。此行为只影响图形窗口，不修改 Conda 配置。

默认按 Xft.dpi 或屏幕 DPI 缩放。需要单独调整时可运行 `env APIMGR_SCALE=1.25 apimgr gui`，将 1.25 改为 1、1.5 或 2。实际缩放上限取决于桌面可用空间。

[Linux 主窗口示例](images/linux.png) · [Linux 备份密码窗口示例](images/linux-password.png)
