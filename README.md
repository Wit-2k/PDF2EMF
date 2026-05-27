# PDF2EMF

Windows 上使用的 PDF 转 EMF 小工具，提供一个简明 GUI。

## 特性

- 仅支持 Windows，输出 Windows Enhanced Metafile (`.emf`)。
- 自动模式优先调用 Inkscape 生成矢量 EMF，失败或未安装时回退到位图 EMF。
- 内置位图模式使用 PyMuPDF 渲染 PDF，再通过 Win32 GDI 写入 EMF。
- 支持多 PDF、指定输出目录、页码范围、DPI 设置、后台转换和取消。

## 安装与运行

```powershell
uv sync
uv run pdf2emf
```

矢量模式需要安装 Inkscape。安装后如果不在 PATH 中，可以在界面里手动选择 `inkscape.exe`。

## 下载 Inkscape

推荐从 Inkscape 官方页面下载 Windows 版本：

- 官方下载入口：<https://inkscape.org/release/>
- Windows 下载页：<https://inkscape.org/download/windows/>

如果系统有 `winget`，也可以用项目脚本下载 Inkscape 安装包：

```powershell
.\scripts\download-inkscape.ps1
```

默认下载到 `downloads\inkscape`，不自动安装。下载后可手动运行安装包；也可以直接让脚本启动安装器：

```powershell
.\scripts\download-inkscape.ps1 -Install
```

使用 `-Install` 时，脚本会在安装完成后查找 `inkscape.exe`，将其所在目录加入当前用户的 `Path`，并设置用户环境变量 `INKSCAPE_EXE`。已经打开的终端或 PDF2EMF 程序需要重启后才能读取新的用户环境变量。

Windows on Arm 用户可以下载 ARM64 安装包：

```powershell
.\scripts\download-inkscape.ps1 -Architecture arm64
```

## 模式选择

- `自动（推荐）`：优先矢量，失败后回退到位图，适合日常使用。
- `高质量矢量（Inkscape）`：使用 Inkscape 的 Poppler PDF 导入器，尽量保留公式符号、嵌入图片和矢量图形，效果最好，但依赖 Inkscape，复杂页面会更慢。
- `快速位图（内置）`：速度稳定、兼容性好，输出本质是嵌入位图的 EMF。DPI 越高越清晰，文件也越大。

## 页码范围

留空表示全部页面。也可以输入：

```text
1,3-5,8
```

开放范围也支持：

```text
-3,8-
```

## 查看失败原因

转换过程中，窗口底部日志会显示每一页调用 Inkscape 的完整命令。转换结束后，程序会在输出目录写入 `pdf2emf-last.log`，里面包含失败页的 Inkscape 退出码、`stderr` 和 `stdout`。

如果矢量模式失败，可以先查看这份日志；也可以复制日志里的 `Inkscape 命令` 到 PowerShell 单独运行，通常能看到更完整的 Inkscape 报错。

## 打包 EXE

运行：

```powershell
.\build.ps1
```

脚本使用 PyInstaller 的 `-F -w` 参数打包，结果位于 `dist\Pdf2Emf.exe`。
