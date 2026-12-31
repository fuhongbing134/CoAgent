"""Native first-run choice. Do not start authentication or a browser to decide."""
import ctypes


def choose_start(activate, resume=False):
    from webview.guilib import initialize
    ctypes.windll.user32.SetProcessDPIAware()
    initialize("edgechromium")
    from System.Drawing import Font, FontStyle, Size, Color, Point
    from System.Threading import Thread, ThreadStart, ApartmentState
    from System.Windows.Forms import (AutoScaleMode, Form, FormBorderStyle, FormStartPosition,
                                      Button, Label, Timer, DialogResult, Screen)
    result = []
    errors = []

    def show():
        form = Form()
        timer = Timer()
        try:
            form.AutoScaleMode = getattr(AutoScaleMode, "None")
            form.Text = "CoAgent · 开始使用"
            form.StartPosition = FormStartPosition.CenterScreen
            form.MinimizeBox = form.MaximizeBox = False
            form.FormBorderStyle = FormBorderStyle.FixedDialog
            form.BackColor = Color.FromArgb(247, 249, 252)
            screen = Screen.FromControl(form).WorkingArea
            scale = min(form.DeviceDpi / 96, screen.Width / 640, screen.Height / 460)
            px = lambda n: round(n * scale)
            form.ClientSize = Size(px(570), px(372))

            def item(cls, text, y, height, size=10, *, bold=False):
                obj = cls()
                obj.Text = text
                obj.Font = Font("Microsoft YaHei UI", size * scale * 96 / form.DeviceDpi,
                                FontStyle.Bold if bold else FontStyle.Regular)
                obj.Location, obj.Size = Point(px(32), px(y)), Size(px(506), px(height))
                obj.ForeColor = Color.FromArgb(29, 48, 76)
                form.Controls.Add(obj)
                return obj

            item(Label, "欢迎使用 CoAgent", 26, 48, 19, bold=True)
            item(Label, "先选择工作台。你可以稍后再连接服务或添加 Agent。", 78, 42)
            new = item(Button, "恢复已创建的工作台" if resume else "新建工作台", 124, 52, 11, bold=True)
            new.Name = "createWorkspace"
            new.BackColor = Color.FromArgb(31, 91, 179)
            new.ForeColor = Color.White
            new.DialogResult = DialogResult.Yes
            item(Label, "继续核对原创建记录与文件，不会另建或覆盖。" if resume else
                 "自动准备空项目与本地历史，无需配置数据库。", 183, 40)
            existing = item(Button, "打开已有工作台", 231, 52, 11)
            existing.Name = "openWorkspace"
            existing.DialogResult = DialogResult.No
            item(Label, "使用原有项目和数据库。启动后会按原设置处理遗留任务。", 292, 60)
            def wake(*_):
                if activate.is_set():
                    activate.clear()
                    form.Activate()
            timer.Interval = 200
            timer.Tick += wake
            timer.Start()
            value = form.ShowDialog()
            result.append({DialogResult.Yes: "new", DialogResult.No: "existing"}.get(value))
        except Exception as exc:
            errors.append(exc)
        finally:
            timer.Dispose()
            form.Dispose()

    thread = Thread(ThreadStart(show))
    thread.SetApartmentState(ApartmentState.STA)
    thread.Start()
    thread.Join()
    if errors:
        raise RuntimeError("首次启动窗口初始化失败。") from errors[0]
    return result[0]
