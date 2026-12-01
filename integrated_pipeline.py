import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import os
import glob
import shutil
import pandas as pd
from datetime import datetime, timedelta
import threading
import time
import tempfile
import re
import json
import queue
from pathlib import Path
from collections import defaultdict

# 載入 S1 相依模組
from filter_v2 import LimitCalculator
from utils import app_state

# 載入 S2 相依模組
try:
    from wave_segmenter import (load_task_configs, save_task_configs, 
                                execute_trace_analysis, scan_waveform_tasks, is_crossing_midnight)
    WAVE_SEGMENTER_AVAILABLE = True
except ImportError:
    WAVE_SEGMENTER_AVAILABLE = False


class IntegratedPipelineApp:
    def __init__(self, parent):
        self.root = parent
        self.config_file = "config.json"
        
        # 共用狀態與變數
        self.step_dir = tk.StringVar()
        self.cycle_interval = tk.StringVar()
        self.save_img_var = tk.BooleanVar()
        self.status_var = tk.StringVar(value="系統就緒")
        
        # 執行緒控制與標記
        self.is_custom_config = False
        self.is_running = False
        self.monitor_thread = None
        self.test_thread = None
        
        # 佇列 (確保執行緒安全的 UI 更新)
        self.ui_queue = queue.Queue()
        self.log_queue = queue.Queue()
        
        # S2 任務設定
        self.seg_configs = []
        if WAVE_SEGMENTER_AVAILABLE:
            self.seg_configs = load_task_configs()

        self.create_widgets()
        self.load_config()
        self.root.winfo_toplevel().protocol("WM_DELETE_WINDOW", self.on_closing)
        
        # 啟動背景更新
        self.schedule_update()
        self.check_queues()
        
        # 自動掃描 S2 任務
        self.root.after(1000, self.auto_scan_s2_tasks)

    def create_widgets(self):
        """重新規劃的整合式 UI"""
        # ================= 1. 全域設定區 =================
        config_frame = ttk.LabelFrame(self.root, text="全域設定 (Data Pipeline)", padding=10)
        config_frame.pack(fill=tk.X, padx=10, pady=5)
        
        ttk.Label(config_frame, text="監控路徑:").grid(row=0, column=0, sticky="e", padx=5, pady=5)
        ttk.Entry(config_frame, textvariable=self.step_dir, width=60).grid(row=0, column=1, sticky="w", padx=5)
        
        ttk.Label(config_frame, text="循環間隔 (分):").grid(row=0, column=2, sticky="e", padx=(20, 5))
        ttk.Entry(config_frame, textvariable=self.cycle_interval, width=5).grid(row=0, column=3, sticky="w")
        
        ttk.Checkbutton(config_frame, text="S2 產生波型圖片", variable=self.save_img_var).grid(row=0, column=4, padx=(20, 5))

        # ================= 2. 核心控制區 =================
        ctrl_frame = ttk.Frame(self.root)
        ctrl_frame.pack(fill=tk.X, padx=10, pady=5)
        
        self.btn_test = ttk.Button(ctrl_frame, text="執行近5日數據 (S1+S2)", command=self.run_historical_test)
        self.btn_test.pack(side=tk.LEFT, padx=5)
        
        self.btn_start = ttk.Button(ctrl_frame, text="▶ 開始自動監控", command=self.start_monitor)
        self.btn_start.pack(side=tk.LEFT, padx=5)
        
        self.btn_stop = ttk.Button(ctrl_frame, text="⏹ 停止監控", command=self.stop_monitor, state=tk.DISABLED)
        self.btn_stop.pack(side=tk.LEFT, padx=5)
        
        ttk.Label(ctrl_frame, textvariable=self.status_var, foreground="blue", font=("", 10, "bold")).pack(side=tk.RIGHT, padx=10)

        # ================= 3. 下方資訊區 (任務列表 & 日誌) =================
        bottom_frame = ttk.Frame(self.root)
        bottom_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        # 左側：S2 任務列表
        task_frame = ttk.LabelFrame(bottom_frame, text="S2 波型追溯任務", padding=5)
        task_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        
        btn_row = ttk.Frame(task_frame)
        btn_row.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(btn_row, text="🔍 重新掃描", command=self.auto_scan_s2_tasks).pack(side=tk.LEFT)
        ttk.Button(btn_row, text="刪除選取", command=self.delete_s2_task).pack(side=tk.LEFT, padx=5)
        
        columns = ("name", "station_name", "target_axis")
        self.task_tree = ttk.Treeview(task_frame, columns=columns, show='headings', height=10)
        self.task_tree.heading("name", text="任務名稱")
        self.task_tree.heading("station_name", text="工位")
        self.task_tree.heading("target_axis", text="目標軸")
        self.task_tree.column("name", width=120)
        self.task_tree.column("station_name", width=80)
        self.task_tree.column("target_axis", width=80)
        self.task_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        scroll_tree = ttk.Scrollbar(task_frame, command=self.task_tree.yview)
        scroll_tree.pack(side=tk.RIGHT, fill=tk.Y)
        self.task_tree.config(yscrollcommand=scroll_tree.set)
        
        # 右側：統一日誌
        log_frame = ttk.LabelFrame(bottom_frame, text="系統日誌 (S1 & S2)", padding=5)
        log_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, wrap=tk.WORD, font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)

        self.update_task_tree()

    # ================= 背景佇列與 UI 更新 =================
    def check_queues(self):
        try:
            while True:
                msg = self.log_queue.get_nowait()
                ts = datetime.now().strftime('%H:%M:%S')
                self.log_text.insert(tk.END, f"[{ts}] {msg}\n")
                self.log_text.see(tk.END)
        except queue.Empty: pass
        
        try:
            while True:
                cmd, *args = self.ui_queue.get_nowait()
                if cmd == "status":
                    self.status_var.set(args[0])
                elif cmd == "lock_ui":
                    self.btn_test.config(state=tk.DISABLED)
                    self.btn_start.config(state=tk.DISABLED)
                    if args and args[0] == "monitor":
                        self.btn_stop.config(state=tk.NORMAL)
                elif cmd == "unlock_ui":
                    self.btn_test.config(state=tk.NORMAL)
                    self.btn_start.config(state=tk.NORMAL)
                    self.btn_stop.config(state=tk.DISABLED)
        except queue.Empty: pass
        
        self.root.after(100, self.check_queues)

    def log(self, message):
        self.log_queue.put(message)

    # ================= 整合控制邏輯 =================
    def run_historical_test(self, on_complete=None):
        """
        執行歷史資料分析。
        :param on_complete: 外部呼叫時可傳入 callback function, 格式為 fn(success: bool, msg: str)
        """
        if not self.step_dir.get():
            err_msg = "請先設定監控路徑"
            messagebox.showerror("錯誤", err_msg) if not on_complete else None
            if on_complete: on_complete(False, err_msg)
            return
            
        if self.test_thread and self.test_thread.is_alive():
            err_msg = "歷史測試執行中，請稍候..."
            self.log(err_msg)
            if on_complete: on_complete(False, err_msg)
            return

        self.ui_queue.put(("lock_ui", "test"))
        self.ui_queue.put(("status", "執行近5日歷史數據中..."))
        
        self.test_thread = threading.Thread(
            target=self._historical_worker, 
            args=(on_complete,), 
            daemon=True
        )
        self.test_thread.start()

    def _historical_worker(self, on_complete=None):
        """實際執行 S1+S2 的背景工作"""
        success = False
        msg = ""
        try:
            self.log("=" * 40)
            self.log("[S1] 階段 1：開始處理近 5 日 STEPCT 檔案...")
            self.process_files(target_datetime=None)
            
            self.log("[S1] 階段 2：執行去雜訊處理 (remove_noise_actions)...")
            self.remove_noise_actions()
            
            self.log("[S1] 階段 3：建立 Action JSON 上下限...")
            self.build_action_json()
            
            self.log("-" * 40)
            self.log("[S2] 階段 4：準備執行歷史波型追溯...")
            
            self.auto_scan_s2_tasks()
            
            if not self.seg_configs:
                self.log("[S2 嚴重警告] 任務列表為空！請確認 S1 是否有成功產出資料，或資料夾結構是否符合 S2 需求。")
            else:
                self.log(f"[S2] 掃描完成，共載入 {len(self.seg_configs)} 個追溯任務準備執行。")

            recent_md_dates = [(datetime.now() - timedelta(days=i)).strftime("%m%d") for i in range(5)]
            recent_md_dates.reverse()
            
            for md in recent_md_dates:
                self.log(f"\n[S2] >>> 開始處理日期: {md} <<<")
                self._seg_run_batch(is_manual=True, target_date_md=md)
            
            success = True
            msg = "S1 與 S2 歷史數據處理完成"
            
        except Exception as e:
            import traceback
            msg = f"發生例外錯誤: {str(e)}"
            self.log(f"[Pipeline 崩潰] {msg}")
            self.log(traceback.format_exc()) 
            
        finally:
            self.log("=" * 40)
            self.ui_queue.put(("unlock_ui",))
            self.ui_queue.put(("status", "系統就緒" if success else "執行失敗"))
            
            if on_complete:
                on_complete(success, msg)

    def _seg_run_batch(self, is_manual=False, target_date_md=None):
        """執行 S2 任務 (加入深度日誌追蹤)"""
        if not WAVE_SEGMENTER_AVAILABLE:
            self.log("[S2 錯誤] 找不到 wave_segmenter 模組，無法執行波型追溯。")
            return
            
        if not self.seg_configs:
            self.log("[S2 警告] 沒有可執行的任務，請點擊「重新掃描」或確認資料來源。")
            return
        
        save_img = self.save_img_var.get()
        dummy_stop_event = threading.Event() 
        executed_count = 0
        
        for cfg in self.seg_configs:
            if not self.is_running and not is_manual: 
                self.log("[S2] 收到中斷訊號，停止批次執行。")
                break 
            try:
                self.log(f"[S2] 開始任務 [{cfg.get('name')}] | 參數: manual_date={target_date_md}")
                
                cyc, out = execute_trace_analysis(
                    cfg, 
                    is_manual=is_manual, 
                    manual_date=target_date_md, 
                    save_img=save_img, 
                    stop_event=dummy_stop_event, 
                    log_fn=lambda m: self.log(f"    > {m}") 
                )
                executed_count += 1
                self.log(f"[S2] 任務 [{cfg.get('name')}] 完成: 成功產出 {out}/{cyc} 組")
                
            except Exception as e:
                import traceback
                self.log(f"[S2 錯誤] 任務 [{cfg.get('name')}] 執行失敗: {e}")
                self.log(traceback.format_exc())
                
        self.log(f"[S2] 日期 {target_date_md if target_date_md else '當前週期'} 處理完畢，共執行 {executed_count} 個任務。")

    def start_monitor(self):
        if not self.step_dir.get():
            messagebox.showerror("錯誤", "請先設定監控路徑")
            return
            
        self.is_running = True
        self.ui_queue.put(("lock_ui", "monitor"))
        
        try:
            interval = int(self.cycle_interval.get())
            if interval < 1: interval = 1
        except:
            interval = 10
            self.cycle_interval.set("10")
            
        self.ui_queue.put(("status", f"監控中 (間隔 {interval} 分)"))
        self.log("=" * 40)
        self.log(f"啟動自動化流水線 (路徑: {self.step_dir.get()})")
        
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()

    def stop_monitor(self):
        self.is_running = False
        self.ui_queue.put(("unlock_ui",))
        self.ui_queue.put(("status", "已停止"))
        self.log("收到停止訊號，等待當前週期結束...")

    def _monitor_loop(self):
        """背景自動監控迴圈"""
        while self.is_running:
            if WAVE_SEGMENTER_AVAILABLE and is_crossing_midnight():
                self.log("跨日時段暫停執行 (23:59-00:01)")
                while is_crossing_midnight() and self.is_running:
                    time.sleep(5)
                if not self.is_running: break
                self.log("跨日時段結束，恢復執行")

            try:
                self.log("[Pipeline] 啟動 S1 處理當前小時數據...")
                self.process_files(self.get_hour())
                self.remove_noise_actions()
                self.build_action_json()
                
                if self.is_running:
                    self.log("[Pipeline] S1 完成，觸發 S2 波型追溯...")
                    self.auto_scan_s2_tasks()
                    self._seg_run_batch(is_manual=False)
                    
            except Exception as e:
                import traceback
                self.log(f"[Pipeline 週期崩潰] {str(e)}")
                self.log(traceback.format_exc())

            interval = int(self.cycle_interval.get()) * 60
            self.log(f"週期完成，休眠 {interval//60} 分鐘...")
            
            for _ in range(interval):
                if not self.is_running:
                    break
                time.sleep(1)

    # ================= S1 核心邏輯 =================
    def get_hour(self):
        now = datetime.now()
        return (now.strftime("%Y%m%d"), now.strftime("%H"))

    def get_files(self, target_datetime=None):
        base_path = Path(self.step_dir.get()) / "STEPCT"
        if target_datetime:
            date_str, hour_str = target_datetime
            return glob.glob(str(base_path / date_str / f"*{date_str}{hour_str}*.csv"))
        
        recent_dates = [(datetime.now() - timedelta(days=i)).strftime("%Y%m%d") for i in range(5)]
        allct_files = []
        for date_str in recent_dates:
            date_path = base_path / date_str
            if date_path.exists():
                allct_files.extend(glob.glob(str(date_path / f"*{date_str}*.csv")))
        return allct_files

    def find_columns(self, df, prefix):
        pattern = re.compile(f"^{re.escape(prefix)}.*$", re.IGNORECASE)
        matches = [col for col in df.columns if pattern.match(col)]
        return matches[0] if matches else None

    def transform_action_data(self, group):
        df = group.copy()
        df.columns = [c.upper() for c in df.columns]
        start_time_col = next((col for col in df.columns if "開始時間" in col or "开始时间" in col), None)
        if not start_time_col: raise ValueError("找不到開始時間欄位")
        actual_col = self.find_columns(df, "ACTUAL")
        if not actual_col: raise ValueError("找不到 Actual 欄位")
        
        result = pd.DataFrame()
        result["timestamp"] = pd.to_datetime(df[start_time_col]).astype('int64') // 10**6
        result["count"] = 0
        result["ms"] = pd.to_numeric(df[actual_col], errors='coerce')
        return result

    def process_and_classify_csv(self, filepath, target_datetime=None):
        temp_dir = tempfile.mkdtemp(prefix="csv_classify_")
        temp_file = os.path.join(temp_dir, os.path.basename(filepath))
        try:
            shutil.copy2(filepath, temp_file)
            required_cols = ['动作', '模块', '开始时间', 'Actual', 'Target']
            header_df = pd.read_csv(temp_file, nrows=0)
            available_cols = list(header_df.columns)
            
            usecols = []
            col_mapping = {}
            for req in required_cols:
                matched = next((c for c in available_cols if req.lower() in c.lower() or c.lower() in req.lower()), None)
                if matched:
                    usecols.append(matched)
                    col_mapping[matched] = req
                    
            if len(usecols) < 2: return False

            for chunk in pd.read_csv(temp_file, usecols=usecols, chunksize=10000):
                chunk = chunk.rename(columns=col_mapping)
                if "动作" not in chunk.columns or "模块" not in chunk.columns: continue
                
                for (module, action), group in chunk.groupby(["模块", "动作"]):
                    safe_module = "".join(c if c.isalnum() or c in "_-" else "_" for c in str(module))
                    safe_action = "".join(c if c.isalnum() or c in "_-" else "_" for c in str(action))
                    CT_EVENT_dir = os.path.join(self.step_dir.get(), "COMPONENT", "CT_EVENT", safe_module)
                    os.makedirs(CT_EVENT_dir, exist_ok=True)
                    
                    if len(group) < 3: continue
                    try:
                        processed_group = self.transform_action_data(group)
                    except ValueError: continue

                    CT_EVENT_file = os.path.join(CT_EVENT_dir, f"{safe_action}.csv")
                    if os.path.exists(CT_EVENT_file):
                        existing_df = pd.read_csv(CT_EVENT_file)
                        merged_df = pd.concat([existing_df, processed_group], ignore_index=True)
                        merged_df = merged_df.drop_duplicates(subset=['timestamp', 'ms']).sort_values(by="timestamp", ascending=False)
                        merged_df.head(30000).to_csv(CT_EVENT_file, index=False)
                    else:
                        processed_group.to_csv(CT_EVENT_file, index=False)
            return True
        except Exception as e:
            self.log(f"處理失敗 {os.path.basename(filepath)}: {e}")
            return False
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def process_files(self, target_datetime=None):
        files = self.get_files(target_datetime)
        if not files: return
        for f in files:
            self.process_and_classify_csv(f, target_datetime)

    def remove_noise_actions(self):
        CT_EVENT_dir = os.path.join(self.step_dir.get(), "COMPONENT", "CT_EVENT", '*')
        base = Path(CT_EVENT_dir.rstrip('*'))
        if os.path.isdir(base):
            for module in sorted(d for d in base.iterdir() if d.is_dir()):
                groups = defaultdict(list)
                for f in module.glob("CT*.csv"):
                    groups[f.name.split('_')[0]].append((f, f.stat().st_size))
                for items in groups.values():
                    if len(items) > 1:
                        sorted_items = sorted(items, key=lambda x: x[1])
                        for small_f, _ in sorted_items[:-1]:
                            small_f.unlink(missing_ok=True)

    def build_action_json(self):
        CT_EVENT_dir = os.path.join(self.step_dir.get(), "COMPONENT", "CT_EVENT", '*')
        base = Path(CT_EVENT_dir.rstrip('*'))
        if os.path.isdir(base):
            calculator = LimitCalculator()
            for dirpath in (d for d in base.iterdir() if d.is_dir()):
                for f in dirpath.glob("CT*.csv"):
                    try:
                        df = pd.read_csv(f).set_index("timestamp").sort_index()
                        calculator.process(dirpath.name, f.name[:-4], df.iloc[-2000:]['ms'].to_numpy())
                    except: pass

    # ================= S2 核心邏輯 =================
    def auto_scan_s2_tasks(self):
        if not WAVE_SEGMENTER_AVAILABLE: return
        try:
            new_tasks = scan_waveform_tasks(app_state.data_dir)
            existing_names = {c["name"] for c in self.seg_configs}
            for task in new_tasks:
                if task["name"] not in existing_names:
                    self.seg_configs.append(task)
            save_task_configs(self.seg_configs)
            self.update_task_tree()
        except Exception as e:
            self.log(f"[S2] 掃描任務失敗: {e}")

    def update_task_tree(self):
        self.task_tree.delete(*self.task_tree.get_children())
        for cfg in self.seg_configs:
            self.task_tree.insert("", tk.END, values=(cfg.get("name",""), cfg.get("station_name",""), cfg.get("target_axis","")))

    def delete_s2_task(self):
        sel = self.task_tree.selection()
        if not sel: return
        name = self.task_tree.item(sel[0])['values'][0]
        self.seg_configs = [c for c in self.seg_configs if c["name"] != name]
        if WAVE_SEGMENTER_AVAILABLE: save_task_configs(self.seg_configs)
        self.update_task_tree()
        self.log(f"[S2] 刪除任務: {name}")

    # ================= 基礎架構 =================
    def update_base_path(self):
        """若使用者有 config.json 指定路徑，就停止覆蓋，否則依照 app_state 變動更新"""
        if not self.is_custom_config and str(app_state.data_dir) != self.step_dir.get():
            self.step_dir.set(app_state.data_dir)
            
    def schedule_update(self):
        self.update_base_path()
        self.root.after(200, self.schedule_update)

    def load_config(self):
        """讀取設定，若有 config.json 則完全依賴它，否則採用 app_state.data_dir 預設值"""
        config_loaded = False
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    cfg = json.load(f).get("pipeline_config", {})
                    if "step_dir" in cfg and cfg["step_dir"]:
                        self.step_dir.set(cfg["step_dir"])
                        self.is_custom_config = True 
                        config_loaded = True
                    if "cycle_interval" in cfg:
                        self.cycle_interval.set(str(cfg["cycle_interval"]))
                    if "save_img" in cfg:
                        self.save_img_var.set(cfg["save_img"])
                self.log("系統：已成功讀取 config.json 設定檔。")
            except Exception as e:
                self.log(f"系統：讀取 config.json 失敗 ({e})，將改用預設值。")

        if not config_loaded:
            self.step_dir.set(app_state.data_dir)
            self.cycle_interval.set("10")
            self.save_img_var.set(True)
            self.log("系統：找不到設定檔，套用預設 Default 參數。")

    def save_config(self):
        try:
            data = {}
            if os.path.exists(self.config_file):
                try:
                    with open(self.config_file, 'r', encoding='utf-8') as f: data = json.load(f)
                except: pass
            data["pipeline_config"] = {"step_dir": self.step_dir.get(), "cycle_interval": int(self.cycle_interval.get())}
            with open(self.config_file, 'w', encoding='utf-8') as f: json.dump(data, f)
        except: pass

    def on_closing(self):
        self.is_running = False
        self.save_config()
        self.root.winfo_toplevel().destroy()

def main():
    root = tk.Tk()
    root.title("STEPCT 整合預測性維護流水線 (S1+S2)")
    root.geometry("950x750")
    app = IntegratedPipelineApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()