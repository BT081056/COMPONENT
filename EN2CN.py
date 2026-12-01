"""
英文名稱轉中文名稱轉換器
讀取 language/ 資料夾下所有 CSV 配置，依據 STATION 提供查詢功能
"""

import os
import glob
import csv
import json
import datetime
import pandas as pd
from typing import Optional, Dict, List, Set
import sys
import tkinter as tk
from tkinter import ttk, messagebox
from utils import app_state

class langtrans():
    # 建立類別層級的變數來記錄實例與載入狀態
    _instance = None
    _is_loaded = False
    def __new__(cls, *args, **kwargs):
        # 如果還沒有實例，就建立一個新的；如果有了，就回傳已經建立的[cite: 5]
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    def __init__(self):
        if langtrans._is_loaded:
            return
        # 配置檔路徑：執行檔目錄下的 language/ 資料夾
        self.language_dir = os.path.join(app_state.data_dir, "PARTNAME")
        if not os.path.exists(self.language_dir):
            self.language_dir = os.path.join(app_state.data_dir, "language")
        
        # 日誌檔路徑：執行檔目錄下的 logs/ 資料夾
        self.log_dir = os.path.join(app_state.exe_dir, "logs")
        self.log_file = os.path.join(self.log_dir, "translate_log.csv")
        
        # 資料儲存: {STATION: {PART_ID: NAME_CN}} (所有檔案合併)
        self.station_data: Dict[str, Dict[str, str]] = {}
        self.current_station: Optional[str] = None
        
        # 標記日誌系統是否可用（初始化失敗時降級處理）
        self._log_enabled = False
        
        # 初始化日誌系統（必須在載入配置前，才能記錄載入過程的錯誤）
        self._init_log_system()
        
        # 載入所有配置
        self._load_all_configs()
        
        langtrans._is_loaded = True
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
        """寫入轉換記錄到本地 CSV"""
        if not self._log_enabled:
            return  # 日誌系統不可用，靜默跳過
            
        try:
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            
            with open(self.log_file, 'a', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow([timestamp, station, part_en, result, status, source, message])
                
        except Exception as e:
            print(f"[LOG ERROR] 寫入日誌失敗: {str(e)}")
    
    # ═══════════════════════════════════════════════════════
    # 配置載入
    # ═══════════════════════════════════════════════════════
    def _load_all_configs(self) -> bool:
        """載入 PARTNAME/ 資料夾下所有 CSV 檔案，合併為總表"""
        try:
            # 確保資料夾存在
            if not os.path.exists(self.language_dir):
                msg = f"找不到 PARTNAME 資料夾: {self.language_dir}"
                self._write_log(status="warn", source="system", message=msg)
                
                os.makedirs(self.language_dir, exist_ok=True)
                msg = f"已建立 PARTNAME 資料夾: {self.language_dir}"
                self._write_log(status="info", source="system", message=msg)
                return False
            
            # 搜尋所有 CSV 檔案
            csv_pattern = os.path.join(self.language_dir, "*.csv")
            csv_files = glob.glob(csv_pattern)
            
            if not csv_files:
                msg = "PARTNAME 資料夾中沒有 CSV 檔案"
                print(msg)
                self._write_log(status="warn", source="system", message=msg)
            else:
                # 載入每個 CSV 並合併
                success_count = 0
                for csv_path in sorted(csv_files):
                    filename = os.path.basename(csv_path)
                    if self._load_single_config(csv_path, filename):
                        print(f"已載入: {filename}")
                        success_count += 1
                
                msg = f"共載入 {len(csv_files)} 個配置檔，成功 {success_count} 個，合併後 {len(self.station_data)} 個 STATION"
                print(msg)
                self._write_log(status="info", source="system", message=msg)
            
            # --- 新增讀取 config.json 中的自訂翻譯 ---
            config_path = os.path.join(app_state.exe_dir, "config.json")
            if os.path.exists(config_path):
                try:
                    with open(config_path, 'r', encoding='utf-8') as f:
                        config_data = json.load(f)
                    
                    # 讀取被隱藏的項目
                    hidden_items = config_data.get('hidden_items', {})
                    
                    # 載入自訂翻譯
                    custom_mapping = config_data.get('en2cn_mapping', {})
                    for station, mappings in custom_mapping.items():
                        if station not in self.station_data:
                            self.station_data[station] = {}
                        for part_id, name_cn in mappings.items():
                            self.station_data[station][part_id] = name_cn
                    
                    # 過濾掉被隱藏的項目
                    for station, parts in hidden_items.items():
                        if station in self.station_data:
                            for part_id in parts:
                                if part_id in self.station_data[station]:
                                    del self.station_data[station][part_id]
                    
                    print(f"已載入 config.json 內的自訂翻譯設定")
                except Exception as e:
                    print(f"載入 config.json 自訂翻譯失敗: {e}")
            
            return len(self.station_data) > 0
        
        except Exception as e:
            msg = f"載入配置失敗: {str(e)}"
            print(msg)
            self._write_log(status="error", source="system", message=msg)
            return False

    
    def _load_single_config(self, csv_path: str, filename: str) -> bool:
        """載入單一 CSV 檔案，合併到總表"""
        try:
            # 讀取 CSV
            df = pd.read_csv(csv_path, encoding='utf-8-sig')
            if 'DI' in df.columns:
                if 'NAME_CN' not in df.columns:
                    df = df.rename(columns={'DI': 'NAME_CN'}) #### for CSA cyclone_CFAU(SEC)

            
            # 標準化欄位名稱（去除空白、轉大寫）
            df.columns = [c.strip().upper() for c in df.columns]
            
            # 驗證必要欄位
            required = {'STATION', 'PART_ID', 'NAME_CN'}
            if not required.issubset(set(df.columns)):
                missing = required - set(df.columns)
                msg = f"{filename} 缺少欄位: {missing}"
                print(msg)
                self._write_log(status="error", source="system", message=msg)
                return False
            
            # 合併到總表（相同 STATION + PART_ID 後覆蓋前）
            for _, row in df.iterrows():
                station = str(row['STATION']).strip()
                part_id = str(row['PART_ID']).strip()
                name_cn = str(row['NAME_CN']).strip()
                
                if station not in self.station_data:
                    self.station_data[station] = {}
                self.station_data[station][part_id] = name_cn
            
            # 加入內建詞彙（每個 STATION 通用）
            for station in self.station_data:
                self.station_data[station]['extend'] = "伸出"
                self.station_data[station]['retract'] = "縮回"
            
            return True
            
        except Exception as e:
            msg = f"載入 {filename} 失敗: {str(e)}"
            print(msg)
            self._write_log(status="error", source="system", message=msg)
            return False
    
    # ═══════════════════════════════════════════════════════
    # 設定方法
    # ═══════════════════════════════════════════════════════
    def set_station(self, station: str) -> bool:
        """設定目前使用的 STATION"""
        if station in self.station_data:
            self.current_station = station
            self._write_log(station=station, status="info", source="system", 
                           message=f"設定 STATION 為 {station}")
            return True
        
        msg = f"警告: STATION '{station}' 不存在"
        available = self.get_available_stations()
        self._write_log(station=station, status="warn", source="system", 
                        message=f"STATION '{station}' 不存在，可用: {available}")
        return False
    
    def get_available_stations(self) -> List[str]:
        """取得所有可用的 STATION"""
        return list(self.station_data.keys())
    
    def get_stations_list(self):
        """取得所有可用的 STATION"""
        return list(self.station_data[self.current_station].keys())
    
    # ═══════════════════════════════════════════════════════
    # 核心轉換方法（供外部呼叫）
    # ═══════════════════════════════════════════════════════
    def translate(self, part_en: str, station: Optional[str] = None) -> str:
        """英文代碼轉中文名稱"""
        target_station = station or self.current_station
        part_clean = part_en.strip()
        
        # 未指定 STATION
        if not target_station:
            return part_en
        
        station_dict = self.station_data.get(target_station, {})
        
        # 情況 1: 找到翻譯（來自 CSV 配置）
        if part_clean in station_dict:
            result = station_dict[part_clean]
            # 判斷是否為內建詞彙
            source = "builtin" if part_clean in ('extend', 'retract') else "csv"
            self._write_log(station=target_station, part_en=part_clean, result=result, 
                          status="hit", source=source, message="翻譯成功")
            return result
        
        # 情況 2: 未找到，回傳原文
        self._write_log(station=target_station, part_en=part_clean, result=part_clean, 
                       status="miss", source="fallback", message="找不到對應翻譯")
        return part_en

# ═══════════════════════════════════════════════════════
# UI 介面
# ═══════════════════════════════════════════════════════
class EN2CN_UI(ttk.Frame):
    # 修改建構子，增加 translator_instance 參數[cite: 5]
    def __init__(self, parent, translator_instance=None):
        super().__init__(parent)
        
        # 如果外部有傳入實例就使用外部的，否則建立新的 (單例模式會確保安全)[cite: 5]
        self.translator = translator_instance if translator_instance else langtrans()
        
        self.config_path = os.path.join(app_state.exe_dir, "config.json")
        self.setup_ui()
        self.refresh_list()
        
    def setup_ui(self):
        # ==========================================
        # 模擬日期設定區塊 (時光機模式) - 純內建彈窗版
        # ==========================================
        sim_frame = ttk.LabelFrame(self, text="系統測試設定 (時光機模式)", padding=10)
        sim_frame.pack(fill=tk.X, padx=5, pady=5)
        
        ttk.Label(sim_frame, text="模擬日期 (空白=真實時間):").grid(row=0, column=0, padx=5, pady=5)
        self.sim_date_var = tk.StringVar()
        
        # 手動輸入框
        #self.sim_date_entry = ttk.Entry(sim_frame, textvariable=self.sim_date_var, width=12)
        self.sim_date_entry = ttk.Entry(sim_frame, textvariable=self.sim_date_var, width=12, state='disabled')
        self.sim_date_entry.grid(row=0, column=1, padx=(5, 0), pady=5)
        
        # 呼叫自製日曆彈窗的按鈕
        cal_btn = ttk.Button(sim_frame, text="📅", width=3, command=lambda: SimpleDatePicker(self, self.sim_date_var))
        cal_btn.grid(row=0, column=2, padx=(0, 5), pady=5)
        
        # 一鍵清除並恢復真實時間的按鈕
        clear_btn = ttk.Button(sim_frame, text="✖ 清除", command=self.clear_simulation_date)
        clear_btn.grid(row=0, column=4, padx=5, pady=5)
        
        sim_save_btn = ttk.Button(sim_frame, text="儲存模擬日期", command=self.save_simulation_date)
        sim_save_btn.grid(row=0, column=3, padx=10, pady=5)
        
        self.load_simulation_date()  # 初始化載入現有的模擬日期

        # ==========================================
        # 原有：新增/修改 自訂翻譯對照
        # ==========================================
        input_frame = ttk.LabelFrame(self, text="新增/修改 自訂翻譯對照", padding=10)
        input_frame.pack(fill=tk.X, padx=5, pady=5)
        
        ttk.Label(input_frame, text="STATION:").grid(row=0, column=0, padx=5, pady=5)
        self.station_var = tk.StringVar()
        self.station_entry = ttk.Entry(input_frame, textvariable=self.station_var)
        self.station_entry.grid(row=0, column=1, padx=5, pady=5)
        
        ttk.Label(input_frame, text="英文 (PART_ID):").grid(row=1, column=0, padx=5, pady=5)
        self.part_en_var = tk.StringVar()
        self.part_en_entry = ttk.Entry(input_frame, textvariable=self.part_en_var)
        self.part_en_entry.grid(row=1, column=1, padx=5, pady=5)
        
        ttk.Label(input_frame, text="中文:").grid(row=1, column=2, padx=5, pady=5)
        self.name_cn_var = tk.StringVar()
        self.name_cn_entry = ttk.Entry(input_frame, textvariable=self.name_cn_var)
        self.name_cn_entry.grid(row=1, column=3, padx=5, pady=5)
        
        add_btn = ttk.Button(input_frame, text="建立", command=self.save_mapping)
        add_btn.grid(row=1, column=4, padx=10, pady=5)
        
        # ==========================================
        # 原有：列表顯示區
        # ==========================================
        list_frame = ttk.LabelFrame(self, text="所有翻譯對照總表 (包含原始 CSV 與 自訂)", padding=10)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        columns = ("station", "part_en", "name_cn", "source")
        self.tree = ttk.Treeview(list_frame, columns=columns, show='headings')
        self.tree.heading("station", text="STATION")
        self.tree.heading("part_en", text="英文 (PART_ID)")
        self.tree.heading("name_cn", text="中文")
        self.tree.heading("source", text="資料來源") 
        
        self.tree.column("station", width=120, anchor=tk.CENTER)
        self.tree.column("part_en", width=180)
        self.tree.column("name_cn", width=180)
        self.tree.column("source", width=150, anchor=tk.CENTER)
        
        self.tree.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)

        self.delete_btn = ttk.Button(self, text="刪除選取自訂項目", command=self.delete_mapping)
        self.delete_btn.pack(pady=5)

        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        

        

    def clear_simulation_date(self):
        """清除日期輸入框，並自動儲存恢復為真實時間"""
        self.sim_date_var.set("📅選擇日期")
        self.sim_date_entry.delete(0, 'end') 
        self.save_simulation_date() # 自動觸發儲存
    def load_simulation_date(self):
        """從 config.json 的 app_config 節點讀取模擬日期"""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
                app_config = config_data.get('app_config', {})
                sim_date = app_config.get('simulation_date', '')
                if sim_date == "":
                    sim_date = "📅選擇日期"
                self.sim_date_var.set(sim_date)
            except Exception as e:
                print(f"載入模擬日期失敗: {e}")

    def save_simulation_date(self):
        """儲存模擬日期回 config.json 的 app_config 節點"""
        date_str = self.sim_date_var.get().strip()
        config_data = {}
        if date_str == "📅選擇日期":
            date_str = ""
        
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
            except Exception: pass
            
        if 'app_config' not in config_data:
            config_data['app_config'] = {}
            
        config_data['app_config']['simulation_date'] = date_str
        
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(config_data, f, ensure_ascii=False, indent=4)
            msg = f"模擬日期已更新為: {date_str}" if date_str else "模擬日期已清除，將恢復真實時間運作。"
            messagebox.showinfo("成功", msg)
        except Exception as e:
            messagebox.showerror("錯誤", f"儲存失敗: {e}")

    def save_mapping(self):
        station = self.station_var.get().strip()
        part_en = self.part_en_var.get().strip()
        name_cn = self.name_cn_var.get().strip()
        
        if not station or not part_en or not name_cn:
            messagebox.showwarning("警告", "請填寫所有欄位")
            return
            
        config_data = {}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
            except:
                pass
                
        # 1. 確保 en2cn_mapping 結構存在
        if 'en2cn_mapping' not in config_data:
            config_data['en2cn_mapping'] = {}
        if station not in config_data['en2cn_mapping']:
            config_data['en2cn_mapping'][station] = {}
            
        # 2. 【關鍵修改】如果該項目之前被隱藏，必須先從 hidden_items 中移除，否則不會顯示
        if 'hidden_items' in config_data:
            if station in config_data['hidden_items']:
                if part_en in config_data['hidden_items'][station]:
                    del config_data['hidden_items'][station][part_en]
                    # 如果該 station 下沒有其他隱藏項，可選擇清理空字典，非必須
                    if not config_data['hidden_items'][station]:
                        del config_data['hidden_items'][station]

        # 3. 寫入新的自定義映射
        config_data['en2cn_mapping'][station][part_en] = name_cn
        
        # 4. 儲存到 config.json
        with open(self.config_path, 'w', encoding='utf-8') as f:
            json.dump(config_data, f, ensure_ascii=False, indent=4)
            
        # 5. 同步更新 live 翻譯器記憶體
        if station not in self.translator.station_data:
            self.translator.station_data[station] = {}
        self.translator.station_data[station][part_en] = name_cn
            
        # 6. 刷新列表
        self.refresh_list()
        
        # 7. 清空輸入框
        self.part_en_var.set('')
        self.name_cn_var.set('')
        messagebox.showinfo("成功", "已儲存對照")

        
    # 【修改位置 2】修改整個 refresh_list 以讀取 CSV 與自訂資料
    def refresh_list(self):
        # 先清空 Treeview 表格
        for item in self.tree.get_children():
            self.tree.delete(item)
        
        # 1. 讀取 config.json 來識別哪些是使用者「自訂」的
        custom_mapping = {}
        hidden_items = {}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
                custom_mapping = config_data.get('en2cn_mapping', {})
                hidden_items = config_data.get('hidden_items', {})
            except:
                pass
        
        display_data = []
        # 2. 直接從 live 翻譯器總表 (self.translator.station_data) 撈取所有合併後的資料
        for station, mappings in self.translator.station_data.items():
            for part_en, name_cn in mappings.items():
                
                # 判斷當前項目的來源種類
                if part_en not in ('extend', 'retract'):
                    if station in custom_mapping and part_en in custom_mapping[station]:
                        source_str = "自訂 (config.json)"
                    else:
                        source_str = "原始 CSV 配置"
                    
                    # 檢查是否為被隱藏的項目
                    if station in hidden_items and part_en in hidden_items[station]:
                        continue  # 跳過被隱藏的項目
                    display_data.append((station, part_en, name_cn, source_str))
        display_data.sort(key=lambda x: (x[0], x[1]))
        # 寫入表單中
        for station, part_en, name_cn, source_str in display_data:
            self.tree.insert("", tk.END, values=(station, part_en, name_cn, source_str))


    
    def delete_mapping(self):
        selected = self.tree.selection()
        if not selected:
            return
            
        item = self.tree.item(selected[0])
        # 這裡會解包出 4 個值
        station, part_en, name_cn, source = item['values']
        station = str(station)
        part_en = str(part_en)
        source = str(source)
        
        # 防呆：避免刪除內建詞彙
        if source == "系統內建":
            messagebox.showwarning("警告", "無法刪除系統內建詞彙！")
            return
        
        # 確認刪除
        if not messagebox.askyesno("確認", f"確定要隱藏此項目嗎？\n\nSTATION: {station}\nPART_ID: {part_en}\nNAME_CN: {name_cn}"):
            return
        
        config_data = {}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    config_data = json.load(f)
            except:
                pass
        
        # 初始化 hidden_items 節點
        if 'hidden_items' not in config_data:
            config_data['hidden_items'] = {}
        
        # 記錄被隱藏的項目
        if station not in config_data['hidden_items']:
            config_data['hidden_items'][station] = {}
        
        config_data['hidden_items'][station][part_en] = {
            'name_cn': name_cn,
            'source': source
        }
        
        # 如果是自訂項目，同時從 en2cn_mapping 中刪除
        if source == "自訂 (config.json)":
            if 'en2cn_mapping' in config_data and station in config_data['en2cn_mapping']:
                if part_en in config_data['en2cn_mapping'][station]:
                    del config_data['en2cn_mapping'][station][part_en]
        
        # 儲存到 config.json
        with open(self.config_path, 'w', encoding='utf-8') as f:
            json.dump(config_data, f, ensure_ascii=False, indent=4)
        
        # 重新載入配置
        self.translator.station_data.clear()
        self.translator._load_all_configs()
        
        # 重新整理介面
        self.refresh_list()
        messagebox.showinfo("成功", "已成功隱藏該項目！")

