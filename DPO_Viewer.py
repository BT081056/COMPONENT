import tkinter as tk
from tkinter import messagebox
import os
import glob
import csv
import json
import collections  # 用於高效讀取 CSV 最後一行
from datetime import datetime, timedelta
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'PingFang HK', 'SimHei', 'Arial']
matplotlib.rcParams['axes.unicode_minus'] = False
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from utils import app_state, ConfigManager, get_system_time
from DPO_Analy_v2 import AnalyzeApp

import pandas as pd
from collections import defaultdict



# 基礎設定與常數
CONFIG_FILE = os.path.join(app_state.exe_dir, "config.json")

class DPO_DashboardApp:
    def __init__(self, root):
        self.root = root
        
        # 新增：基礎路徑，後續路徑皆由此延伸
        #self.base_path = r"D:\FX\data\DPO\BZ"
        self.base_path = app_state.data_dir
        self.keep_t = 3
        self.pm_limit_t = 30
        # 日誌檔路徑：執行檔目錄下的 logs/ 資料夾
        self.current_dir = app_state.exe_dir
        self.log_dir = os.path.join(self.current_dir, "logs")
        self.log_file = os.path.join(self.log_dir, "DPOview_log.csv")
        # 修改：使用 base_path 延伸路徑
        self.target_path = os.path.join(self.base_path, "COMPONENT", "DPO_Analytics", "Merged_Data")
        self.pm_his_path = os.path.join(self.base_path, "COMPONENT", "DPO_Analytics", "PM_His.csv")
        
        self.config = ConfigManager.load()
        # 紀錄上次自動更新的分鐘數，避免同一分鐘內重複觸發
        self.last_reload_minute = -1
        self.view_day = self.config.get("view_day", 5)
        self.keep_t = self.config.get("keep_t", 3)
        self.pm_limit_t = self.config.get("pm_limit_t", 30)
        # 初始化日誌系統
        self._init_log_system()
        self.create_widgets()
        self.load_data()  # 啟動時自動載入一次
        
        # 啟動自動更新檢查與倒數計時器
        self.check_auto_reload()
    # ═══════════════════════════════════════════════════════
    # 日誌系統
    # ═══════════════════════════════════════════════════════
    def _init_log_system(self) -> None:
        """初始化日誌目錄與檔案"""
        try:
            # 確保日誌目錄存在
            os.makedirs(self.log_dir, exist_ok=True)
            
            # 若日誌檔不存在，建立並寫入標題
            if not os.path.exists(self.log_file):
                with open(self.log_file, 'w', newline='', encoding='utf-8-sig') as f:
                    writer = csv.writer(f)
                    writer.writerow(['timestamp', 'station', 'part_en', 'result', 'status', 'source', 'message'])
            
            self._log_enabled = True
            print(f"已建立日誌檔: {self.log_file}")
                
        except Exception as e:
            # 日誌系統初始化失敗，只能印出訊息
            print(f"[CRITICAL] 初始化日誌系統失敗: {str(e)}")
            self._log_enabled = False
    
    def _write_log(self, station: str = "", part_en: str = "", result: str = "", 
                   status: str = "info", source: str = "", message: str = "") -> None:
        """
        寫入轉換記錄到本地 CSV
        
        Args:
            station: 使用的 STATION
            part_en: 查詢的英文名稱
            result: 轉換結果（中文或原文）
            status: 'hit' 找到翻譯 / 'miss' 未找到 / 'error' 錯誤 / 'warn' 警告 / 'info' 資訊
            source: 'csv' 來自配置檔 / 'builtin' 內建詞彙 / 'fallback' 回傳原文 / 'system' 系統
            message: 額外訊息說明
        """
        if not self._log_enabled:
            return  # 日誌系統不可用，靜默跳過
            
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            
            with open(self.log_file, 'a', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow([timestamp, station, part_en, result, status, source, message])
                
        except Exception as e:
            # 避免無限遞迴，只印出錯誤
            print(f"[LOG ERROR] 寫入日誌失敗: {str(e)}")
    def create_widgets(self):
        # 1. 頂部設備狀態標題列
        self.title_frame = tk.Frame(self.root, bg="lightgreen", pady=10)
        self.title_frame.pack(fill=tk.X)
        
        self.eq_title = tk.Label(self.title_frame, text="DPO噴頭", font=('Arial', 18, 'bold'), bg="lightgreen")
        self.eq_title.pack()
        
        # 2. 控制列 (為了適應 600px，將路徑與按鈕分兩行顯示)
        # --- 2.1 第一行：路徑顯示 ---
        path_frame = tk.Frame(self.root, pady=2)
        path_frame.pack(fill=tk.X, padx=15, pady=(5, 0))
        tk.Label(path_frame, text="分析目錄:", font=('Arial', 10, 'bold')).pack(side=tk.LEFT)
        # 路徑過長時避免撐開視窗，可適度截斷或靠左對齊
        tk.Label(path_frame, text=self.target_path, font=('Arial', 10), fg="blue").pack(side=tk.LEFT, padx=5)

        # --- 2.2 第二行：參數與按鈕 ---
        ctrl_frame = tk.Frame(self.root, pady=5)
        ctrl_frame.pack(fill=tk.X, padx=15)
        
        tk.Label(ctrl_frame, text="顯示天數:", font=('Arial', 10, 'bold')).pack(side=tk.LEFT)
        self.days_var = tk.StringVar(value=str(self.view_day))
        tk.Spinbox(ctrl_frame, from_=1, to=365, textvariable=self.days_var, width=5, font=('Arial', 10)).pack(side=tk.LEFT, padx=5)
        tk.Button(ctrl_frame, text="立刻更新", command=self.load_data, bg="#2196F3", fg="white", font=('Arial', 9, 'bold')).pack(side=tk.LEFT, padx=5)
        
        # 新增：連續擦拭次數閾值（使用 self.keep_t）
        tk.Label(ctrl_frame, text="連續擦拭閾值:", font=('Arial', 10, 'bold')).pack(side=tk.LEFT, padx=(15, 0))
        self.keep_t_var = tk.StringVar(value=str(self.keep_t))  # 用 self.keep_t 初始化
        tk.Spinbox(ctrl_frame, from_=1, to=20, textvariable=self.keep_t_var, width=4, font=('Arial', 10)).pack(side=tk.LEFT, padx=5)
        # 新增：擦拭時間上限閾值（使用 self.pm_limit_t）
        tk.Label(ctrl_frame, text="擦拭時間上限(分):", font=('Arial', 10, 'bold')).pack(side=tk.LEFT, padx=(15, 0))
        self.pm_limit_t_var = tk.StringVar(value=str(self.pm_limit_t))  # 用 self.pm_limit_t 初始化
        tk.Spinbox(ctrl_frame, from_=5, to=120, textvariable=self.pm_limit_t_var, width=4, font=('Arial', 10)).pack(side=tk.LEFT, padx=5)
        
        
        tk.Label(ctrl_frame, text="更新倒數:", font=('Arial', 10, 'bold'), fg="#555555").pack(side=tk.LEFT, padx=(10, 5))
        self.countdown_var = tk.StringVar(value="--:--")
        tk.Label(ctrl_frame, textvariable=self.countdown_var, font=('Arial', 10, 'bold'), fg="red").pack(side=tk.LEFT)
        tk.Button(ctrl_frame, text="開啟LOG", command=self.open_log, bg="#4CAF50", fg="white", font=('Arial', 9, 'bold')).pack(side=tk.RIGHT)
        
        # 3. 資訊列 (保養資訊)
        info_frame = tk.Frame(self.root, pady=2)
        info_frame.pack(fill=tk.X, padx=15)
        
        self.pm_info_var = tk.StringVar(value="上次保養時間: -- 至今已持續生產: -- 天")
        # 調整字體大小確保 600px 塞得下
        tk.Label(info_frame, textvariable=self.pm_info_var, font=('Arial', 10, 'bold'), fg="darkgreen").pack(side=tk.LEFT)
        
        # 4. 圖表顯示區
        self.plot_frame = tk.Frame(self.root)
        self.plot_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        # --- 關鍵修改：縮小寬度，改為上下排列 (2列1欄) ---
        self.fig = Figure(figsize=(5.5, 4.5), dpi=100)
        self.ax1 = self.fig.add_subplot(211) # 2列 1欄 的第 1 個 (上)
        self.ax2 = self.fig.add_subplot(212) # 2列 1欄 的第 2 個 (下)
        
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.plot_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # 5. 底部狀態列
        self.status_var = tk.StringVar(value="就緒")
        status_bar = tk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padx=10, font=('Arial', 9))
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def open_log(self):
        if os.path.exists(self.target_path):
            try:
                os.startfile(self.target_path)
            except Exception as e:
                messagebox.showerror("錯誤", f"無法開啟目錄：{e}")
        else:
            messagebox.showerror("錯誤", f"找不到基礎目錄：\n{self.target_path}")

    def check_auto_reload(self):
        """定時檢查是否達到 00, 20, 40 分，若達成則自動載入資料，並更新倒數時間"""
        now = get_system_time()
        current_minute = now.minute
        
        if current_minute in [0, 20, 40] and current_minute != self.last_reload_minute:
            print(f"[{now.strftime('%H:%M:%S')}] 觸發自動更新...")
            self.load_data()
            self.last_reload_minute = current_minute
        elif current_minute not in [0, 20, 40]:
            self.last_reload_minute = -1
            
        # 計算下次更新的目標時間（修正：使用 <= 確保整點時正確跳到下一區間）
        if now.minute <= 20:
            target_time = now.replace(minute=20, second=0, microsecond=0)
        elif now.minute <= 40:
            target_time = now.replace(minute=40, second=0, microsecond=0)
        else:
            next_hour = now + timedelta(hours=1)
            target_time = next_hour.replace(minute=0, second=0, microsecond=0)
            
        remaining_seconds = int((target_time - now).total_seconds())
        if remaining_seconds < 0:
            remaining_seconds = 0
            
        mins, secs = divmod(remaining_seconds, 60)
        self.countdown_var.set(f"{mins:02d}:{secs:02d}")
        
        self.root.after(1000, self.check_auto_reload)


    def update_last_pm_info(self):
        """讀取 PM_His.csv 最後一筆資料並計算生產天數"""
        if not os.path.exists(self.pm_his_path):
            self.pm_info_var.set("上次保養時間: 找不到保養總表檔案 至今已持續生產: -- 天")
            return
            
        try:
            with open(self.pm_his_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.reader(f)
                header = next(reader, None)
                
                if not header or "WipNozzleDateTime" not in header:
                    self.pm_info_var.set("上次保養時間: 欄位錯誤(找不到WipNozzleDateTime) 至今已持續生產: -- 天")
                    return
                
                idx = header.index("WipNozzleDateTime")
                
                last_rows = collections.deque(reader, maxlen=1)
                if not last_rows:
                    self.pm_info_var.set("上次保養時間: 無保養紀錄 至今已持續生產: -- 天")
                    return
                    
                last_row = last_rows[0]
                if len(last_row) > idx:
                    date_str = last_row[idx].strip()
                    
                    try:
                        last_pm_dt = datetime.strptime(date_str, "%Y/%m/%d %H:%M:%S")
                    except ValueError:
                        last_pm_dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
                        
                    delta = datetime.now() - last_pm_dt
                    days = delta.total_seconds() / 86400
                    
                    self.pm_info_var.set(f"上次保養時間: {date_str}  至今已持續生產 {days:.1f} 天")
                else:
                    self.pm_info_var.set("上次保養時間: 資料格式錯誤 至今已持續生產: -- 天")
                return last_pm_dt
        except Exception as e:
            msg = f"解析 PM_His.csv 失敗: {e}"
            self._write_log(status="warn", source="system", message=msg)
            self.pm_info_var.set("上次保養時間: 讀取失敗 至今已持續生產: -- 天")


    def load_data(self):
        self.set_title_status(0)
        try:            
            target_days = int(self.days_var.get())
            if target_days <= 0:
                raise ValueError("顯示天數必須大於 0")
            
            # 讀取並驗證介面設定的閾值
            keep_t_new = int(self.keep_t_var.get())
            pm_limit_t_new = float(self.pm_limit_t_var.get())
            
            if keep_t_new < 1:
                raise ValueError("連續擦拭閾值必須至少為 1")
            if pm_limit_t_new <= 0:
                raise ValueError("擦拭時間上限必須大於 0")
                
            AnalyzeApp(self.base_path, target_days)
            
        except ValueError as e:
            messagebox.showerror("錯誤", f"參數錯誤：{str(e)}")
            return
            
        # 2. 檢查設定是否有變更，有則儲存
        config_changed = False
        
        if self.config.get('view_day') != target_days:
            self.config['view_day'] = target_days
            config_changed = True
            
        if self.config.get('keep_t') != keep_t_new:
            self.config['keep_t'] = keep_t_new
            self.keep_t = keep_t_new  # 同步更新實例變數
            config_changed = True
            
        if self.config.get('pm_limit_t') != pm_limit_t_new:
            self.config['pm_limit_t'] = pm_limit_t_new
            self.pm_limit_t = pm_limit_t_new  # 同步更新實例變數
            config_changed = True
            
        if config_changed:
            ConfigManager.save(self.config)

            
        last_pm_dt = self.update_last_pm_info()

        # 路徑檢查
        if not os.path.exists(self.target_path):
            self.status_var.set(f"錯誤：找不到路徑 {self.target_path}")
            return
            
        # 初始化變量
        # 使用 defaultdict 方便後續操作，也可以直接用 DataFrame 聚合
        daily_cleaning_time_min = {}
        daily_wipe_count = {}

        record_count = 0
        
        current_date = get_system_time()
        days_found = 0
        search_limit = 60
        attempts = 0
        
        # 用於收集所有有效數據行的列表，最後統一處理
        get_outlimit_lock = None
        
        while days_found < target_days and attempts < search_limit:
            date_str = current_date.strftime("%Y%m%d")
            display_date_key = current_date.strftime("%Y-%m-%d")
            search_pattern = os.path.join(self.target_path, '**', f'*{date_str}_Analysis.csv')
            csv_files = glob.glob(search_pattern, recursive=True)
            csv_files = [f for f in csv_files if "PM_His" not in f]
            
            if csv_files:
                file = csv_files[0]
                has_valid_data = False
                
                try:
                    df = pd.read_csv(file)
                    if df.shape[1] < 6:
                        raise ValueError("CSV 列數不足")
                    time_col = 'datetime'
                    sec_col = 'Cleaning_Time_Sec'
                    
                    df = df.drop_duplicates(subset=[time_col], keep='first')
                    # 轉換時間列為 datetime
                    # errors='coerce' 處理無法解析的時間，變為 NaT
                    df[time_col] = pd.to_datetime(df[time_col], errors='coerce')
                    
                    # 轉換秒數列為數字
                    df[sec_col] = pd.to_numeric(df[sec_col], errors='coerce')
                    
                    df_valid = df[df[sec_col] != 0]
                    
                    if df_valid.empty:
                        pass
                    else:
                        # 計算清潔時間 (分鐘)
                        df_valid['clean_min'] = df_valid[sec_col] / 60.0
                        
                        # 統計該文件內的總計和筆數
                        file_total_min = df_valid['clean_min'].sum()
                        file_count = df_valid.shape[0]
                        
                        # 更新全局統計
                        if display_date_key not in daily_cleaning_time_min:
                            daily_cleaning_time_min[display_date_key] = 0.0
                            daily_wipe_count[display_date_key] = 0
                        
                        daily_cleaning_time_min[display_date_key] += file_total_min
                        daily_wipe_count[display_date_key] += file_count
                        
                        # 記錄總筆數
                        record_count += file_count
                        has_valid_data = True
                        if get_outlimit_lock is None: 
                            ####擦拭超過3次
                            found_idx = find_consecutive_zeros_from_bottom(df_valid, n=self.keep_t)
                            if found_idx is not None:
                                wipe_red_dt = df_valid.loc[found_idx, 'datetime']
                                print('last_pm_dt < wipe_red_dt', last_pm_dt, wipe_red_dt)
                                if last_pm_dt < wipe_red_dt:
                                    self.set_title_status(2)
                                    get_outlimit_lock = True
                            ####擦拭時間超過
                            long_cleans = df_valid[df_valid['clean_min'] > self.pm_limit_t]
                            if not long_cleans.empty:
                                out_pm_dt = df.iloc[-1]['datetime']
                                self.set_title_status(1)
                                get_outlimit_lock = True
                        
                except Exception as e:
                    msg = f"解析 {file} 錯誤: {e}"
                    self._write_log(status="warn", source="system", message=msg)
                
                if has_valid_data:
                    days_found += 1
            
            current_date -= timedelta(days=1)
            attempts += 1
            
        if days_found == 0:
            self.status_var.set(f"提示：在 {self.target_path} 中找不到近期的 CSV 分析檔案。")
            self.clear_plots()
            
        else:
            self.draw_plots(daily_cleaning_time_min, daily_wipe_count)
            now_str = datetime.now().strftime("%H:%M:%S")
            self.status_var.set(f"[{now_str}] 更新完成！圖表顯示 {days_found} 天數據，共 {record_count} 筆保養紀錄。")


    def set_title_status(self, pm_ok_status):
        if pm_ok_status == 2:
            bg_color = "red"
            fg_color = "white"
            status_text = f" (連續擦拭{self.keep_t} 次, 請更換噴頭)"
        if pm_ok_status == 1:
            bg_color = "red"
            fg_color = "white"
            status_text = f" (擦拭超過{self.pm_limit_t:.1f} 分鐘, 請更換噴頭)"
        else:
            bg_color = "lightgreen"
            fg_color = "black"
            status_text = " (正常)"
            
        self.title_frame.config(bg=bg_color)
        self.eq_title.config(bg=bg_color, fg=fg_color, text=f"DPO噴頭 {status_text}")

    def clear_plots(self):
        self.ax1.clear()
        self.ax2.clear()
        self.canvas.draw()
    def draw_plots(self, time_data, count_data):
        self.ax1.clear()
        self.ax2.clear()
        
        dates = sorted(time_data.keys())
        if not dates:
            self.canvas.draw()
            return
            
        times_min = [time_data[d] for d in dates]
        counts = [count_data[d] for d in dates]
        short_dates = [d[5:] for d in dates] 
        
        # ==========================================
        # 上圖：每日清潔耗時趨勢
        # ==========================================
        self.ax1.plot(short_dates, times_min, marker='o', color='tab:orange', linewidth=2, markersize=6)
        self.ax1.set_title("每日清潔耗時(Min)", fontweight='bold')
        self.ax1.set_ylabel("Min")
        self.ax1.grid(True, linestyle='--', alpha=0.6)
        
        # 調整 Y 軸上限，預留空間給文字標籤
        if times_min and max(times_min) > 0:
            self.ax1.set_ylim(0, max(times_min) * 1.25)
            
        # 新增：迴圈加入折線圖數據標籤 (取小數點後1位)
        for i, v in enumerate(times_min):
            offset = max(times_min) * 0.03 if max(times_min) > 0 else 0.1
            self.ax1.text(i, v + offset, f"{v:.1f}", ha='center', va='bottom', fontsize=9, fontweight='bold', color='darkred')
        
        # ==========================================
        # 下圖：每日噴頭擦拭次數
        # ==========================================
        self.ax2.bar(short_dates, counts, color='tab:blue', alpha=0.7)
        self.ax2.set_title("每日噴頭擦拭次數", fontweight='bold')
        self.ax2.set_ylabel("次數")
        self.ax2.grid(axis='y', linestyle='--', alpha=0.6)
        
        # 調整 Y 軸上限，預留空間給文字標籤
        if counts and max(counts) > 0:
            self.ax2.set_ylim(0, max(counts) * 1.25)
            
        # 新增：迴圈加入長條圖數據標籤 (整數)
        for i, v in enumerate(counts):
            offset = max(counts) * 0.03 if max(counts) > 0 else 0.5
            self.ax2.text(i, v + offset, str(v), ha='center', va='bottom', fontsize=9, fontweight='bold', color='navy')
        
        # ==========================================
        # 結尾設定
        # ==========================================
        self.ax1.tick_params(axis='x', rotation=45)
        self.ax2.tick_params(axis='x', rotation=45)
        
        self.fig.tight_layout()
        self.canvas.draw()
        
    def draw_plots_clear(self, time_data, count_data):
        self.ax1.clear()
        self.ax2.clear()
        
        dates = sorted(time_data.keys())
        if not dates:
            self.canvas.draw()
            return
            
        times_min = [time_data[d] for d in dates]
        counts = [count_data[d] for d in dates]
        short_dates = [d[5:] for d in dates] 
        
        self.ax1.plot(short_dates, times_min, marker='o', color='tab:orange', linewidth=2, markersize=6)
        self.ax1.set_title("每日清潔耗時趨勢 (分鐘)", fontweight='bold')
        self.ax1.set_ylabel("時間 (Min)")
        self.ax1.grid(True, linestyle='--', alpha=0.6)
        
        self.ax2.bar(short_dates, counts, color='tab:blue', alpha=0.7)
        self.ax2.set_title("每日噴頭擦拭次數", fontweight='bold')
        self.ax2.set_ylabel("次數")
        self.ax2.grid(axis='y', linestyle='--', alpha=0.6)
        
        self.ax1.tick_params(axis='x', rotation=45)
        self.ax2.tick_params(axis='x', rotation=45)
        
        self.fig.tight_layout()
        self.canvas.draw()


def find_consecutive_zeros_from_bottom(df, value_col='Product_Count_After', n=3):
    """
    從下方開始找連續n個0，找到第一個就停止
    回傳：開頭索引（最上面那個的位置），找不到回傳None
    """
    zero_indices = df.index[df[value_col] == 0].tolist()
    
    # 從後往前掃，找連續n個
    for i in range(len(zero_indices) - 1, n - 2, -1):  # 至少留n-1個前面
        # 檢查 [i-n+1] 到 [i] 是否連續
        consecutive = True
        for j in range(n - 1):
            if zero_indices[i - j] - zero_indices[i - j - 1] != 1:
                consecutive = False
                break
        
        if consecutive:
            # 找到！回傳「最上面」那個的索引
            return zero_indices[i - n + 1]
    
    return None

class ConfigManager:
    DEFAULT_CONFIG = {"view_day": 5}

    @staticmethod
    def load():
        if not os.path.exists(CONFIG_FILE):
            return ConfigManager.DEFAULT_CONFIG.copy()
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                config = data.get("DPO_config", ConfigManager.DEFAULT_CONFIG.copy())
                if "view_day" in config:
                    config["view_day"] = int(config["view_day"])
                return config
        except Exception as e:
            msg = f"讀取設定檔錯誤，使用預設值: {e}"
            print(msg)
            self._write_log(status="warn", source="system", message=msg)
            return ConfigManager.DEFAULT_CONFIG.copy()

    @staticmethod
    def save(config):
        data = {}
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if not isinstance(data, dict): data = {}
            except: pass
        data["DPO_config"] = config
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception as e:
            msg = f"儲存 DPO_config 失敗: {e}"
            self._write_log(status="warn", source="system", message=msg)

if __name__ == "__main__":
    root = tk.Tk()
    app = DPO_DashboardApp(root)
    root.mainloop()