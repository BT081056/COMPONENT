# ==========================================
# 1. 內建標準函式庫 (Standard Library)
# ==========================================
import os
import sys
import json
import time
import threading
import glob
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

# GUI 相關內建庫
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

# ==========================================
# 2. 第三方套件 (Third-Party Libraries)
# ==========================================
import pandas as pd

import matplotlib
matplotlib.use('TkAgg')  # 必須在載入 pyplot 或其他 matplotlib 模組前設定 backend
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

# ==========================================
# 3. 本地端 / 自定義模組 (Local Modules)
# ==========================================
from utils import app_state, ConfigManager, get_system_time
from EN2CN import langtrans


# ==========================================
# 基礎設定與常數
# ==========================================
CONFIG_FILE = os.path.join(app_state.exe_dir, "config.json")
DEFAULT_ALERT_TIMES = "07:30, 19:30"
cn_module = langtrans()
TARGET_COLUMN = "Outlimit_Ratio"

THRESHOLDS = {
   'good': {'min': 0.9, 'max': 0.95, 'color': '#F1F98F', 'text': '良好'},
   'warning': {'min': 0.8, 'max': 0.89, 'color': '#ff2525', 'text': '警告'},
   'critical': {'min': 0.5, 'max': 0.69, 'color': '#460000', 'text': '危險'}
}

SIMULATED_DATA = [
   {
       "module": "範例: 範例範例範例範例",
       "action": "retract",
       "timestamp": "2026-13-32 00:30:00",
       "value": 0.85,
       "feedback": ""
   }
]

from event_processor import EVENTProcessor


# 放在檔案開頭附近
def center_window(window, parent):
    """將子視窗置中於父視窗的輔助函式"""
    window.withdraw()
    window.update_idletasks()
    parent_x, parent_y = parent.winfo_x(), parent.winfo_y()
    parent_w, parent_h = parent.winfo_width(), parent.winfo_height()
    win_w, win_h = window.winfo_width(), window.winfo_height()
    
    x = parent_x + (parent_w - win_w) // 2
    y = parent_y + (parent_h - win_h) // 2
    x = max(x, 200)
    y = max(y, 200)
    window.geometry(f"+{x}+{y}")
    window.deiconify()
# ==========================================
# 核心系統功能
# ==========================================


class DataProcessor:
    @staticmethod
    def evaluate_health(value, threshold):
        if value >= threshold: return 'good'
        elif value >= threshold - 0.20: return 'warning'
        else: return 'critical'

    @staticmethod
    def save_exceptions(data_root, exceptions, date_str):
        exception_dir = os.path.join(data_root, "異常資料")
        os.makedirs(exception_dir, exist_ok=True)
        file_path = os.path.join(exception_dir, f"異常_{date_str}.json")
        
        existing_data = []
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                try: existing_data = json.load(f)
                except: pass
        
        existing_keys = {f"{d['module']}_{d['action']}_{d['timestamp']}" for d in existing_data}
        new_entries = []
        for ex in exceptions:
            key = f"{ex['module']}_{ex['action']}_{ex['timestamp']}"
            if key not in existing_keys:
                ex['feedback'] = ex.get('feedback', "")
                new_entries.append(ex)
        
        if new_entries:
            existing_data.extend(new_entries)
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(existing_data, f, indent=4, ensure_ascii=False)
        return len(new_entries)

    @staticmethod
    def cleanup_old_history(data_root):
        exception_dir = os.path.join(data_root, "異常資料")
        if not os.path.exists(exception_dir): return
        now = time.time()
        for f in glob.iglob(os.path.join(exception_dir, "異常_*.json")):
            if os.stat(f).st_mtime < now - 90 * 86400:
                try: os.remove(f)
                except: pass


# ==========================================
# 1. 密碼驗證彈窗組件 (PasswordDialog)
# ==========================================
class PasswordDialog:
    def __init__(self, parent, title="管理員驗證", correct_password="123123"):
        self.parent = parent
        self.correct_password = correct_password
        self.result = False
        self.password_var = tk.StringVar()
        
        self.dialog = tk.Toplevel(parent)
        self.dialog.withdraw()
        self.dialog.title(title)
        self.dialog.geometry("400x220")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        style = ttk.Style()
        style.configure("Error.TLabel", foreground="red")

        main_frame = ttk.Frame(self.dialog, padding="15")
        main_frame.pack(fill="both", expand=True)

        lbl_title = ttk.Label(main_frame, text="管理員驗證", font=("Arial", 14, "bold"))
        lbl_title.pack(pady=(0, 10))

        lbl_desc = ttk.Label(main_frame, text="請輸入管理密碼: 123123")
        lbl_desc.pack()

        entry_frame = ttk.Frame(main_frame)
        entry_frame.pack(pady=8)
        
        self.entry_pwd = ttk.Entry(entry_frame, textvariable=self.password_var, show="*", width=20, font=("Arial", 12))
        self.entry_pwd.pack(side="left", padx=(0, 8))
        
        self.btn_toggle = ttk.Button(entry_frame, text="👁", command=self.toggle_password, width=3)
        self.btn_toggle.pack(side="left")

        self.lbl_error = ttk.Label(main_frame, text="", style="Error.TLabel")
        self.lbl_error.pack(pady=5)

        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(pady=(5, 0))

        ttk.Button(btn_frame, text="取消", command=self.on_cancel).pack(side="left", padx=10)
        ttk.Button(btn_frame, text="確認驗證", command=self.on_verify).pack(side="right", padx=10)
        
        self.entry_pwd.bind("<Return>", lambda event: self.on_verify())
        self.entry_pwd.focus()
        center_window(self.dialog, self.parent)

    def toggle_password(self):
        if self.entry_pwd.cget("show") == "*":
            self.entry_pwd.config(show="")
            self.btn_toggle.config(text="🙈")
        else:
            self.entry_pwd.config(show="*")
            self.btn_toggle.config(text="👁")

    def on_verify(self):
        pwd = self.password_var.get()
        if pwd == self.correct_password:
            self.result = True
            self.dialog.destroy()
        else:
            self.lbl_error.config(text="❌ 密碼錯誤，請重試")
            self.dialog.winfo_toplevel().after(100, lambda: self.lbl_error.config(text="❌ 密碼錯誤"))
            self.entry_pwd.delete(0, tk.END)
            self.entry_pwd.focus()

    def on_cancel(self):
        self.result = False
        self.dialog.destroy()

    def show(self):
        self.dialog.wait_window()
        return self.result


# ==========================================
# 2. 功能設定視窗 (FeatureConfig) - 核心修改
# ==========================================
class FeatureConfig:
    def __init__(self, parent, config_manager=None):
        self.parent = parent
        self.config_manager = config_manager or ConfigManager
        
        # 載入配置
        self.config = self.config_manager.load()
        
        # 確保 is_mandatory 有預設值
        if "is_mandatory" not in self.config or self.config["is_mandatory"] is None:
            self.config["is_mandatory"] = False

        self.dialog = tk.Toplevel(parent)
        self.dialog.title("設定")
        # 1. 擴大視窗尺寸為 520x500，確保各解析度下皆能完整顯示
        self.dialog.geometry("520x500")
        self.dialog.resizable(True, True)  # 允許縮放以防不同字體 DPI 溢出
        center_window(self.dialog, self.parent)
        
        self.dialog.transient(parent)
        self.dialog.grab_set()

        self.feature_name = tk.StringVar()
        
        # 從 config 讀取初始值
        self.is_mandatory = tk.BooleanVar(value=self.config.get("is_mandatory", False))
        self.min_ms_var = tk.DoubleVar(value=self.config.get("min_valid_ms", 10.0))
        
        main_frame = ttk.Frame(self.dialog, padding="15")
        main_frame.pack(fill="both", expand=True)

        # 2. ⭐ 優先將底部按鈕固定在最底層 (避免被上方元件擠出畫面)
        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(side="bottom", fill="x", pady=(10, 0))
        ttk.Button(btn_frame, text="關閉 / Close", command=self.dialog.destroy).pack(side="right", padx=10)

        # 3. 頂部標題
        ttk.Label(main_frame, text="設定", font=("Arial", 16, "bold")).pack(side="top", pady=(0, 10))

        # --- 強制性勾選區塊 ---
        frame_mandatory = ttk.LabelFrame(main_frame, text="彈窗強制回復設定", padding=10)
        frame_mandatory.pack(side="top", fill="x", pady=6)

        self.chk_mandatory = ttk.Checkbutton(
            frame_mandatory, 
            text="強制回復異常元件檢查結果", 
            variable=self.is_mandatory,
            command=self.on_mandatory_toggle
        )
        self.chk_mandatory.pack(anchor="w", pady=3)

        self.lbl_mandatory_info = tk.Label(
            frame_mandatory, 
            text="請謹慎操作。", 
            fg="orange",
            height=1
        )
        self.lbl_mandatory_info.pack(anchor="w", pady=2)
        
        if self.is_mandatory.get():
            self.lbl_mandatory_info.config(text="   ✅ 已設定為強制性檢查並回覆")
        else:
            self.lbl_mandatory_info.pack_forget()

        # --- 數據過濾門檻區塊 ---
        frame_filter = ttk.LabelFrame(main_frame, text="數據過濾設定", padding=10)
        frame_filter.pack(side="top", fill="x", pady=6)

        ms_row = ttk.Frame(frame_filter)
        ms_row.pack(fill="x", pady=3)

        ttk.Label(ms_row, text="低於此數值將被視為雜訊剔除 :").pack(side="left", padx=(0, 5))
        self.entry_min_ms = ttk.Entry(ms_row, textvariable=self.min_ms_var, width=8)
        self.entry_min_ms.pack(side="left", padx=5)

        self.lbl_filter_msg = ttk.Label(frame_filter, text="預設值為 10 (適用氣缸伸縮, 其他可依照特性修改)", foreground="gray", font=("Arial", 9))
        self.lbl_filter_msg.pack(anchor="w", pady=2)

        btn_save_ms = ttk.Button(frame_filter, text="儲存門檻", command=self.save_min_ms)
        btn_save_ms.pack(anchor="e", pady=3)

    def save_min_ms(self):
        """驗證並儲存最小耗時門檻"""
        try:
            val = float(self.min_ms_var.get())
            if val < 0:
                self.lbl_filter_msg.config(text="❌ 門檻數值不能小於 0", foreground="red")
                return
            
            self.config = self.config_manager.load()
            self.config["min_valid_ms"] = val
            self.config_manager.save(self.config)
            self.lbl_filter_msg.config(text=f"✅ 已成功更新門檻為 {val:.1f} ms", foreground="green")
            messagebox.showinfo("成功", f"有效耗時門檻已更新為 {val:.1f} ms！\n下次掃描資料時將套用新門檻。")
        except ValueError:
            self.lbl_filter_msg.config(text="❌ 請輸入有效的數值", foreground="red")

    def on_mandatory_toggle(self):
        """處理強制性勾選的邏輯 - 無論勾選或取消都需二次確認，並即時回寫 config"""
        # 獲取即將變更的目標值（尚未寫入 BooleanVar，因 command 在變更後觸發，所以 is_mandatory.get() 已是新值）
        new_value = self.is_mandatory.get()
        
        # 根據新值決定確認訊息
        if new_value:
            # 即將設為強制性
            confirm_msg = (
                "確定設為【強制性回覆】嗎？\n\n"
                "⚠️ 將強制人員回覆異常元件狀態，不檢查就無法關閉。\n\n"
                "確定繼續？"
            )
            success_msg = "✅ 已設定為強制性 (Mandatory)"
            info_color = "green"
        else:
            # 即將取消強制性
            confirm_msg = (
                "確定要取消【強制性回覆】設定嗎？\n\n"
                "⚠️ 人員可直接無視異常元件內容且關閉!!\n\n"
                "確定繼續？"
            )
            success_msg = "⚠️ 已取消強制性，變為選擇性 (Optional)"
            info_color = "orange"
        
        # 二次確認
        confirm = messagebox.askyesno("確認變更", confirm_msg)
        
        if not confirm:
            # 用戶取消，回退勾選狀態（恢復原值）
            self.is_mandatory.set(not new_value)
            return  # 不更新 config
        
        self.config = self.config_manager.load()
        self.config["is_mandatory"] = new_value
        
        # 立即寫入文件（即時回寫）
        self.config_manager.save(self.config)
        
        # 更新 UI 提示
        if new_value:
            self.lbl_mandatory_info.config(text=f"   {success_msg}", fg=info_color)
            self.lbl_mandatory_info.pack(anchor="w", pady=2)
        else:
            self.lbl_mandatory_info.config(text=f"   {success_msg}", fg=info_color)
            self.lbl_mandatory_info.pack(anchor="w", pady=2)
            # 可選：延遲隱藏或保持顯示
            # self.lbl_mandatory_info.pack_forget()
