# 桌面待办便签 Linux v1.0

面向 Ubuntu 22.04/24.04 GNOME 的轻量桌面待办便签，功能与 Windows v6.0 对齐：
任务编辑、预计耗时、完成划线和次日清理、拖动排序、日历重要事项、提醒、
贴边收起、每日运动与体重目标、主题、字体、置顶、自启动、单实例、自动保存与跨设备云盘同步。

## 运行 AppImage

```bash
chmod +x "桌面待办便签-x86_64.AppImage"
./桌面待办便签-x86_64.AppImage
```

AppImage 已包含 Python 和应用依赖，目标电脑无需安装 Python。首次启动默认注册当前
用户开机启动；右键菜单可以关闭。移动 AppImage 后手动运行一次，即会自动更新启动路径。
如果系统没有安装 FUSE，可使用
`APPIMAGE_EXTRACT_AND_RUN=1 ./桌面待办便签-x86_64.AppImage` 运行。

## Linux 行为

- 数据保存在 `$XDG_DATA_HOME/StickyTodoCN/data.json`；未设置时使用
  `~/.local/share/StickyTodoCN/data.json`。
- 自启动文件位于 `~/.config/autostart/sticky-todo-cn.desktop`，不需要管理员权限，
  不安装服务或后台轮询程序。
- X11 会完整支持左右边缘吸附和负坐标多显示器。
- X11 下拖出顶部或底部后会快速平滑回到当前显示器的可见工作区。
- Wayland 会限制应用设置绝对位置：便签仍可收起为窄标签，但最终位置由桌面系统决定。
- 右键选择“导入数据…”可以导入 Windows v1–v6 的 `data.json`。导入前会备份当前数据；
  窗口位置和自启动设置不会被覆盖。
- 日历右上角提供 `×` 关闭按钮，同时支持 Esc 和点击弹窗外部关闭。
- 默认优先使用 Noto Sans CJK SC；未安装时自动选择可用中文字体或 DejaVu Sans。

## 跨设备同步

- 先安装并登录支持 Linux 的云盘客户端，或挂载一个会自动同步的共享目录。
- 右键选择“同步设置…”，在每台设备上选择同一个云盘文件夹。
- 标题栏云朵可立即同步；启动、重新获得焦点和本地保存后也会自动同步。
- 同步任务、日历、每日运动计划与历史以及体重数据；不覆盖窗口位置、Wayland/X11
  状态、自启动、主题或字体。
- 程序不保存云盘凭据，不启动网络服务，也不进行后台定时轮询。

## 从源码运行

```bash
sudo apt update
sudo apt install python3 python3-tk python3-xlib
python3 src/sticky_todo.py
```

源码模式不会创建开机启动项。运行测试：

```bash
python3 -m unittest discover -s tests -v
```

## 构建 AppImage

在 Ubuntu 22.04 x86_64 中安装构建依赖：

```bash
sudo apt update
sudo apt install python3 python3-venv python3-tk curl libfuse2
chmod +x packaging/linux/build-appimage.sh
packaging/linux/build-appimage.sh
```

生成文件位于 `outputs/linux/桌面待办便签-x86_64.AppImage`。