import calendar

# ==========================================
# 內建純 Tkinter 小日曆彈窗組件
# ==========================================
class SimpleDatePicker(tk.Toplevel):
    def __init__(self, parent, target_var):
        super().__init__(parent)
        self.title("選擇日期")
        self.target_var = target_var
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set() # 鎖定焦點
        
        # 初始化時間
        now = datetime.datetime.now()
        self.year = now.year
        self.month = now.month
        
        self.setup_ui()
        self.update_calendar()
        
        # 視窗置中於滑鼠附近
        self.update_idletasks()
        x = self.winfo_pointerx() - (self.winfo_width() // 2)
        y = self.winfo_pointery() - 10
        self.geometry(f"+{x}+{y}")

    def setup_ui(self):
        # 頂部控制列： < [年月] >
        header_frame = ttk.Frame(self, padding=5)
        header_frame.pack(fill=tk.X)
        
        ttk.Button(header_frame, text="<", width=3, command=self.prev_month).pack(side=tk.LEFT)
        self.lbl_month_year = ttk.Label(header_frame, text="", font=("微軟正黑體", 11, "bold"))
        self.lbl_month_year.pack(side=tk.LEFT, expand=True)
        ttk.Button(header_frame, text=">", width=3, command=self.next_month).pack(side=tk.RIGHT)
        
        # 星期標題
        self.cal_frame = ttk.Frame(self, padding=5)
        self.cal_frame.pack()
        
        days = ["一", "二", "三", "四", "五", "六", "日"]
        for i, day in enumerate(days):
            fg_color = "red" if i >= 5 else "black"
            ttk.Label(self.cal_frame, text=day, width=4, anchor="center", foreground=fg_color).grid(row=0, column=i, pady=2)
            
        self.day_buttons = []

    def update_calendar(self):
        self.lbl_month_year.config(text=f"{self.year}年 {self.month:02d}月")
        
        # 清除舊按鈕
        for btn in self.day_buttons:
            btn.destroy()
        self.day_buttons.clear()
        
        # 取得當月日曆矩陣
        cal = calendar.monthcalendar(self.year, self.month)
        for row_idx, week in enumerate(cal):
            for col_idx, day in enumerate(week):
                if day != 0:
                    btn = ttk.Button(self.cal_frame, text=str(day), width=3,
                                     command=lambda d=day: self.select_date(d))
                    btn.grid(row=row_idx+1, column=col_idx, padx=1, pady=1)
                    self.day_buttons.append(btn)

    def prev_month(self):
        self.month -= 1
        if self.month < 1:
            self.month = 12
            self.year -= 1
        self.update_calendar()

    def next_month(self):
        self.month += 1
        if self.month > 12:
            self.month = 1
            self.year += 1
        self.update_calendar()

    def select_date(self, day):
        # 組合日期字串並寫入目標變數
        selected_date = f"{self.year}-{self.month:02d}-{day:02d}"
        self.target_var.set(selected_date)
        self.destroy()



# ═══════════════════════════════════════════════════════
# 獨立執行測試
# ═══════════════════════════════════════════════════════
if __name__ == "__main__":
    cn_module = langtrans()
    
    # 顯示可用的 STATION
    print(f"\n可用 STATION: {cn_module.get_available_stations()}")
    sssa = "BCM-S1"
    print(f"\n可用 STATION: {cn_module.get_stations_list(sssa)}")
    
    # 設定 STATION 並查詢
    if cn_module.set_station("BCM-S1"):
        print(f"\n測試翻譯 (STATION=S1):")
        print(cn_module.translate("Part10001"))   # 應顯示中文
        print(cn_module.translate("Part99999"))   # 找不到回傳原文
        print(cn_module.translate("extend"))      # 內建詞彙
        print(cn_module.translate("retract"))     # 內建詞彙
    else:
        print("STATION 'S1' 不存在")
    
    # 測試不存在的 STATION
    cn_module.set_station("INVALID_STATION")
    
    print(f"\n日誌檔位置: {cn_module.log_file}")
    """獨立模式啟動器"""
    root = tk.Tk()
    root.title("測試翻譯")
    root.geometry("950x600")
    root.minsize(600, 400)
    
    # 設置主題
    style = ttk.Style()
    style.theme_use('clam')
    app = EN2CN_UI(root)
    app.pack(fill="both", expand=True, padx=10, pady=10)
    
    root.mainloop()