# ==========================================
# 3. 告警時間設定視窗
# ==========================================
class AlertTimeConfig:
    def __init__(self, parent, config_manager=None):
        self.parent = parent
        self.config_manager = config_manager or ConfigManager
        self.config = self.config_manager.load()
        self.dialog = tk.Toplevel(parent)
        center_window(self.dialog, self.parent)
        self.dialog.title("告警時間設定")
        self.dialog.geometry("300x350")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        raw = self.config.get("alert_times", DEFAULT_ALERT_TIMES)
        self.time_list = [t.strip() for t in raw.split(",") if t.strip()]
        
        f = ttk.Frame(self.dialog, padding="5")
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="系統將在以下時間點自動檢查異常並彈窗提醒", foreground="gray").pack()

        # List Area
        lf = ttk.LabelFrame(f, text="", padding=5)
        lf.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(lf, height=3, width=10, font=("Arial", 11), selectmode=tk.SINGLE)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        [self.listbox.insert(tk.END, t) for t in sorted(self.time_list)]

        # Control Area
        cf = ttk.LabelFrame(f, text="新增時間", padding=10)
        cf.pack(fill="x", pady=5)
        
        # Input Row
        tf = ttk.Frame(cf)
        tf.pack(fill="x", pady=5)
        self.hour_var = tk.StringVar(value="00")
        self.minute_var = tk.StringVar(value="00")
        tk.Label(tf, text="小時:").pack(side="left", padx=(0, 3))
        self.hour_spin = tk.Spinbox(tf, from_=0, to=23, width=4, textvariable=self.hour_var, font=("Arial", 11), justify="center", format="%02.0f")
        self.hour_spin.pack(side="left", padx=2)
        tk.Label(tf, text=":", font=("Arial", 12, "bold")).pack(side="left", padx=2)
        self.minute_spin = tk.Spinbox(tf, from_=0, to=59, width=4, textvariable=self.minute_var, font=("Arial", 11), justify="center", format="%02.0f", increment=1)
        self.minute_spin.pack(side="left", padx=2)
        tk.Label(tf, text="分鐘").pack(side="left", padx=(3, 0))

        # Hints & Buttons
        self.lbl_hint = tk.Label(cf, text="⚠️ 時間範圍需在 00:00 ~ 23:59 之間", foreground="gray", font=("Arial", 9))
        self.lbl_hint.pack(anchor="w", pady=(3, 0))
        
        bf = ttk.Frame(cf)
        bf.pack(fill="x", pady=8)
        ttk.Button(bf, text=" ＋ 新增", command=self.add_time).pack(side="left", padx=5)
        ttk.Button(bf, text="Del 刪除", command=self.remove_time).pack(side="left", padx=5)

        self.lbl_msg = ttk.Label(f, text="", font=("Arial", 9))
        self.lbl_msg.pack(pady=3)

        # Bottom Buttons
        btf = ttk.Frame(f)
        btf.pack(side="bottom", pady=0)
        ttk.Button(btf, text="儲存並關閉", command=self.save_and_close).pack(side="left", padx=10)
        ttk.Button(btf, text="取消", command=self.dialog.destroy).pack(side="left", padx=10)
        
        self.hour_spin.focus()

    def validate_time(self, hour_str, minute_str):
        """驗證小時與分鐘是否合法，回傳 (是否成功, 錯誤訊息)"""
        try:
            hour = int(hour_str)
            minute = int(minute_str)
            if not (0 <= hour <= 23):
                return False, "小時必須在 0 ~ 23 之間"
            if not (0 <= minute <= 59):
                return False, "分鐘必須在 0 ~ 59 之間"
            return True, ""
        except ValueError:
            return False, "請輸入有效的數字"

    def _set_hint_error(self, message):
        """設定為錯誤提示（紅色）"""
        self.lbl_hint.config(text=f"❌ {message}", foreground="red")

    def _set_hint_normal(self):
        """恢復為正常提示（灰色）"""
        self.lbl_hint.config(text="⚠️ 時間範圍需在 00:00 ~ 23:59 之間", foreground="gray")

    def add_time(self):
        hour_str = self.hour_var.get().strip()
        minute_str = self.minute_var.get().strip()
        
        is_valid, error_msg = self.validate_time(hour_str, minute_str)
        if not is_valid:
            self._set_hint_error(error_msg)
            self.lbl_msg.config(text="")
            return
        
        hour = int(hour_str)
        minute = int(minute_str)
        formatted = f"{hour:02d}:{minute:02d}"
        
        if formatted in self.time_list:
            self._set_hint_error(f"{formatted} 已存在")
            self.lbl_msg.config(text="")
            return
        
        self._set_hint_normal()
        self.time_list.append(formatted)
        self.time_list.sort()
        self._refresh_listbox()
        
        self.hour_var.set("00")
        self.minute_var.set("00")
        self.lbl_msg.config(text=f"✅ 已新增 {formatted}", foreground="green")

    def remove_time(self):
        selection = self.listbox.curselection()
        if not selection:
            self._set_hint_error("請先選擇要刪除的時間")
            self.lbl_msg.config(text="")
            return
        
        self._set_hint_normal()
        idx = selection[0]
        removed = self.listbox.get(idx)
        self.time_list.remove(removed)
        self.listbox.delete(idx)
        self.lbl_msg.config(text=f"✅ 已刪除 {removed}", foreground="green")

    def _refresh_listbox(self):
        self.listbox.delete(0, tk.END)
        for t in self.time_list:
            self.listbox.insert(tk.END, t)

    def save_and_close(self):
        """⭐ 將 time_list 寫入 self.config 並儲存到檔案"""
        if not self.time_list:
            self._set_hint_error("至少需要保留一組告警時間")
            self.lbl_msg.config(text="")
            return
        
        # 組合成字串格式 "HH:MM, HH:MM"
        times_str = ", ".join(self.time_list)
        
        # ⭐ 寫入 self.config
        self.config["alert_times"] = times_str
        
        # ⭐ 呼叫 config_manager.save() 寫回 config.json
        self.config_manager.save(self.config)
        
        self.dialog.destroy()
