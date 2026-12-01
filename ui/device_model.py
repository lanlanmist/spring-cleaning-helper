# -*- coding: utf-8 -*-
"""设备模型（V4 S5.4）：设备页的"刷新 / 连接 / 状态"。

adb 是子进程调用：`devices -l` 要 1~3s，连接还要多跑几次 shell 与 scrcpy。
放在 GUI 线程会把窗口卡住，所以本模块只做三件事：

1. 工作线程里跑 adb（与 S5.3 预览线程同一套做法）；
2. 结果用信号回 GUI 线程**再**改属性——QObject 的属性与 QML 绑定都只在
   GUI 线程被摸；
3. 连接成功后发 `serialSelected`，由 `ui/app.py` 转给预览源，避免"设备页
   选了第二台、预览还在截第一台"。

`threaded=False` 让工作同步执行，测试用它避免 join/超时的抖动。
"""

import threading

from PySide6.QtCore import Property, QObject, Signal, Slot

from adb_service import AdbError


class DeviceModel(QObject):
    """设备列表 + 当前选择 + 连接状态。"""

    devicesChanged = Signal()
    currentChanged = Signal()
    statusChanged = Signal()
    busyChanged = Signal()
    connectedChanged = Signal()
    serialSelected = Signal(str)      # 连接成功：序列号，交给预览源
    # 工作线程 → GUI 线程（AutoConnection：跨线程自动排队、同线程直接调）
    _refreshed = Signal(object)
    # 刷新时顺手读到的对外机型名（serial, 名称）：列表与预览都等它，
    # 用户不用先点「连接」才看得到 HONOR V20（S10 反馈）
    _model_ready = Signal(str, str)
    _connected = Signal(str, str, str)  # serial, 状态文案, 机型名（对外名称）
    _error = Signal(str)
    _note_requested = Signal(str)     # 工作线程记日志，转回 GUI 线程再写

    def __init__(self, log=None, adb=None, params=None, threaded=True,
                 parent=None):
        super().__init__(parent)
        self._log = log or (lambda text: None)
        self._adb_instance = adb
        self._params = params          # 连接时读 scrcpy 勾选项；None 就不追加
        self._threaded = bool(threaded)
        self._devices = []             # [{"serial","model","label"}]
        self._current = -1
        self._status = "未刷新"
        self._busy = False
        self._connected_flag = False
        self._serial = ""
        self._model_name = ""
        self._refreshed.connect(self._apply_refresh)
        self._model_ready.connect(self._apply_model_name)
        self._connected.connect(self._apply_connected)
        self._error.connect(self._apply_error)
        self._note_requested.connect(self._on_note)

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------
    def _get_devices(self):
        return list(self._devices)

    devices = Property(list, _get_devices, notify=devicesChanged)

    def _get_current(self):
        return self._current

    def set_current(self, index):
        try:
            value = int(index)
        except (TypeError, ValueError):
            value = -1
        if value < -1 or value >= len(self._devices):
            value = -1 if not self._devices else 0
        if value == self._current:
            return
        self._current = value
        self.currentChanged.emit()

    currentIndex = Property(int, _get_current, set_current,
                            notify=currentChanged)

    def _get_status(self):
        return self._status

    status = Property(str, _get_status, notify=statusChanged)

    def _get_busy(self):
        return self._busy

    busy = Property(bool, _get_busy, notify=busyChanged)

    def _get_connected(self):
        return self._connected_flag

    connected = Property(bool, _get_connected, notify=connectedChanged)

    def _get_serial(self):
        return self._serial

    serial = Property(str, _get_serial, notify=connectedChanged)

    def _get_model_name(self):
        """对外机型名（HONOR V20 这种）；没连或读不到时是空串。

        预览下方原来显示的是页面角色（`other` / `question`），那是“这一屏
        是什么”，不是机型。机型单独给一份，QML 优先显示它。
        """
        return self._model_name

    modelName = Property(str, _get_model_name, notify=connectedChanged)

    def currentDevice(self):
        """当前选中的 (serial, model)；没选返回 None（测试与连接共用）。"""
        if 0 <= self._current < len(self._devices):
            item = self._devices[self._current]
            return item["serial"], item["model"]
        return None

    def service(self):
        """当前 AdbService 实例（首次调用时建）。

        自动化（`ui/automation_model.py`）必须借用同一份实例：serial 是连在
        实例上的，另起一个 AdbService 会拿到没有 serial 的空壳。
        """
        return self._service()

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    @Slot()
    def refresh(self):
        """刷新设备列表；正在忙就忽略（连点两下不该起两条 adb）。"""
        if self._busy:
            return
        self._set_busy(True)
        self._set_status("正在刷新设备…")
        self._run(self._refresh_worker)

    @Slot()
    def connectTo(self):
        """连接当前选中的设备：取分辨率/密度 → 追加系统设置 → 起 scrcpy。"""
        if self._busy:
            return
        picked = self.currentDevice()
        if picked is None:
            self._log("请先刷新并选择设备。")
            return
        serial, model = picked
        self._set_busy(True)
        self._set_status("正在连接 %s…" % serial)
        self._run(lambda: self._connect_worker(serial, model))

    def stop(self):
        """退出前收尾：scrcpy 子进程跟着 adb 服务一起放掉（daemon 线程不挡退出）。"""
        adb = self._adb_instance
        proc = getattr(adb, "_scrcpy_proc", None)
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    # ------------------------------------------------------------------
    # 工作线程
    # ------------------------------------------------------------------
    def _service(self):
        if self._adb_instance is None:
            from adb_service import AdbService
            self._adb_instance = AdbService()
        return self._adb_instance

    def _run(self, target):
        if self._threaded:
            threading.Thread(target=target, daemon=True,
                             name="qt-device").start()
        else:
            target()

    def _refresh_worker(self):
        try:
            adb = self._service()
            adb.ensure_adb()
            devices = adb.list_devices()
        except AdbError as e:
            self._error.emit("刷新设备失败：%s" % e)
            return
        self._refreshed.emit(list(devices))
        # `devices -l` 只给内部型号（PCT_AL10），对外机型名得再问一次
        # `getprop`。只有一台设备时才问：手机列表页里逐台 getprop 会把
        # 刷新拖慢好几秒，而多设备时连哪台本来就还没定。
        if len(devices) == 1:
            serial = devices[0][0]
            try:
                name = adb.get_model(serial)
            except AdbError:
                name = ""
            if name:
                self._model_ready.emit(serial, name)

    def _connect_worker(self, serial, model):
        adb = self._service()
        adb.serial = serial
        try:
            w, h = adb.get_resolution()
            density = adb.get_density()
        except AdbError as e:
            adb.serial = None
            self._error.emit("连接设备失败：%s" % e)
            return
        # 机型对外名称（HONOR V20）：读不到就退回 devices -l 给的这个型号
        try:
            names = adb.get_model()
        except AdbError:
            names = ""
        if not names:
            names = model

        flags, steps, labels = (self._params.scrcpyFlags()
                                if self._params is not None else ((), (), ()))
        summary = " / ".join(labels) if labels else "未勾选，按 scrcpy 默认参数启动"
        self._note("已连接 %s (%s)，分辨率 %dx%d，密度 %s。"
                   % (names, serial, w, h, density))
        self._note("附加设置：%s。" % summary)
        if "--turn-screen-off" in flags:
            # 真机实测（S6b-6b）：scrcpy 的 `--turn-screen-off` **不会**冻结
            # `adb screencap`——它只关显示输出，`--stay-awake` 维持系统
            # interactive，screencap 照样出实时帧（三帧 sha 全不同）。
            # 当时用 `input keyevent 223` 做实验得出“预览会停帧”是错的：
            # keyevent 会把设备打进 Asleep，跟 scrcpy 不是同一回事。
            self._note("已勾选「关闭手机屏幕」：手机屏会熄灭，右侧预览不受"
                       "影响（仍按实时画面刷新）。")
        for desc, err in adb.apply_shell_steps(steps):
            self._note("设备设置失败（%s）：%s" % (desc, err) if err
                       else "设备设置完成：%s" % desc)
        try:
            used = adb.launch_scrcpy(flags)
        except AdbError as e:
            self._note("scrcpy 未启动：%s" % e)
        else:
            # `launch_scrcpy` 返回的就是一句可读的状态：已启动 / 已在运行 /
            # 跳过（上一次运行留下的镜像窗口还在）。不再在前面套“已启动”。
            self._note("scrcpy 镜像：%s。" % used)
        self._connected.emit(
            serial, "已连接: %s (%s)  %dx%d  密度 %s" % (names, serial, w, h,
                                                        density),
            names)

    def _note(self, text):
        """工作线程里记日志：转成信号回 GUI 线程再写（LogModel 不许跨线程改）。"""
        self._note_requested.emit(text)

    # ------------------------------------------------------------------
    # 回 GUI 线程
    # ------------------------------------------------------------------
    @Slot(str)
    def _on_note(self, text):
        self._log(text)

    @Slot(object)
    def _apply_refresh(self, devices):
        self._set_busy(False)
        ordered = sorted(devices, key=lambda d: d[0])
        self._devices = [{"serial": s, "model": m,
                          "label": "%s - %s" % (s, m)} for s, m in ordered]
        self.devicesChanged.emit()
        if self._devices:
            self.set_current(0)
            self._set_status("发现 %d 台设备" % len(self._devices))
            self._log("发现 %d 台设备。" % len(self._devices))
        else:
            self.set_current(-1)
            self._set_status("未发现设备")
            self._log("未发现已授权的 adb 设备，请检查 USB 连接与调试开关。")

    @Slot(str, str)
    def _apply_model_name(self, serial, model_name):
        """刷新阶段读到的对外机型名：列表那行换成它，预览右下角也跟着变。

        列表里原本写的是 `ro.product.model`（PCT_AL10），跟界面上别处的
        “HONOR V20”对不上，用户会以为取错了设备。
        """
        if not model_name:
            return
        updated = False
        for item in self._devices:
            if item["serial"] == serial and item["model"] != model_name:
                item["model"] = model_name
                item["label"] = "%s - %s" % (serial, model_name)
                updated = True
        if updated:
            self.devicesChanged.emit()
        # 还没连（`_serial` 空）或连的就是这台：预览显示它；连了别的设备就
        # 让 `_apply_connected` 说了算，别把另一台的机型名盖上去。
        if model_name != self._model_name and self._serial in ("", serial):
            self._model_name = model_name
            self.connectedChanged.emit()

    @Slot(str, str, str)
    def _apply_connected(self, serial, status, model_name=""):
        self._set_busy(False)
        self._serial = serial
        self._model_name = model_name or ""
        self._connected_flag = True
        self.connectedChanged.emit()
        self._set_status(status)
        self._log(status + "。")
        self.serialSelected.emit(serial)

    @Slot(str)
    def _apply_error(self, message):
        self._set_busy(False)
        if not message:
            return
        self._set_status(message)
        self._log(message)

    # ------------------------------------------------------------------
    def _set_status(self, text):
        if text == self._status:
            return
        self._status = text
        self.statusChanged.emit()

    def _set_busy(self, flag):
        if bool(flag) == self._busy:
            return
        self._busy = bool(flag)
        self.busyChanged.emit()
