import pandas as pd
import numpy as np
import os
import gc
import glob
import json
import tkinter as tk
from tkinter import ttk, scrolledtext, filedialog, messagebox
import threading
from datetime import datetime, timedelta
from pathlib import Path
from utils import app_state, ConfigManager, get_system_time, find_stepct_dir
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
import traceback

# ==== 匯入重構後的核心模組 ====
try:
    from csv_classifier_core import CSVClassifierCore
    from wave_segmenter_core import WaveSegmenterCore
    PIPELINE_AVAILABLE = True
except ImportError:
    PIPELINE_AVAILABLE = False
# ====================================


def extract_cycle_features(file_path):
    """從單一 TRACE CSV 中提取時域特徵 (固定讀取 'value' 欄位)"""
    try:
        df = pd.read_csv(file_path, encoding='utf-8-sig')
        
        target_column = None
        if 'value' in df.columns:
            target_column = 'value'
        elif 'force' in df.columns:
            target_column = 'force'
        else:
            # 如果兩個欄位都不存在，返回 None
            return None
                
        torque_data = df[target_column].fillna(0).values
        if len(torque_data) == 0:
            return None
            
        return {
            'max_torque': np.max(np.abs(torque_data)),
            'rms_torque': np.sqrt(np.mean(torque_data**2)),
            'std_torque': np.std(torque_data)
        }
    except Exception:
        return None