# ==========================================
# 主介面與應用程式
# ==========================================
class HealthMonitorApp:
    def __init__(self, container):
        self.root = container  
        self.config = ConfigManager.load()
        self.is_auto_running = False
        self.is_scanning = False 
        self.scan_timer = None
        self.alert_timer = None
        self.last_check_day = ""
        self.scanned_data = {} 
        self.parse_alert_times()
        self.setup_ui()
        self.start_alert_monitor()
        self._auto_search_and_set()  
        if self.config.get("is_auto_running", False):
            self.thread_safe_log("偵測到上次為自動執行狀態，1 秒後恢復背景掃描...")
            self.root.after(1000, self.toggle_auto_run)
        else:
            self.root.after(500, self.toggle_auto_run)
        

    def station_set_lang(self, path):
        parts = []
        while path:
            path, tail = os.path.split(path)
            if tail: parts.insert(0, tail)
            else:
                if path: parts.insert(0, path)
                break
        if parts: cn_module.set_station(parts[-2])
        else: cn_module.set_station("BCM-S4")


    def _auto_search_and_set(self):
        target_dir = app_state.data_dir
        self.station_set_lang(target_dir)
        if target_dir:
            self.base_path_var.set(target_dir)  
            self.config["data_root"] = target_dir
        else:
            current_path = self.config.get("data_root", "")
            self.base_path_var.set(current_path)

    def parse_alert_times(self):
        raw_times = self.config.get("alert_times", DEFAULT_ALERT_TIMES)
        self.alarm_times = {t.strip() for t in raw_times.split(",") if t.strip()}
        
    def thread_safe_log(self, message):
        def _append():
            self.log_text.config(state='normal')
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
            self.log_text.see(tk.END)
            self.log_text.config(state='disabled')
        self.root.after(0, _append)

    def setup_ui(self):
        style = ttk.Style()
        style.theme_use('clam')

        top_frame = ttk.Frame(self.root, padding=0)
        top_frame.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(top_frame, text="資料目錄:").grid(row=0, column=0, padx=0, pady=0, sticky=tk.W)
        self.base_path_var = tk.StringVar()
        tk.Entry(top_frame, textvariable=self.base_path_var, width=40).grid(row=0, column=1, padx=0, pady=0)
        ttk.Button(top_frame, text="瀏覽", command=self.browse_folder).grid(row=0, column=2, padx=0, pady=0)
        ttk.Button(top_frame, text="路徑自搜索", command=self.base_path_reset).grid(row=0, column=3, padx=0, pady=0)

        ttk.Label(top_frame, text="告警時間: ［無異常不彈窗］").grid(row=1, column=0, padx=2, pady=2, sticky=tk.W)
        self.alert_time_var = tk.StringVar(value=self.config.get("alert_times", DEFAULT_ALERT_TIMES))
        # 改為唯讀顯示，僅透過「設定」視窗修改
        alert_display = ttk.Entry(top_frame, textvariable=self.alert_time_var, width=40, state="disabled")
        alert_display.grid(row=1, column=1, padx=2, pady=2)
        ttk.Button(top_frame, text="設定時間", command=self.open_alert_config).grid(row=1, column=2, padx=2, pady=2)        
        
        ttk.Button(top_frame, text="開啟LOG", command=self.open_trace_folder).grid(row=1, column=3, padx=2, pady=2)
        ttk.Button(top_frame, text="管理", command=self.trigger_add_feature).grid(row=1, column=4, padx=2, pady=2)
        
        btn_frame = ttk.Frame(top_frame)
        btn_frame.grid(row=2, column=0, columnspan=4, pady=10, sticky=tk.W)
        
        self.btn_auto = ttk.Button(btn_frame, text="自動執行", command=self.toggle_auto_run)
        self.btn_auto.pack(side=tk.LEFT, padx=5)
        self.btn_scan = ttk.Button(btn_frame, text="掃描近5日", command=self.toggle_run)
        self.btn_scan.pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="彈窗測試", command=self.show_alarm_popup).pack(side=tk.LEFT, padx=5)

        ttk.Label(btn_frame, text="異常閾值:").pack(side=tk.LEFT, padx=(10, 5))
        display_threshold = self.config.get("anomaly_threshold", 0.90) * 100
        self.thresh_var = tk.DoubleVar(value=display_threshold)
        ttk.Entry(btn_frame, textvariable=self.thresh_var, width=6).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="儲存閾值", command=self.update_settings).pack(side=tk.LEFT, padx=5)

        self.status_lbl = tk.Label(btn_frame, text="狀態：閒置中", fg="blue", font=("微軟正黑體", 10, "bold"))
        self.status_lbl.pack(side=tk.LEFT, padx=20)

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(expand=True, fill=tk.BOTH, padx=10, pady=5)

        self.tab_realtime = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_realtime, text="即時健康度統計(1小時內 < 3筆不顯示)")
        self.tree_realtime = ttk.Treeview(self.tab_realtime, show="headings")
        self.tree_realtime.pack(expand=True, fill=tk.BOTH, padx=2, pady=2)
        self.tree_realtime.bind("<Double-1>", self.on_realtime_click)
        self.refresh_tree_columns() 

        self.tab_history = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_history, text="歷史異常回查 (3個月)")
        
        hist_top = ttk.Frame(self.tab_history)
        hist_top.pack(fill=tk.X, padx=2, pady=2)
        ttk.Label(hist_top, text="搜尋格式=YYYYMMDD或 空白= 近10日").pack(side=tk.LEFT, padx=5)
        self.search_date_var = tk.StringVar(value=datetime.now().strftime("%Y%m%d"))
        ttk.Entry(hist_top, textvariable=self.search_date_var, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(hist_top, text="↻ 刷新模組", command=self.refresh_module_list).pack(side=tk.LEFT, padx=5)
        ttk.Label(hist_top, text="模組:").pack(side=tk.LEFT, padx=(15, 5))
        self.search_module_var = tk.StringVar(value="全部")
        self.module_combo = ttk.Combobox(hist_top, textvariable=self.search_module_var, values=["全部"], width=25, state="readonly")
        self.module_combo.pack(side=tk.LEFT, padx=5)
        ttk.Button(hist_top, text="查詢", command=self.search_history).pack(side=tk.LEFT, padx=10)


        hist_cols = ("date", "module", "action", "time", "value", "feedback", "timestamp_raw")
        self.tree_history = ttk.Treeview(self.tab_history, columns=hist_cols, show="headings")
        # 隱藏最後一個用來排序的 timestamp_raw 欄位
        self.tree_history.column("timestamp_raw", width=0, stretch=tk.NO)
        for col, text in zip(hist_cols, ["日誌日期", "模組名稱", "動作", "時間", "異常數值", "基準範圍"]):
            self.tree_history.heading(col, text=text, command=lambda c=col: self.sort_treeview(c))
            self.tree_history.column(col, width=90, anchor=tk.CENTER)
            
        self.tree_history.column("timestamp_raw", width=0, stretch=tk.NO)
        self.tree_history.heading("timestamp_raw", text="")
        self.tree_history.pack(expand=True, fill=tk.BOTH, padx=2, pady=2)
        self.sort_directions = {col: False for col in hist_cols}
        
        log_frame = ttk.LabelFrame(self.root, text="系統日誌")
        log_frame.pack(fill=tk.BOTH, padx=10, pady=5)
        self.log_text = scrolledtext.ScrolledText(log_frame, height=8, state='disabled', bg="#f4f4f4")
        self.log_text.pack(fill=tk.BOTH, padx=2, pady=2)
        self.thread_safe_log("系統初始化完成。")
        self.root.update_idletasks()
        # ==========================================
        # 新增：基準線管理 (Baseline) 分頁
        # ==========================================
        self.tab_baseline = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_baseline, text="基準線調整")

        # 頂部控制列
        base_ctrl_frame = ttk.Frame(self.tab_baseline)
        base_ctrl_frame.pack(fill=tk.X, padx=5, pady=5)

        ttk.Button(base_ctrl_frame, text="↻ 刷新列表", command=self.refresh_baseline_list).pack(side=tk.LEFT, padx=5)
        ttk.Button(base_ctrl_frame, text="⚠ 刪除並重新學習選定模組", command=self.reset_selected_baseline).pack(side=tk.LEFT, padx=5)
        ttk.Label(base_ctrl_frame, text="💡 提示：重置後，系統將忽略過去數據，從現在起蒐集新數據建立新基準。", foreground="gray").pack(side=tk.LEFT, padx=15)

        # 列表顯示區
        base_cols = ("module_key", "mean", "std", "count", "reset_time")
        self.tree_baseline = ttk.Treeview(self.tab_baseline, columns=base_cols, show="headings")
        
        for col, text, width in zip(
            base_cols, 
            ["模組與動作", "已鎖定均值 (ms)", "標準差", "累積樣本數", "上次重置時間"],
            [200, 120, 100, 100, 180]
        ):
            self.tree_baseline.heading(col, text=text)
            self.tree_baseline.column(col, width=width, anchor=tk.CENTER)
            
        self.tree_baseline.pack(expand=True, fill=tk.BOTH, padx=5, pady=5)
        self.refresh_baseline_list()



    def refresh_baseline_list(self):
        """刷新基準線管理列表 (改良版：直接掃描實體檔案)"""
        # 1. 清空現有列表
        for item in self.tree_baseline.get_children():
            self.tree_baseline.delete(item)
            
        self.config = ConfigManager.load()
        module_reset_times = self.config.get("module_reset_times", {})
        
        # 2. 取得目標資料夾路徑
        baseline_dir = os.path.join(self.base_path_var.get(), "COMPONENT", "BASELINE")
        if not os.path.exists(baseline_dir):
            return  # 若目錄不存在代表還沒生成任何基準，直接返回
            
        # 3. 掃描實體 json 檔案 (完美相容舊版檔案)
        json_files = glob.glob(os.path.join(baseline_dir, "*.json"))
        all_part = cn_module.get_stations_list()
        for json_path in json_files:
            filename = os.path.basename(json_path)
            module_key = filename.replace(".json", "")
            if '_' in module_key:
                remodule_key = module_key.split('_')[0]
            if remodule_key in all_part:
                all_part.remove(remodule_key)
            
            reset_time = module_reset_times.get(module_key, "未曾獨立重置")
            mean_val, std_val, count_val = 0.0, "-", "-"
            is_locked = False
            
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    b_data = json.load(f)
                    mean_val = b_data.get('mean', 0.0)
                    std_val = f"{b_data.get('std', 0):.2f}"
                    count_val = b_data.get('count', 0)
                    is_locked = b_data.get('locked', False)
            except Exception: 
                continue # 檔案讀取失敗跳過

            # 💡 增加狀態標示，讓您一眼看出是否已經收集完穩態數據
            status = "🔒 已鎖定" if is_locked else f"⏳ 收集中"

            self.tree_baseline.insert("", "end", iid=module_key, values=(
                f"{module_key} {cn_module.translate(remodule_key)} [{status}]", 
                f"{mean_val:.2f}", 
                std_val, 
                count_val, 
                
            ))
        for module_key in all_part:
            status = '沒數據'
            
            self.tree_baseline.insert("", "end", iid=module_key, values=(
                f"{module_key} {cn_module.translate(module_key)} [{status}]", 0, '-', 0, "  "
            ))
            

    def open_trace_folder(self):
        """極簡版：直接透過 Windows 內建指令開啟資料夾"""
        base_path = self.base_path_var.get().strip()
        trace_dir = os.path.join(base_path, "COMPONENT", "CLEAN_EVENT")
        
        # 檢查資料夾是否存在
        if os.path.exists(trace_dir):
            os.startfile(trace_dir)  # Windows 專屬的最簡單開檔/開資料夾指令
            self.log(f"已開啟資料夾: {trace_dir}")
        else:
            messagebox.showwarning("提示", f"找不到資料夾：\n{trace_dir}")
    def reset_selected_baseline(self):
        """清除選定模組的基準，並設定新的重置時間標記"""
        selected_item = self.tree_baseline.selection()
        if not selected_item:
            messagebox.showwarning("提示", "請先選擇要重置的模組！")
            return
            
        item_values = self.tree_baseline.item(selected_item[0], "values")
        raw_display_key = item_values[0]
        
        # 從顯示字串中提取真正的 module_key
        if " [" in raw_display_key:
            module_key = raw_display_key.split(" [")[0]
        else:
            module_key = raw_display_key
            
        if not messagebox.askyesno("確認重置", f"確定要重置【{module_key}】的基準線嗎？\n\n系統將會清除該模組目前的健康標準，並強制從『現在起』的數據重新進行穩態學習。"):
            return

        # 1. 寫入專屬的重置時間 (時光機相容)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if hasattr(self, 'get_system_time'):
            now_str = get_system_time().strftime("%Y-%m-%d %H:%M:%S")
        self.config = ConfigManager.load()
        if "module_reset_times" not in self.config:
            self.config["module_reset_times"] = {}
        self.config["module_reset_times"][module_key] = now_str
        
        # 2. 從設定中刪除已鎖定的基準
        if module_key in self.config.get("baselines", {}):
            del self.config["baselines"][module_key]
            
        ConfigManager.save(self.config)
        
        # 3. 刪除實體檔案 (JSON 與 RAW 暫存)
        baseline_dir = os.path.join(self.base_path_var.get(), "COMPONENT", "BASELINE")
        json_path = os.path.join(baseline_dir, f"{module_key}.json")
        raw_path = os.path.join(baseline_dir, f"{module_key}_raw.csv")
        
        try:
            if os.path.exists(json_path): os.remove(json_path)
            if os.path.exists(raw_path): os.remove(raw_path)
        except Exception as e:
            self.thread_safe_log(f"刪除基準實體檔案失敗: {e}")

        self.thread_safe_log(f"已重置 {module_key}，從 {now_str} 之後的數據將被視為新基準計算來源。")
        
        # ===== 修改點：手動更新列表，顯示「收集中」狀態 =====
        # 找到該模組在列表中的項目
        for item_id in self.tree_baseline.get_children():
            item_vals = self.tree_baseline.item(item_id, "values")
            if item_vals[0].startswith(module_key):
                # 更新該項目的狀態為「收集中」，並顯示新的重置時間
                self.tree_baseline.item(item_id, values=(
                    f"{module_key} [⏳ 收集中]",
                    "-",  # 均值未知
                    "-",  # 標準差未知
                    0,    # 樣本數歸零
                    now_str  # 顯示新的重置時間
                ))
                break
        else:
            # 如果找不到（可能原本就沒有），則新增一筆
            self.tree_baseline.insert("", "end", values=(
                f"{module_key} [⏳ 收集中]",
                "-",
                "-",
                0,
                now_str
            ))

    
    def sort_treeview(self, col):
        """
        點擊表頭時觸發的排序邏輯 (極簡版)
        """
        items = self.tree_history.get_children()
        if not items:
            return

        is_ascending = not self.sort_directions[col]
        self.sort_directions[col] = is_ascending

        col_idx = self.tree_history["columns"].index(col)
        raw_ts_idx = self.tree_history["columns"].index("timestamp_raw")

        data_to_sort = []
        for item in items:
            values = self.tree_history.item(item, 'values')
            # 提取 (行ID, 顯示值, 隱藏的原始時間戳)
            data_to_sort.append((item, values[col_idx], values[raw_ts_idx]))

        def sort_key(item_tuple):
            _, val, raw_ts = item_tuple
            
            # 若為日期或時間，直接拿隱藏的 timestamp_raw 字串比對
            if col in ("date", "time"):
                return str(raw_ts)
                
            # 若為數值，拔除單位轉為浮點數
            if col == "value":
                try:
                    return float(str(val).replace(" ms", "").strip())
                except ValueError:
                    return 0.0
                    
            return str(val)

        sorted_data = sorted(data_to_sort, key=sort_key, reverse=not is_ascending)

        for index, (item, _, _) in enumerate(sorted_data):
            self.tree_history.move(item, '', index)
            



    def update_settings(self):
        try:
            val = float(self.thresh_var.get())
            if 0 < val <= 100:
                internal_val = val / 100.0
                self.config = ConfigManager.load()
                self.config["anomaly_threshold"] = internal_val
                ConfigManager.save(self.config)
                self.thread_safe_log(f"健康度閾值已更新為: {internal_val} ({val}%)")
                # 閾值變更後，自動重新觸發背景掃描，讓介面與告警庫同步
                self.scan_data()
            else:
                messagebox.showerror("錯誤", "請輸入 0 到 100 之間的數值。")
        except:
            messagebox.showerror("錯誤", "數值格式不正確。")

    def refresh_module_list(self):
        modules = set()
        if hasattr(self, 'csv_files'):
            for f in self.csv_files:
                filename = os.path.basename(f).replace(".csv", "")
                if '_' in filename:
                    module, action = filename.split('_', 1)
                    module = cn_module.translate(module)
                    modules.add(module)
        self.module_combo.config(values=["全部"] + sorted(list(modules)))

    def refresh_tree_columns(self):
        now = get_system_time()
        self.last_5_days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(5)]
        #self.last_5_days = [(datetime(2026, 6, 30, 23, 23, 0) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(5)]
        columns = ["module", "action"] + self.last_5_days
        self.tree_realtime.configure(columns=columns)
        self.tree_realtime.heading("module", text="模組")
        self.tree_realtime.column("module", width=180, anchor=tk.W)
        self.tree_realtime.heading("action", text="動作")
        self.tree_realtime.column("action", width=180, anchor=tk.W)
        #self.tree_realtime.heading("count", text="數據平均數", anchor=tk.CENTER)
        #self.tree_realtime.column("count", width=100, anchor=tk.CENTER)
        
        for day in self.last_5_days:
            display_date = datetime.strptime(day, "%Y-%m-%d").strftime("%m/%d")
            self.tree_realtime.heading(day, text=display_date)
            self.tree_realtime.column(day, width=70, anchor=tk.CENTER)

    def base_path_reset(self):
        app_state.reset()
        current_path = self.base_path_var.get()
        new_path = app_state.data_dir
        if str(new_path) != str(current_path):
            self.base_path_var.set(new_path)

    def browse_folder(self):
        folder = filedialog.askdirectory(initialdir=self.base_path_var.get())
        self.station_set_lang(folder)
        if folder:
            self.base_path_var.set(folder)
            app_state.set_data_dir(folder) 
            self.config["data_root"] = folder
            ConfigManager.save(self.config)

    def open_alert_config(self):
        """開啟告警時間設定視窗，關閉後自動刷新主畫面顯示"""
        config_window = AlertTimeConfig(self.root)
        self.root.wait_window(config_window.dialog)
        
        # 視窗關閉後，重新載入配置並刷新顯示
        self.config = ConfigManager.load()
        self.alert_time_var.set(self.config.get("alert_times", DEFAULT_ALERT_TIMES))
        self.parse_alert_times()
        self.thread_safe_log(f"告警時間設定已更新: {self.alert_time_var.get()}")
    def toggle_run(self):
        self.scan_data_all = True
        self.scan_data()

    def toggle_auto_run(self):
        self.scan_data_all = False
        if self.is_auto_running:
            self.is_auto_running = False
            self.btn_auto.config(text="自動執行")
            if not self.is_scanning:
                self.status_lbl.config(text="停止運行", fg="blue")
            if self.scan_timer: self.root.after_cancel(self.scan_timer)
        else:
            self.is_auto_running = True
            self.btn_auto.config(text="停止自動執行")
            self.status_lbl.config(text="等待00分/20分/40分執行", fg="green")
            self.scan_data()
        self.config = ConfigManager.load()
        self.config["is_auto_running"] = self.is_auto_running
        ConfigManager.save(self.config)

    def scan_data(self):
        if self.is_scanning: return
        self.is_scanning = True
        self.btn_scan.config(state=tk.DISABLED)
        self.status_lbl.config(text="狀態：資料掃描中...", fg="orange")
        self.refresh_tree_columns()
        self.clear_results(realtime_only=True)
        self.data_root = self.base_path_var.get()
        threading.Thread(target=self._async_scan_core, args=(self.data_root,), daemon=True).start()

    def _async_scan_core(self, data_root):
        all_exceptions = []
        ui_display_rows = []
        temp_scanned_data = {}
        scan_error_msg = None
        
        threshold = self.config.get("anomaly_threshold", 0.90)

        try:
            processor = EVENTProcessor()
            processor.set_app_config(self.config)
            processor.set_logger(self.thread_safe_log)
            if self.scan_data_all: 
                processor.auto_process_and_feedback(base_path=data_root)
            else: 
                processor.one_process_and_feedback(base_path=data_root)
            
            search_pattern = os.path.join(data_root, "COMPONENT", "CLEAN_EVENT", "*", "*.csv")
            self.csv_files = glob.glob(search_pattern)
            today_date_str = get_system_time().strftime("%Y-%m-%d")

            # 封裝單一 CSV 的處理邏輯，供多執行緒調用
            def process_csv(file_path):
                local_temp = {}
                local_ui = []
                local_exc = []
                
                filename = os.path.basename(file_path).replace(".csv", "")
                if '_' not in filename: 
                    return local_temp, local_ui, local_exc
                
                part_en, action_en = filename.split('_', 1)
                module_cn = cn_module.translate(part_en)
                action_cn = cn_module.translate(action_en)
                
                try:
                    df = pd.read_csv(file_path, usecols=lambda c: c in ['timestamp', TARGET_COLUMN])
                    if TARGET_COLUMN not in df.columns or 'timestamp' not in df.columns: 
                        return local_temp, local_ui, local_exc
                    
                    df['timestamp'] = pd.to_datetime(df['timestamp'], format='%Y-%m-%d %H:%M:%S', errors='coerce')
                    df['DateStr'] = df['timestamp'].dt.strftime("%Y-%m-%d")
                    df = df.dropna(subset=['timestamp'])
                    
                    local_temp[(module_cn, action_cn)] = {
                        'file_path': file_path, 'part_en': part_en, 'action_en': action_en
                    }
                    rates_row = []
                    latest_health_status = 'unknown'
                    grouped = df.groupby('DateStr')
                    for day in self.last_5_days:
                        if day in grouped.groups:
                            day_df = grouped.get_group(day)
                            if len(day_df) > 0:
                                day_avg = day_df[TARGET_COLUMN].mean()
                                health_status = DataProcessor.evaluate_health(day_avg, threshold)
                                rates_row.append(f"{day_avg:.2%}")
                                if day == today_date_str: latest_health_status = health_status
                                
                                anomalies = day_df[day_df[TARGET_COLUMN] < threshold]
                                for _, row in anomalies.iterrows():
                                    local_exc.append({
                                        "module": module_cn, "action": action_cn,
                                        "timestamp": row['timestamp'].strftime("%Y-%m-%d %H:%M:%S"),
                                        "value": float(row[TARGET_COLUMN]), "feedback": ""
                                    })
                        else: 
                            rates_row.append("-")
                    
                    if not rates_row == ['-']*5:
                        local_ui.append(([module_cn, action_cn] + rates_row, latest_health_status))
                except Exception as e:
                    print(f"解析 CSV 失敗: {e}")
                    
                return local_temp, local_ui, local_exc

            # 利用 ThreadPoolExecutor 並發執行所有 CSV 檔案處理
            with ThreadPoolExecutor(max_workers=4) as executor:
                # 提交所有任務
                future_to_file = {executor.submit(process_csv, f): f for f in self.csv_files}
                
                # 使用 as_completed 並設置超時，避免卡死
                from concurrent.futures import as_completed, TimeoutError
                try:
                    for future in as_completed(future_to_file, timeout=300): # 假設單次掃描不超過5分鐘
                        try:
                            r_temp, r_ui, r_exc = future.result()
                            temp_scanned_data.update(r_temp)
                            ui_display_rows.extend(r_ui)
                            all_exceptions.extend(r_exc)
                        except Exception as e:
                            print(f"線程任務執行失敗: {e}")
                except TimeoutError:
                    scan_error_msg = "掃描超時：部分文件處理時間過長，已強制結束。"
                    self.thread_safe_log(scan_error_msg)

            self.scanned_data = temp_scanned_data
            
        except Exception as ex:
            scan_error_msg = f"非預期核心掃描錯誤: {ex}"
            print(scan_error_msg)
            try:
                self.thread_safe_log(scan_error_msg)
            except:
                pass
        # 傳遞錯誤訊息以便在 UI 上顯示
        self.root.after(0, self._async_scan_finish, ui_display_rows, all_exceptions, scan_error_msg)


    def _save_execution_log(self, scan_type, status, total_modules, new_exceptions_count, extra_msg=""):
        """
        將每次執行的時間與結果儲存到 logs 資料夾中的 CSV 或 TXT 記錄檔
        """
        try:
            log_dir = os.path.join(app_state.exe_dir, "logs", "EVENT_AC")
            os.makedirs(log_dir, exist_ok=True)
            
            # 以當月為單位建立記錄檔 (例: execution_202610.csv)
            now_dt = get_system_time()
            log_filename = f"{now_dt.strftime('%Y%m')}.csv"
            log_filepath = os.path.join(log_dir, log_filename)
            
            # 準備記錄內容
            log_entry = {
                "執行時間": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
                "執行模式": scan_type,             # "自動定時" 或 "手動掃描近5日"
                "執行狀態": status,                # "成功" 或 "異常中斷"
                "掃描模組數": total_modules,       # 統計到的模組數量
                "新增異常筆數": new_exceptions_count,# 今日新增的異常筆數
                "備註": extra_msg
            }
            
            log_df = pd.DataFrame([log_entry])
            
            # 若檔案不存在則寫入包含標頭，若存在則以 append (追加) 模式寫入
            if not os.path.exists(log_filepath):
                log_df.to_csv(log_filepath, index=False, encoding="utf-8-sig")
            else:
                log_df.to_csv(log_filepath, mode='a', header=False, index=False, encoding="utf-8-sig")
                
        except Exception as e:
            self.thread_safe_log(f"寫入 logs 記錄失敗: {e}")

    def _async_scan_finish(self, ui_display_rows, all_exceptions, error_msg=None):
        """
        掃描完成回調，確保 UI 狀態重置
        """
        new_count = 0
        scan_mode = "手動掃描近5日" if getattr(self, 'scan_data_all', False) else "自動定時"
        
        try:
            today_str = get_system_time().strftime("%Y%m%d")
            for row_data, tag in ui_display_rows:
                self.tree_realtime.insert("", "end", values=row_data, tags=(tag,))

            if all_exceptions:
                try:
                    result = DataProcessor.save_exceptions(self.data_root, all_exceptions, today_str)
                    new_count = int(result) if result is not None else 0
                    self.thread_safe_log(f"統計完成：今日新增 {new_count} 筆未記錄時段異常。")
                except Exception as e:
                    self.thread_safe_log(f"儲存異常資料失敗: {e}")
                    new_count = 0  # 確保異常時計數為0
            else: 
                self.thread_safe_log("統計完成：今日設備狀態未檢測到新異常")
            
            # 如果有掃描錯誤，記錄日誌
            if error_msg:
                self.thread_safe_log(f"⚠️ 掃描過程警告: {error_msg}")

            # ==========================================
            # 🌟 儲存執行時間與結果到 logs 資料夾
            # ==========================================

            try:
                status_text = "成功" if not error_msg else "部分成功/超時"
                extra_msg = f"處理 {len(ui_display_rows)} 個模組，新增 {new_count} 筆異常"
                if error_msg:
                    extra_msg += f" | 錯誤: {error_msg}"
                    
                self._save_execution_log(
                    scan_type=scan_mode,
                    status=status_text,
                    total_modules=len(ui_display_rows),
                    new_exceptions_count=new_count,
                    extra_msg=extra_msg
                )
                
            except Exception as e:
                self.thread_safe_log(f"寫入執行日誌失敗: {e}")

        except Exception as e:
            # 【關鍵修改】：即使 UI 更新過程出錯，也要確保狀態重置，避免永久卡死
            print(f"UI 更新失敗: {e}")
            self.thread_safe_log(f"UI 更新異常: {e}")
        finally:
            # 【關鍵修改】：無論前面是否發生異常，都必須執行以下代碼來重置狀態
            self.is_scanning = False
            if hasattr(self, 'btn_scan') and self.btn_scan is not None:
                self.btn_scan.config(state=tk.NORMAL)
            
            # 更新狀態標籤
            self._update_status_label(error_msg)
            # 調度下一次掃描
            if hasattr(self, '_schedule_next_scan'):
                self._schedule_next_scan()
                
    def _update_status_label(self, error_msg=None):
        """輔助方法：更新狀態標籤，提高可讀性"""
        if not hasattr(self, 'status_lbl') or self.status_lbl is None:
            return
            
        if error_msg:
            text = "狀態：掃描完成(有警告)"
            fg_color = "orange"
        elif getattr(self, 'is_auto_running', False):
            text = "狀態：等待00分/20分/40分執行"
            fg_color = "green"
        else:
            text = "狀態：閒置中"
            fg_color = "blue"
        
        self.status_lbl.config(text=text, fg=fg_color)
        
    def _schedule_next_scan(self):
        if not self.is_auto_running:
            return

        now = datetime.now()
        current_minute = now.minute
        
        # 定义目标分钟列表
        targets = [0, 20, 40]
        next_target_minute = None
        
        # 寻找下一个目标
        for t in targets:
            if current_minute < t:
                next_target_minute = t
                break
        
        # 如果当前时间已经过了今天所有的目标点，则设定为下一小时的第一个目标点
        if next_target_minute is None:
            next_target_minute = targets[0] # 即 20
            
            # 构造下一小时的时间
            next_time = (now + timedelta(hours=1)).replace(minute=next_target_minute, second=0, microsecond=0)
        else:
            # 构造当前小时的下一个目标时间
            next_time = now.replace(minute=next_target_minute, second=0, microsecond=0)

        # 计算毫秒延迟
        delta = next_time - now
        delay_ms = int(delta.total_seconds() * 1000)
        
        # 防止计算误差导致延迟为 0 或负数
        if delay_ms <= 0:
            delay_ms = 1000

        # 设置定时器
        self.scan_timer = self.root.after(delay_ms, self.scan_data)

    def on_realtime_click(self, event):
        item_id = self.tree_realtime.selection()
        if not item_id: return
        values = self.tree_realtime.item(item_id[0]).get('values', [])
        if len(values) < 2: return
        module, action = values[0], values[1]
        data_dict = self.scanned_data.get((module, action))
        if not data_dict: return
        
        file_path = data_dict['file_path']
        
        try:
            # 這裡假設我們只需要最近 30 天的數據來繪圖，大幅減少 read_csv 的 IO 和解析時間
            df = pd.read_csv(file_path, usecols=['timestamp', TARGET_COLUMN, 'Median', 'Max', 'Min'])
            df['timestamp'] = pd.to_datetime(df['timestamp'], format='%Y-%m-%d %H:%M:%S', errors='coerce')
            #cutoff_time = datetime.now() - timedelta(days=30)
            #df = df[df['timestamp'] >= cutoff_time]
            #if not df.empyt:
            self.show_distribution_popup(module, action, data_dict, df)    
            
        except Exception as e:
            import traceback
            # 打印完整錯誤堆疊到日誌，以便定位真實錯誤源
            error_trace = traceback.format_exc()
            self.thread_safe_log(f"完整錯誤堆疊:\n{error_trace}")
            
            messagebox.showerror(
                "處理失敗", 
                f"錯誤類型: {type(e).__name__}\n錯誤訊息: {str(e)}\n\n請查看日誌獲取詳細堆疊追蹤。"
            )
        
        
    def show_distribution_popup(self, module, action, data_dict, df):
        popup = tk.Toplevel(self.root)
        popup.title(f"{module} - {action} 數據分佈")
        popup.geometry("900x700")
        popup.grab_set()
        center_window(popup, self.root)
        
        part_en = data_dict['part_en']
        action_en = data_dict['action_en']
        threshold = self.config.get("anomaly_threshold", 0.90)
        
        info_frame = ttk.Frame(popup, padding=10)
        info_frame.pack(fill=tk.X)
        
        mean_value = df[TARGET_COLUMN].mean()
        health_status = DataProcessor.evaluate_health(mean_value, threshold)
        
        ttk.Label(info_frame, text=f"模組: {module}", font=("微軟正黑體", 12, "bold")).pack(side=tk.LEFT, padx=15)
        ttk.Label(info_frame, text=f"動作: {action}", font=("微軟正黑體", 12, "bold")).pack(side=tk.LEFT, padx=5)
        tk.Label(info_frame, text=f"當前評級: {THRESHOLDS[health_status]['text']}", font=("微軟正黑體", 12, "bold"), fg=THRESHOLDS[health_status]['color']).pack(side=tk.LEFT, padx=20)
        
        main_paned = tk.PanedWindow(popup, orient=tk.VERTICAL)
        main_paned.pack(expand=True, fill=tk.BOTH, padx=10, pady=5)
        chart_frame = ttk.Frame(main_paned)
        main_paned.add(chart_frame, height=350)
        
        fig = Figure(figsize=(10, 4), dpi=100)
        ax1 = fig.add_subplot(1, 2, 1)
        
        # 1. 確保數據排序並萃取出日期
        df_sorted = df.sort_values('timestamp').copy()
        df_sorted['date'] = df_sorted['timestamp'].dt.date
        
        # 2.只處理最近 20 天
        unique_dates = sorted(df_sorted['date'].unique())
        if len(unique_dates) > 20:
            cutoff_date = unique_dates[-20] # 取得倒數第 20 天的日期
            df_sorted = df_sorted[df_sorted['date'] >= cutoff_date]
        
        dates = df_sorted['date'].unique()
        daily_health = df_sorted.groupby('date')[TARGET_COLUMN].mean() * 100
        
        # 畫出每日走勢 (加上 'o' 圓點標記讓單日數據更清楚)
        ax1.plot(daily_health.index, daily_health.values, 'b-o', alpha=0.7, linewidth=1.5)
        # 遍歷 THRESHOLDS 字典，為每個狀態繪製對應的閾值線
        for status, props in THRESHOLDS.items():
            y_val = props['min'] * 100
            color = props['color']
            label = props['text']
            # 繪製水平線
            ax1.axhline(y=y_val, color=color, linestyle='--', alpha=0.7, label=f"{label} ({y_val:.0f}%)")
            
        # 可選：顯示圖例，讓用戶知道哪條線代表什麼
        #ax1.legend(loc='lower left', fontsize=8)
        ax1.set_ylabel('每日平均健康度 (%)', fontdict={'family': 'Microsoft JhengHei', 'size': 11})
        ax1.tick_params(axis='x', rotation=45)
        ax1.set_ylim(0, 105)
               
        ax2 = fig.add_subplot(1, 2, 2)
        
        
        # 畫出常態分佈的盒鬚圖 (使用 Median)
        box_data = [df_sorted[df_sorted['date'] == d]['Median'].dropna() for d in dates]
        ax2.boxplot(box_data, patch_artist=True,
            boxprops=dict(facecolor='skyblue', color='black', alpha=0.7),
            medianprops=dict(color='black'))
        ax2.set_xticklabels(dates, rotation=45, ha='right')  # 手動設定標籤
        
        # 🌟 萃取每日的絕對極大值 (Max 的最大值) 與絕對極小值 (Min 的最小值)
        daily_max = [df_sorted[df_sorted['date'] == d]['Max'].max() for d in dates]
        daily_min = [df_sorted[df_sorted['date'] == d]['Min'].min() for d in dates]
        
        # 🌟 將極端值畫成紅/綠色的三角點疊加在圖上
        x_positions = range(1, len(dates) + 1) # 1, 2, 3... 對應每一天的箱子位置
        
        fig.tight_layout()
        canvas = FigureCanvasTkAgg(fig, master=chart_frame)
        canvas.draw()
        canvas.get_tk_widget().pack(expand=True, fill=tk.BOTH)
        
        list_container = ttk.LabelFrame(main_paned, text="異常明細點 (超出基本範圍之 ms 數據)", padding=10)
        main_paned.add(list_container, height=250)
        tree_frame = ttk.Frame(list_container)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        
        tree_cols = ("module", "action", "ms", "base_range", "time")
        tree = ttk.Treeview(tree_frame, columns=tree_cols, show="headings", height=8)
        tree.heading("module", text="模組")
        tree.heading("action", text="動作")
        tree.heading("ms", text="ms 數值")
        tree.heading("base_range", text="基本範圍")
        tree.heading("time", text="發生時間")
        tree.column("module", width=120, anchor=tk.CENTER)
        tree.column("action", width=80, anchor=tk.CENTER)
        tree.column("ms", width=100, anchor=tk.CENTER)
        tree.column("base_range", width=150, anchor=tk.CENTER)
        tree.column("time", width=180, anchor=tk.CENTER)
        
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        error_file = os.path.join(self.base_path_var.get(), "COMPONENT", "ERROR_EVENT", part_en, f"{part_en}_{action_en}.csv")
        has_data = False
        if os.path.exists(error_file):
            try:
                err_df = pd.read_csv(error_file).sort_values('timestamp', ascending=False)
                for _, row in err_df.iterrows():
                    tree.insert("", "end", values=(module, action, f"{row['ms']:.2f}", str(row.get('base_range', '-')), str(row['timestamp'])))
                has_data = True
            except: pass
            
        if not has_data: tree.insert("", "end", values=("-", "-", "無任何異常落點", "-", "-"))
        # ================= 加入以下記憶體回收邏輯 =================
        def on_popup_close():
            # 徹底清空 Figure 內容並釋放 Matplotlib 記憶體
            fig.clf()
            plt.close(fig)
            popup.destroy()
            
        # 覆寫視窗的 [X] 關閉按鈕行為
        popup.protocol("WM_DELETE_WINDOW", on_popup_close)
    def search_history(self):
        """觸發歷史查詢，啟動背景執行緒防卡死"""
        # 防止使用者重複點擊按鈕開啟多個執行緒
        if getattr(self, 'is_searching_history', False):
            self.thread_safe_log("歷史查詢提示：目前已有查詢正在進行中，請稍候。")
            return
            
        self.is_searching_history = True
        
        date_input = self.search_date_var.get().strip().replace("-", "")
        module_filter = self.search_module_var.get()
        data_root = self.base_path_var.get()
        
        # 清空舊列表，並顯示「查詢中...」提示
        self.clear_results(history_only=True)
        self.tree_history.insert("", "end", iid="loading_msg", values=("", "", "", "⏳ 查詢中，請稍候...", "", "", ""))
        
        # 啟動背景執行緒
        threading.Thread(target=self._async_search_history, args=(date_input, module_filter, data_root), daemon=True).start()

    def _async_search_history(self, date_input, module_filter, data_root):
        """在背景執行緒中進行耗時的 CSV 讀寫與篩選"""
        target_date_str = ""
        target_dates_set = set()
        
        # 判斷日期邏輯：如果是全部，改為近10日
        is_last_10_days = False
        if date_input == "" or date_input == "全部":
            is_last_10_days = True
            # 相容時光機功能，計算近 10 日的日期字串 (YYYY-MM-DD)
            now = get_system_time()
            for i in range(10):
                target_dates_set.add((now - timedelta(days=i)).strftime("%Y-%m-%d"))
        elif len(date_input) == 8:
            target_date_str = f"{date_input[:4]}-{date_input[4:6]}-{date_input[6:]}"
        else:
            target_date_str = date_input 
            
        error_dir = os.path.join(data_root, "COMPONENT", "ERROR_EVENT")
        results = []
        
        if not os.path.exists(error_dir): 
            self.root.after(0, self._async_search_finish, [], "歷史查詢提示：目前尚未生成『ERROR_EVENT』資料夾，或指定路徑下無數據。", target_date_str, is_last_10_days, module_filter)
            return

        target_files = glob.glob(os.path.join(error_dir, "*", "*.csv"))

        if not target_files:
            self.root.after(0, self._async_search_finish, [], "歷史查詢提示：找不到任何 ERROR_EVENT 歷史紀錄檔案。", target_date_str, is_last_10_days, module_filter)
            return

        for file_path in target_files:
            bname = os.path.basename(file_path).replace(".csv", "")
            if '_' not in bname: continue
            
            part_en, action_en = bname.split('_', 1)
            module_cn = cn_module.translate(part_en)
            action_cn = cn_module.translate(action_en)
            
            if module_filter != "全部" and module_cn != module_filter:
                continue
                
            try:
                # 這裡若未來資料量更大，可加入 engine='pyarrow' 參數加速
                df = pd.read_csv(file_path)
                if 'timestamp' not in df.columns or 'ms' not in df.columns: continue
                
                # 日期篩選
                if is_last_10_days:
                    # 篩選近 10 日：擷取 timestamp 前 10 個字元進行比對
                    df = df[df['timestamp'].astype(str).str[:10].isin(target_dates_set)]
                elif target_date_str:
                    df = df[df['timestamp'].astype(str).str.startswith(target_date_str)]
                    
                if df.empty: continue
                
                for _, row in df.iterrows():
                    ts = str(row['timestamp'])
                    if " " in ts:
                        date_part, time_part = ts.split(" ", 1)
                    else:
                        date_part, time_part = ts, ""
                        
                    ms_val = float(row['ms'])
                    base_range = row.get('base_range', '未記錄')
                    
                    # 將符合條件的資料暫存於列表中
                    results.append((
                        date_part, 
                        module_cn, 
                        action_cn, 
                        time_part[:10], 
                        f"{ms_val:.2f} ms",
                        f": {base_range}",
                        ts
                    ))
            except Exception as e: 
                self.thread_safe_log(f"讀取歷史檔案 {bname} 時發生錯誤: {e}")
                
        # 執行完畢，將結果交給主執行緒更新 UI
        self.root.after(0, self._async_search_finish, results, "", target_date_str, is_last_10_days, module_filter)

    def _async_search_finish(self, results, error_msg, target_date_str, is_last_10_days, module_filter):
        """返回主執行緒，將收集好的結果一次性寫入 Treeview"""
        self.is_searching_history = False
        
        # 移除「查詢中...」的提示 (或是直接清空表單)
        self.clear_results(history_only=True)
        
        if error_msg:
            self.thread_safe_log(error_msg)
            return

        # 批次寫入資料
        for row in results:
            self.tree_history.insert("", "end", values=row)
            
        display_date = "近10日" if is_last_10_days else (target_date_str if target_date_str else "全部")
        self.thread_safe_log(f"歷史查詢完成：條件 [日期:{display_date}, 模組:{module_filter}]，共查獲 {len(results)} 筆異常紀錄。")



    def clear_results(self, realtime_only=False, history_only=False):
        if not history_only:
            for item in self.tree_realtime.get_children(): self.tree_realtime.delete(item)
        if not realtime_only:
            for item in self.tree_history.get_children(): self.tree_history.delete(item)

    def start_alert_monitor(self):
        self._check_alarm_loop()

    def _check_alarm_loop(self):
        try:
            now = datetime.now()
            current_time_str = now.strftime("%H:%M")
            if current_time_str in self.alarm_times and getattr(self, 'last_triggered_minute', '') != current_time_str:
                self.last_triggered_minute = current_time_str
                today_str = get_system_time().strftime("%Y%m%d")
                json_path = os.path.join(self.base_path_var.get(), "異常資料", f"異常_{today_str}.json")
                if os.path.exists(json_path):
                    self.show_alarm_popup(auto_trigger=True)
        except Exception as e: print(e)
        self.root.after(10000, self._check_alarm_loop)
        
        
    def show_alarm_popup(self, auto_trigger=False):
        """
        異常告警彈窗 (優化版：已回饋數據免彈窗)
        """
        self.config = ConfigManager.load()
        switch_MP = self.config.get("is_mandatory", False)

        # =========================================================
        # 第一階段：資料載入與過濾 (先判斷有無異常，再決定是否建視窗)
        # =========================================================
        today_str = get_system_time().strftime("%Y%m%d")
        base_path = self.base_path_var.get() if hasattr(self, 'base_path_var') and hasattr(self.base_path_var, 'get') else "./"
        json_path = os.path.join(base_path, "異常資料", f"異常_{today_str}.json")
        threshold = self.config.get("anomaly_threshold", 0.90)
        
        raw_exceptions = []
        is_simulated = True
        has_real_file = False
        
        if os.path.exists(json_path):
            has_real_file = True
            try: 
                with open(json_path, 'r', encoding='utf-8') as f:
                    file_data = json.load(f)
                    # 💡 核心過濾機制：只抓取 低於閾值 且 尚未填寫 feedback 的數據
                    raw_exceptions = [
                        ex for ex in file_data 
                        if float(ex.get('value', 1.0)) < threshold and not ex.get('feedback', '').strip()
                    ]
                    if raw_exceptions:
                        is_simulated = False
            except Exception: pass

        # 💡 攔截機制：如果所有異常都已處理完畢
        if auto_trigger:
            if has_real_file and not raw_exceptions:
                self.thread_safe_log("💡 告警時間檢查：今日異常皆已回饋完畢，取消彈窗。")
                return
            elif not has_real_file:
                return # 無檔案直接退出
        else:
            # 手動點擊「彈窗測試」時的防呆提示
            if has_real_file and not raw_exceptions:
                messagebox.showinfo("提示", "今日所有異常皆已完成回饋，目前無待處理項目！\n\n(系統將載入模擬測試資料供檢視 UI)")

        # 若無未處理的真實異常，且是「手動測試」才會走到這一步載入模擬數據
        if not raw_exceptions:
            simulated_data = globals().get('SIMULATED_DATA', [])
            raw_exceptions = [ex for ex in simulated_data if float(ex.get('value', 1.0)) < threshold]
            if not raw_exceptions: 
                raw_exceptions = simulated_data.copy()
            is_simulated = True

        # =========================================================
        # 第二階段：確認有待處理項目後，才建立 Toplevel 視窗
        # =========================================================
        popup = tk.Toplevel(self.root)
        popup.withdraw()
        popup.title("⚠️ 設備異常告警處理" + (" [強制處理模式]" if switch_MP else ""))
        popup.geometry("600x400")
        
        # 強制模式設定 (禁用 X, Alt+F4, Escape)
        if switch_MP:
            def on_close_attempt(event=None):
                popup.attributes("-topmost", False) # 💡 先解除置頂，確保警告視窗能顯示在最上層
                messagebox.showwarning("警告", "強制模式下，請填寫完畢後點擊右下方『確認完成並關閉』按鈕！", parent=popup)
                popup.attributes("-topmost", True)  # 💡 關閉警告後恢復置頂
                return "break"
            
            popup.protocol("WM_DELETE_WINDOW", on_close_attempt)
            popup.bind("<Alt-F4>", on_close_attempt)
            popup.bind("<Escape>", on_close_attempt)
            popup.attributes("-topmost", True)

        # 介面佈局 (Header)
        header_frame = ttk.Frame(popup)
        header_frame.pack(fill="x", padx=10, pady=10)

        title_text = "以下模組偵測到異常狀況，請盡速確認並填寫回饋："
        if switch_MP:
            title_text += " (🔒 強制模式：必須完成處理)"
        
        ttk.Label(header_frame, text=title_text, font=("微軟正黑體", 12, "bold"), foreground="red").pack(side="top", anchor="w")
        ttk.Label(header_frame, text="💡 提示：雙擊任意一行即可修改回饋 | 相同模組與動作已自動合併", font=("微軟正黑體", 9), foreground="gray").pack()

        # 7. 合併相同模組與動作
        merged_dict = {}
        for ex in raw_exceptions:
            key = (ex.get('module', ''), ex.get('action', ''))
            val = float(ex.get('value', 1.0))
            if key not in merged_dict:
                merged_dict[key] = ex.copy()
                merged_dict[key]['_count'] = 1
            else:
                if val < float(merged_dict[key].get('value', 1.0)):
                    c = merged_dict[key]['_count']
                    merged_dict[key] = ex.copy()
                    merged_dict[key]['_count'] = c + 1
                else:
                    merged_dict[key]['_count'] += 1
        
        exceptions = list(merged_dict.values())
        exceptions.sort(key=lambda x: float(x.get('value', 1.0)))
        
        ttk.Label(header_frame, text=f"共 {len(exceptions)} 筆異常", font=("微軟正黑體", 10), foreground="blue").pack(side="right")

        # 8. Treeview 列表區域
        list_container = ttk.Frame(popup)
        list_container.pack(fill="both", expand=True, padx=10, pady=5)
        self.feedback_vars = {} 
        
        try:
            tree = self._create_exception_treeview(list_container, popup, exceptions, is_simulated)
        except AttributeError:
            # 💡 修改：移除 value 欄位
            tree = ttk.Treeview(list_container, columns=("module", "action", "feedback"), show="headings")
            tree.heading("module", text="模組"); tree.heading("action", text="動作")
            tree.heading("feedback", text="回饋狀態")
            tree.pack(fill="both", expand=True)

        # 9. 底部按鈕區
        bottom_frame = ttk.Frame(popup)
        bottom_frame.pack(side="bottom", fill="x", pady=10)
        
        def mark_all(val):
            for var in self.feedback_vars.values(): var.set(val)
            for idx in self.feedback_vars.keys():
                current_values = list(tree.item(str(idx))["values"])
                # 💡 修改：因為拔除了異常值欄位，長度變成 >= 3，feedback 的索引變成 2
                if len(current_values) >= 3:
                    current_values[2] = val
                    tree.item(str(idx), values=tuple(current_values))
        
        ttk.Button(bottom_frame, text="全部標記 檢查正常", command=lambda: mark_all("檢查正常")).pack(side="left", padx=10)
        ttk.Button(bottom_frame, text="全部標記 手動調整已正常", command=lambda: mark_all("手動調整已正常")).pack(side="left", padx=10)
        ttk.Button(bottom_frame, text="全部標記 檢查異常", command=lambda: mark_all("檢查異常待更換")).pack(side="left", padx=10)
        # 10. 強制模式專用邏輯 (包含 JSON 寫回與關閉)
        lbl_popup_error = ttk.Label(bottom_frame, text="", foreground="red", font=("微軟正黑體", 10, "bold"))
        lbl_popup_error.pack(side="left", padx=10)
        if switch_MP:
            def save_and_close_window():
                # 檢查是否全數填寫
                unchecked = [k for k, v in self.feedback_vars.items() if not v.get() or v.get() not in ["檢查正常", "手動調整已正常", "檢查異常待更換"]]
                if unchecked:
                    # 改用系統內建 MessageBox，避免 Tkinter 的 Toplevel 發生死結卡死
                    messagebox.showwarning("⚠️ 未完成", f"尚有 {len(unchecked)} 筆未確認回饋，請完成後再點擊關閉！", parent=popup)
                    return
                
                # 彙整回饋內容
                feedback_map = {(ex.get('module', ''), ex.get('action', '')): self.feedback_vars[i].get() for i, ex in enumerate(exceptions)}

                # 讀取並覆寫原始 JSON 檔案
                if not is_simulated and os.path.exists(json_path):
                    try:
                        with open(json_path, 'r', encoding='utf-8') as f:
                            full_data = json.load(f)
                        for fd in full_data:
                            mod_act_key = (fd.get('module', ''), fd.get('action', ''))
                            if mod_act_key in feedback_map:
                                fd['feedback'] = feedback_map[mod_act_key]
                                
                        success = False
                        for _ in range(3):
                            try:
                                with open(json_path, 'w', encoding='utf-8') as f:
                                    json.dump(full_data, f, indent=4, ensure_ascii=False)
                                success = True
                                break
                            except PermissionError:
                                time.sleep(0.1) # 等待 0.1 秒後重試
                                
                        if success:
                            self.thread_safe_log("✅ 設備異常回饋已成功儲存。")
                        else:
                            self.thread_safe_log("❌ 異常回饋儲存失敗，請檢查檔案權限或稍後再試。")
                            
                    except Exception as e:
                        print(f"回寫 JSON 失敗: {e}")

                # =========================================================================
                # 🌟 回饋為「檢查正常」或「手動調整已正常」，解除鎖定並重置基準線重新蒐集
                # =========================================================================
                target_feedbacks = {"檢查正常", "手動調整已正常"}
                reset_modules = []

                for (mod_name, act_name), fb in feedback_map.items():
                    if fb in target_feedbacks:
                        # 轉換為實體檔案對應的英文 module_key (part_en_action_en)
                        # 從 scanned_data 查找英文名稱，查不到則直接使用原名稱
                        matched_key = None
                        for (s_mod, s_act), s_info in self.scanned_data.items():
                            if s_mod == mod_name and s_act == act_name:
                                matched_key = f"{s_info['part_en']}_{s_info['action_en']}"
                                break
                        
                        module_key = matched_key or f"{mod_name}_{act_name}"
                        reset_modules.append((module_key, mod_name, act_name, fb))

                if reset_modules:
                    now_str = get_system_time().strftime("%Y-%m-%d %H:%M:%S")
                    cfg = ConfigManager.load()
                    if "module_reset_times" not in cfg:
                        cfg["module_reset_times"] = {}
                    if "baselines" not in cfg:
                        cfg["baselines"] = {}

                    baseline_dir = os.path.join(base_path, "COMPONENT", "BASELINE")

                    for module_key, m_cn, a_cn, fb in reset_modules:
                        # 1. 寫入重置時間戳記
                        cfg["module_reset_times"][module_key] = now_str
                        # 2. 清除設定檔中鎖定的基準
                        if module_key in cfg["baselines"]:
                            del cfg["baselines"][module_key]

                        # 3. 刪除實體基準線 JSON 與 RAW 檔案，使其重新收集穩態資料
                        json_file = os.path.join(baseline_dir, f"{module_key}.json")
                        raw_file = os.path.join(baseline_dir, f"{module_key}_raw.csv")
                        try:
                            if os.path.exists(json_file): os.remove(json_file)
                            #if os.path.exists(raw_file): os.remove(raw_file)
                        except Exception as e:
                            self.thread_safe_log(f"刪除 {module_key} 基準檔案失敗: {e}")

                        self.thread_safe_log(f"🔄 [{fb}] 已解除 {m_cn}-{a_cn} ({module_key}) 基準鎖定，開始重新蒐集數據。")

                    # 儲存更新後的 config
                    ConfigManager.save(cfg)
                    self.config = cfg

                    # 刷新基準線調整頁籤中的 UI 狀態 (改為 [⏳ 收集中])
                    if hasattr(self, 'refresh_baseline_list'):
                        self.refresh_baseline_list()


                # 解除強制鎖定並關閉視窗
                popup.grab_release()
                popup.destroy()

            style = ttk.Style()
            style.configure("Accent.TButton", font=("微軟正黑體", 10, "bold"), foreground="green")
            ttk.Button(bottom_frame, text="✅ 確認完成並關閉", command=save_and_close_window, style="Accent.TButton").pack(side="right", padx=10)

        # 11. 統一顯示與安全鎖定流程
        center_window(popup, self.root)
        
        
        if switch_MP:
            # wait_visibility 可確保視窗完全顯示後才進行鎖定，100% 避免隱藏卡死
            popup.wait_visibility()
            popup.grab_set()
            popup.focus_force()



    def _create_exception_treeview(self, parent, popup, exceptions, is_simulated):
        """
        Treeview 顯示，移除「健康度」數值顯示，只保留模組與次數
        """
        # 💡 移除 "value" 欄位
        columns = ("module", "count", "feedback")
        
        tree = ttk.Treeview(parent, columns=columns, show="headings", selectmode="browse")
        
        tree.heading("module", text="模組 - 動作", anchor="w")
        tree.heading("count", text="異常次數", anchor="center")
        tree.heading("feedback", text="回饋狀態", anchor="w")
        
        # 💡 將原本 value 佔用的寬度釋放，分給 module 讓文字顯示更完整
        tree.column("module", width=150, anchor="w")
        tree.column("count", width=80, anchor="center")
        tree.column("feedback", width=150, anchor="w")
        
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        # 插入資料
        for i, ex in enumerate(exceptions):
            mod_cn = cn_module.translate(ex['module'])
            act_cn = cn_module.translate(ex['action'])
            
            # 合併筆數
            count = ex.get('_count', 1)
            count_str = f"{count} 次" if count > 1 else "1 次"
            
            current_feedback = ex.get('feedback', '未填寫')
            
            # 底層顏色邏輯保留，利用健康度來標示顏色警示 (但數字不顯示)
            val_float = float(ex['value']) if isinstance(ex['value'], (int, float)) else 1.0
            tag = "low" if val_float < 0.5 else "medium" if val_float < 0.8 else "high"
            
            # 💡 插入資料時，不再傳入數值 (val)
            tree.insert("", "end", iid=str(i), 
                        values=(f"{mod_cn} - {act_cn}", count_str, current_feedback), 
                        tags=(tag,))
            
            cb_var = tk.StringVar(value=current_feedback)
            self.feedback_vars[i] = cb_var
        
        # 設定顏色
        tree.tag_configure("low", foreground="red", font=("微軟正黑體", 9, "bold"))
        tree.tag_configure("medium", foreground="orange")
        tree.tag_configure("high", foreground="green")
        
        # 雙擊事件
        def on_double_click(event):
            item = tree.selection()
            if not item:
                return
            iid = item[0]
            idx = int(iid)
            
            # 顯示詳細資訊
            ex = exceptions[idx]
            count = ex.get('_count', 1)
            
            menu = tk.Menu(popup, tearoff=0)
            
            if count > 1:
                menu.add_command(label=f"⚠️ 此項目合併了 {count} 筆相同異常", 
                               state="disabled", foreground="red")
                menu.add_separator()
            
            menu.add_command(label="✓ 檢查正常", 
                            command=lambda: update_feedback(idx, "檢查正常"))
            menu.add_command(label="O 手動調整已正常", 
                            command=lambda: update_feedback(idx, "手動調整已正常"))
            menu.add_command(label="✗ 檢查異常待更換", 
                            command=lambda: update_feedback(idx, "檢查異常待更換"))
            menu.add_separator()
            menu.add_command(label="取消", command=menu.destroy)
            
            menu.tk_popup(event.x_root, event.y_root)
        
        def update_feedback(idx, val):
            self.feedback_vars[idx].set(val)
            # 💡 修改：因欄位減少，更新數值時的陣列索引改變 (0: module, 1: count, 2: val)
            tree.item(str(idx), values=(tree.item(str(idx))["values"][0], 
                                        tree.item(str(idx))["values"][1], 
                                        val))
        
        tree.bind("<Double-1>", on_double_click)
        return tree
    
    def trigger_add_feature(self):
        """觸發流程：密碼驗證 -> 功能設定"""
        # 1. 顯示密碼彈窗
        dialog = PasswordDialog(self.root)
        
        # 等待用戶操作
        if dialog.show():
            # 2. 密碼正確，顯示功能設定視窗
            config_window = FeatureConfig(self.root)
            # 保持主視窗等待
            self.root.wait_window(config_window.dialog)


if __name__ == "__main__":
    root = tk.Tk()
    root.title("設備預防性維護系統")
    root.geometry("1050x750")
    app = HealthMonitorApp(root)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()