class PHMDashboardApp:
    def __init__(self, root):
        self.root = root
        
        if hasattr(self.root, 'geometry'):
            self.root.geometry("800x600") 
        if hasattr(self.root, 'title'):
            self.root.title("伺服扭矩健康度監控")
        
        self.auto_running = False  
        self.is_scanning = False
        self.timer_id = None
        self.trigger_minutes = [0, 20, 40]
        self.base_path_var = tk.StringVar()
        self.days_var = tk.IntVar(value=5)
        
        self._init_ui()
        self.log("系統啟動，準備搜尋最新路徑...")
        
        self._auto_search_and_set()
        self.schedule_update()
        
        self.current_anomalies = []
        self._load_config_alert_times()
        self.start_alert_monitor()
        
        # 延遲啟動自動執行
        self.root.after(500, self.toggle_auto_run)

    def _auto_search_and_set(self):
        """初始化尋找 STEPCT 目錄"""
        target_dir = app_state.data_dir
        if target_dir:
            self.base_path_var.set(target_dir)
            self.log(f"✅ 自動找到最新路徑: {target_dir}")
        else:
            self.base_path_var.set("")
            self.log("⚠️ 無法找到任何 STEPCT 目錄，請手動輸入或搜索路徑。")

    def _init_ui(self):
        style = ttk.Style()
        style.theme_use('clam')

        top_frame = ttk.Frame(self.root, padding=10)
        top_frame.pack(side=tk.TOP, fill=tk.X)

        # Row 0: 路徑設定
        ttk.Label(top_frame, text="資料目錄:").grid(row=0, column=0, padx=2, pady=2, sticky=tk.W)
        tk.Entry(top_frame, textvariable=self.base_path_var, width=40).grid(row=0, column=1, padx=2, pady=2)

        # Row 1: 參數設定
        ttk.Label(top_frame, text="分析天數:").grid(row=1, column=0, padx=2, pady=2, sticky=tk.W)
        validate_cmd = (self.root.register(self._validate_days_input_A), '%P')
        spinbox = tk.Spinbox(top_frame, from_=3, to=99, textvariable=self.days_var, width=8,
                             validate='key', validatecommand=validate_cmd)
        spinbox.grid(row=1, column=1, padx=2, pady=2, sticky=tk.W)
        self.btn_open_trace = ttk.Button(top_frame, text="📂 開啟LOG", command=self.open_trace_folder)
        self.btn_open_trace.grid(row=1, column=2, padx=10, pady=2, sticky=tk.W)

        # Row 2: 執行按鈕與狀態
        btn_frame = ttk.Frame(top_frame)
        btn_frame.grid(row=2, column=0, columnspan=4, pady=10, sticky=tk.W)
        
        self.btn_auto = ttk.Button(btn_frame, text="自動執行", command=self.toggle_auto_run)
        self.btn_auto.pack(side=tk.LEFT, padx=5)
        
        self.btn_force_update = ttk.Button(btn_frame, text="立刻更新", command=self.run_update_thread)
        self.btn_force_update.pack(side=tk.LEFT, padx=5)
        self.btn_update_5days = ttk.Button(btn_frame, text="5日更新", command=self.run_update_5days)
        self.btn_update_5days.pack(side=tk.LEFT, padx=5)

        self.status_lbl = tk.Label(btn_frame, text="狀態：閒置中", fg="blue", font=("微軟正黑體", 10, "bold"))
        self.status_lbl.pack(side=tk.LEFT, padx=20)
        
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(expand=True, fill=tk.BOTH, padx=10, pady=5)

        self.tab_realtime = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_realtime, text="近期健康度統計 (分數越高越健康)")
        
        self.tree = ttk.Treeview(self.tab_realtime, show="headings", height=8)
        scrollbar_x = ttk.Scrollbar(self.tab_realtime, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=scrollbar_x.set)
        
        self.tree.pack(fill="both", expand=True, padx=2, pady=2)
        scrollbar_x.pack(fill="x", padx=2, pady=(0, 2))
        
        log_frame = ttk.LabelFrame(self.root, text="系統日誌")
        log_frame.pack(fill=tk.BOTH, padx=10, pady=5)
        self.log_area = scrolledtext.ScrolledText(log_frame, height=8, state='disabled', bg="#f4f4f4")
        self.log_area.pack(fill=tk.BOTH, padx=2, pady=2)

    def _validate_days_input_A(self, new_value):
        if new_value == "":
            return True
        try:
            value = int(new_value)
            if value > 99:
                self.days_var.set(99)
                messagebox.showwarning("輸入限制", "分析天數上限為 99 天，已自動調整為 99。")
                return False
            return True
        except ValueError:
            return False

    def log(self, message):
        self.root.after(0, self._append_log, f"[{datetime.now().strftime('%H:%M:%S')}] {message}")
        
    def _append_log(self, message):
        self.log_area.config(state='normal')
        self.log_area.insert(tk.END, message + "\n")
        self.log_area.see(tk.END)
        self.log_area.config(state='disabled')
        
    def open_trace_folder(self):
        base_path = self.base_path_var.get().strip()
        trace_dir = os.path.join(base_path, "COMPONENT", "TRACE")
        if os.path.exists(trace_dir):
            os.startfile(trace_dir)
            self.log(f"已開啟資料夾: {trace_dir}")
        else:
            messagebox.showwarning("提示", f"找不到資料夾：\n{trace_dir}")
            
    def _load_config_alert_times(self):
        try:
            config_data = ConfigManager.load()
            raw_times = config_data.get("alert_times", "07:30, 19:30")
            threshold_raw = config_data.get("anomaly_threshold", 0.90)
            self.anomaly_threshold = float(threshold_raw) * 100.0
        except Exception as e:
            self.log(f"解析 config 數值失敗，使用預設值: {e}")
            raw_times = "07:30, 19:30"
            self.anomaly_threshold = 90.0
        self.alert_times = {t.strip() for t in raw_times.split(",") if t.strip()}

    def start_alert_monitor(self):
        self._check_alarm_loop()

    def _check_alarm_loop(self):
        try:
            now = datetime.now()
            current_time_str = now.strftime("%H:%M")
            if current_time_str in self.alert_times and getattr(self, 'last_triggered_minute', '') != current_time_str:
                self.last_triggered_minute = current_time_str
                if hasattr(self, 'current_anomalies') and self.current_anomalies:
                    self.show_sop_alarm_popup()
        except Exception as e: 
            print(f"告警迴圈錯誤: {e}")
        self.root.after(10000, self._check_alarm_loop)

    def _cancel_timer(self):
        """安全取消已註冊的排程 timer"""
        if self.timer_id:
            try:
                self.root.after_cancel(self.timer_id)
            except Exception:
                pass
            self.timer_id = None

    def toggle_auto_run(self):
        if self.auto_running:
            self.auto_running = False
            self.btn_auto.config(text="自動執行")
            if not self.is_scanning:
                self.status_lbl.config(text="停止運行", fg="blue")
            self._cancel_timer()
        else:
            try:
                num_days = self.days_var.get()
                if num_days < 1 or num_days > 99:
                    messagebox.showwarning("輸入錯誤", "分析天數需在 1 ~ 99 之間。")
                    return
            except Exception:
                messagebox.showwarning("輸入錯誤", "分析天數格式錯誤。")
                return
            
            self.auto_running = True
            self.btn_auto.config(text="停止自動執行")
            self.status_lbl.config(text="等待00分/20分/40分執行", fg="green")
            self.run_update_thread()

    def update_base_path(self):
        try:
            current_path = self.base_path_var.get()
            new_path = app_state.data_dir
            if str(new_path) != str(current_path):
                self.base_path_var.set(new_path)
        except Exception as e:
            print(f"更新失敗: {e}")

    def schedule_update(self):
        self.update_base_path()
        self.root.after(1000, self.schedule_update)
        
    def run_update_5days(self):
        if self.is_scanning: return
        self._cancel_timer()
        self.is_scanning = True
        self.btn_force_update.config(state="disabled")
        self.btn_update_5days.config(state="disabled")
        self.status_lbl.config(text="狀態：5日資料掃描中...", fg="orange")
        self.days_var.set(5) 
        
        base_path = self.base_path_var.get().strip()
        threading.Thread(target=self._process_phm_data, args=(base_path, 5, True), daemon=True).start()
    
    def run_update_thread(self):
        if self.is_scanning: return
        try:
            num_days = self.days_var.get()
            if num_days < 1 or num_days > 99:
                messagebox.showwarning("輸入錯誤", "分析天數需在 1 ~ 99 之間。")
                return
        except Exception:
            messagebox.showwarning("輸入錯誤", "分析天數格式錯誤。")
            return

        self._cancel_timer()
        self.is_scanning = True
        self.btn_force_update.config(state="disabled")
        self.btn_update_5days.config(state="disabled")
        self.status_lbl.config(text="狀態：資料掃描中...", fg="orange")
        
        base_path = self.base_path_var.get().strip()
        threading.Thread(target=self._process_phm_data, args=(base_path, num_days, False), daemon=True).start()
        
    def _get_next_run_time(self):
        now = datetime.now()
        # 尋找未來下一個排程點
        next_dt = None
        for m in sorted(self.trigger_minutes):
            candidate = now.replace(minute=m, second=0, microsecond=0)
            if candidate > now:
                next_dt = candidate
                break
        
        # 若當前小時內已無排程點，推進至下一個小時的第一個排程點
        if next_dt is None:
            next_hour = (now + timedelta(hours=1)).replace(minute=self.trigger_minutes[0], second=0, microsecond=0)
            next_dt = next_hour
            
        delta = (next_dt - now).total_seconds()
        # 至少間隔 5 秒，避免時間抖動造成連續觸發
        delay_ms = max(5000, int(delta * 1000))
        return delay_ms

    # ==== 前置 Pipeline 核心修復 ====
    def _run_pipeline(self, base_path, target_datetime, scan_5days=False):
        """執行 s1(STEPCT解析) 與 s2(波型追溯切片) 的核心邏輯"""
        if not PIPELINE_AVAILABLE:
            self.log("[警告] 找不到 csv_classifier_core(STEPCT解析) 或 wave_segmenter_core，跳過前置 Pipeline。")
            return
            
        self.log("🚀 啟動資料前置處理 Pipeline (s1:STEPCT解析 / s2:波型追溯切片)...")
        try:
            curr_date, curr_hour = target_datetime

            classifier = CSVClassifierCore(step_dir=base_path)
            # 統一 STEPCT 搜索邏輯：透過 find_stepct_dir 校正根目錄
            stepct_dir, root_dir = find_stepct_dir(base_path)
            if stepct_dir is None:
                self.log(f"[警告] 未找到 STEPCT 資料夾 (根目錄: {base_path})，仍嘗試以現有路徑執行。")
            elif str(root_dir) != str(base_path):
                self.log(f"STEPCT 根目錄校正: {base_path} -> {root_dir}")
                base_path = root_dir
                self.base_path_var.set(root_dir)
            classifier.log = lambda msg: self.log(f"[STEPCT解析] {msg}")

            segmenter = WaveSegmenterCore(data_dir=base_path)
            segmenter.log = lambda msg, level='info': self.log(f"[波型追溯] {msg}")
            segmenter.auto_scan()

            if scan_5days:
                self.log("🚀 啟動【近 5 日】歷史資料前置處理 (需較長時間)...")
                now_dt = datetime.strptime(curr_date, "%Y%m%d")
                dates_to_run = [(now_dt - timedelta(days=i)).strftime("%Y%m%d") for i in range(4, -1, -1)]
                
                for d_str in dates_to_run:
                    self.log(f"--- 正在STEPCT解析日期: {d_str} ---")
                    classifier.process_files((d_str, "*"))

                classifier.remove_noise_actions()
                classifier.build_action_json()

                for d_str in dates_to_run:
                    self.log(f"--- 正在波型追溯日期: {d_str} ---")
                    segmenter.run_batch(manual_date=d_str, save_img=True)
            else:
                self.log(f"🚀 啟動【當前最新】資料前置處理: {curr_date} {curr_hour}時...")
                # 1. s1: STEPCT解析當前小時資料（過濾前自動備份 CT_EVENT -> CT_EVENT_Bof）
                classifier.process_files(target_datetime)
                classifier.remove_noise_actions()
                classifier.build_action_json()

                # 2. 核心修復：當前最新時間也必須調用波型追溯切片
                segmenter.run_batch(manual_date=curr_date, save_img=False)

            self.log("✅ 前置處理 Pipeline 完成！")
        except Exception as e:
            self.log(f"[Pipeline 錯誤] 執行失敗: {str(e)}")
            traceback.print_exc()

    def _process_phm_data(self, base_path, num_days, scan_5days=False):
        """背景資料分析工作線程 (線程安全：UI 參數皆從外部傳入)"""
        try:
            if num_days < 1:
                self.log("[錯誤] 天數必須大於 0。")
                return
                
            if not os.path.exists(base_path):
                self.log(f"[錯誤] 基本路徑不存在: {base_path}")
                return
            
            now = get_system_time()
            target_datetime = (now.strftime("%Y%m%d"), now.strftime("%H"))

            # 1. 執行前置分類與追溯 Pipeline
            self._run_pipeline(base_path, target_datetime, scan_5days)

            # 2. 計算目標掃描日期清單
            target_dates = [(now - timedelta(days=i)).strftime("%Y%m%d") for i in range(num_days)]
            display_dates = [(now - timedelta(days=i)).strftime("%m/%d") for i in range(num_days)]
            self.root.after(0, self._rebuild_tree_columns, display_dates, num_days)

            self.log(f"正在掃描近 {num_days} 日的歷史 TRACE 數據...")
            trace_base = os.path.join(base_path, "COMPONENT", "TRACE")
            
            comp_data_map = {}
            for date_str in target_dates:
                pattern = os.path.join(trace_base, "*", date_str, "*", "*.csv")
                files = glob.glob(pattern)
                for f in files:
                    comp_name = Path(f).parent.name
                    if comp_name not in comp_data_map:
                        comp_data_map[comp_name] = {d: [] for d in target_dates}
                        
                    feats = extract_cycle_features(f)
                    if feats:
                        comp_data_map[comp_name][date_str].append(feats)

            if not comp_data_map:
                self.log(f"近 {num_days} 天無任何 TRACE 數據。")
                self.root.after(0, self._clear_tree)
                return

            self.log(f"開始計算 {len(comp_data_map)} 個元件的健康度 (Z-Score 映射模式)...")
            final_results = []
            feature_columns = ['max_torque', 'rms_torque', 'std_torque']
            
            for comp, date_dict in comp_data_map.items():
                total_samples = sum(len(feats) for feats in date_dict.values())
                if total_samples == 0:
                    continue 
                
                # 依日期順序搜集特徵
                all_feats_list = []
                sample_counts_per_day = []
                for d in target_dates:
                    feats = date_dict[d]
                    all_feats_list.extend(feats)
                    sample_counts_per_day.append(len(feats))
                    
                df_comp = pd.DataFrame(all_feats_list)
                
                if not all(col in df_comp.columns for col in feature_columns):
                    self.log(f"[警告] 元件 {comp} 缺少必要特徵欄位，跳過計算。")
                    continue

                if len(df_comp) < 5:
                    health_scores = [98.0] * len(df_comp)
                else:
                    X = df_comp[feature_columns].to_numpy()
                    pipeline = Pipeline([
                        ('isolation_forest', IsolationForest(
                            n_estimators=100, 
                            contamination=0.01, 
                            random_state=42
                        ))
                    ])
                    pipeline.fit(X)
                    scores = pipeline.decision_function(X)
                    
                    mean_score = np.mean(scores)
                    std_score = np.std(scores)
                    
                    health_scores = []
                    for s in scores:
                        z = (mean_score - s) / (std_score + 1e-9)
                        score = 98.0 - (z * 7.0)
                        score = max(0.0, min(100.0, score))
                        health_scores.append(score)
                
                # 準確依照每天的 sample count 切片
                idx = 0
                daily_scores = []
                for count in sample_counts_per_day:
                    if count == 0:
                        daily_scores.append("-")
                    else:
                        day_avg = np.mean(health_scores[idx : idx + count])
                        daily_scores.append(f"{day_avg:.1f}")
                        idx += count
                
                final_results.append((comp, *daily_scores))

            final_results.sort(key=lambda x: x[0])
            self.root.after(0, self._populate_tree, final_results)
            self.log("✅ 流程結束，健康度分析更新完成。")
            
            self.current_anomalies = []
            for row in final_results:
                comp = row[0]
                latest_score_str = row[1]  # Day 1 最新分數
                if latest_score_str != "-":
                    try:
                        score_val = float(latest_score_str)
                        if score_val < getattr(self, 'anomaly_threshold', 90.0):
                            self.current_anomalies.append((comp, score_val))
                    except ValueError:
                        pass

            del comp_data_map, final_results
            gc.collect()

        except Exception as e:
            self.log(f"[系統錯誤] {str(e)}")
            traceback.print_exc()
        finally:
            self.is_scanning = False
            self.root.after(0, self._scan_finished_ui)

    def _scan_finished_ui(self):
        self.btn_force_update.config(state=tk.NORMAL)
        if hasattr(self, 'btn_update_5days'):
            self.btn_update_5days.config(state=tk.NORMAL)
        
        self.status_lbl.config(
            text="狀態：等待00分/20分/40分執行" if self.auto_running else "狀態：閒置中", 
            fg="green" if self.auto_running else "blue"
        )
        if self.auto_running:
            self._cancel_timer()
            self.timer_id = self.root.after(self._get_next_run_time(), self.run_update_thread)

    def _rebuild_tree_columns(self, display_dates, num_days):
        cols = ["Component"] + [f"Day{i+1}" for i in range(num_days)]
        self.tree["columns"] = cols
        
        self.tree.heading("Component", text="元件名稱")
        self.tree.column("Component", width=180, anchor="w")
        
        for i, date_str in enumerate(display_dates):
            col_id = f"Day{i+1}"
            self.tree.heading(col_id, text=date_str)
            self.tree.column(col_id, width=70, anchor="center")

    def _clear_tree(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

    def _populate_tree(self, results):
        self._clear_tree()
        for row in results:
            self.tree.insert("", "end", values=row)

    def show_sop_alarm_popup(self):
        """現場人員專屬保養 SOP 彈窗"""
        popup = tk.Toplevel(self.root)
        popup.title("⚠️ 設備異常預防保養指示")
        popup.geometry("650x550")
        popup.attributes("-topmost", True)
        popup.grab_set()

        header_frame = ttk.Frame(popup, padding=15)
        header_frame.pack(fill="x")
        
        tk.Label(header_frame, text="🚨 系統偵測到馬達運作阻力異常增加！", font=("微軟正黑體", 16, "bold"), fg="red").pack(pady=(0, 5))
        tk.Label(header_frame, text="可能原因為【滑塊乾澀缺油】或【機構磨損卡滯】。\n為了防止機台停線，請現場人員依照下方 SOP 立即檢查。", 
                 font=("微軟正黑體", 12), fg="#333333", justify="center").pack()

        list_frame = ttk.LabelFrame(popup, text="需檢查的伺服馬達", padding=10)
        list_frame.pack(fill="both", expand=True, padx=20, pady=5)
        
        tree = ttk.Treeview(list_frame, columns=("comp", "score"), show="headings", height=4)
        tree.heading("comp", text="元件名稱 (Component)")
        tree.heading("score", text="當前健康度")
        tree.column("comp", width=350, anchor="center")
        tree.column("score", width=150, anchor="center")
        tree.pack(fill="both", expand=True)

        for comp, score in self.current_anomalies:
            tree.insert("", "end", values=(comp, f"{score:.1f}%"))

        sop_frame = ttk.LabelFrame(popup, text="現場人員檢修任務 (請逐一完成並打勾)", padding=10)
        sop_frame.pack(fill="x", padx=20, pady=10)
        
        self.chk_vars = []
        sops = [
            "步驟一：目視檢查該元件的【滑軌】是否有異物、碎屑卡住。",
            "步驟二：觸摸或觀察機台滑塊與導軌的【潤滑油】是否充足，若乾澀請立即手動補油。",
            "步驟三：檢查傳動機構 (如皮帶、螺桿) 是否有明顯磨損或金屬碎屑。"
        ]
        
        for text in sops:
            var = tk.BooleanVar(value=False)
            self.chk_vars.append(var)
            chk = ttk.Checkbutton(sop_frame, text=text, variable=var)
            chk.pack(anchor="w", pady=6, padx=10)

        bottom_frame = ttk.Frame(popup)
        bottom_frame.pack(pady=15)

        def on_confirm():
            if not all(v.get() for v in self.chk_vars):
                messagebox.showwarning("操作提示", "請確實完成並勾選所有 SOP 檢查項目！", parent=popup)
                return
            popup.grab_release()
            popup.destroy()
            self.log("現場人員已完成異常 SOP 檢查確認。")

        style = ttk.Style()
        style.configure("Safe.TButton", font=("微軟正黑體", 11, "bold"), foreground="green")
        style.configure("Call.TButton", font=("微軟正黑體", 11, "bold"), foreground="red")

        ttk.Button(bottom_frame, text="✅ 我已完成上述檢查並補油", style="Safe.TButton", command=on_confirm).pack(side="left", padx=15)
        ttk.Button(bottom_frame, text="📞 異常無法排除，呼叫設備工程師", style="Call.TButton", command=popup.destroy).pack(side="left", padx=15)


if __name__ == "__main__":
    root = tk.Tk()
    app = PHMDashboardApp(root)
    root.mainloop()