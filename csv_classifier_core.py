import os
import glob
import shutil
import pandas as pd
from datetime import datetime, timedelta
import tempfile
import re
from pathlib import Path
from collections import defaultdict
from filter_v2 import LimitCalculator
from utils import app_state, ConfigManager, get_system_time
class CSVClassifierCore:
    def __init__(self, step_dir):
        """
        初始化核心邏輯
        :param step_dir: 監控的資料根目錄
        """
        self.step_dir = step_dir

    def log(self, message):
        print(f"[CSV Classifier] {message}")

    def _get_ct_event_base_path(self):
        """共用邏輯：取得 CT_EVENT 的基礎路徑並返回 Path 物件"""
        return Path(os.path.join(self.step_dir, "COMPONENT", "CT_EVENT"))

    def _sanitize_name(self, name):
        """共用邏輯：過濾不合法的檔名/資料夾字元"""
        return "".join(c if c.isalnum() or c in "_-" else "_" for c in str(name))

    def remove_noise_actions(self):
        """當CT同時存在多個ACTION要刪除雜訊(小的檔案)"""
        base = self._get_ct_event_base_path()
        if not base.is_dir():
            return

        for module in sorted(d for d in base.iterdir() if d.is_dir()):
            groups = defaultdict(list)
            for f in module.glob("CT*.csv"):
                ct_prefix = f.name.split('_')[0]
                groups[ct_prefix].append((f, f.stat().st_size))
            
            for ct_prefix, items in groups.items():
                if len(items) < 2:
                    continue
                
                # 按大小排序，最大在最後
                sorted_items = sorted(items, key=lambda x: x[1])
                max_size = sorted_items[-1][1]
                
                # 刪除其他較小的檔案
                for small_f, _ in sorted_items[:-1]:
                    if max_size == 0:
                        continue
                    small_f.unlink()
                    self.log(f'非常態動作進行刪除: {small_f}')

    def build_action_json(self):
        """處理並建立 Action JSON 邏輯"""
        base = self._get_ct_event_base_path()
        if not base.is_dir():
            return

        stepct_limit = LimitCalculator()
        for dirpath in sorted(d for d in base.iterdir() if d.is_dir()):
            module = dirpath.name
            for f in dirpath.glob("CT*.csv"):
                if os.path.getsize(f) == 0:
                    self.log(f"警告: 檔案 {f} 為空，跳過處理")
                    continue
                
                action = f.name[:-4]
                merged_df = pd.read_csv(f)
                df_sorted = merged_df.set_index("timestamp").sort_index()
                ms2000 = df_sorted.iloc[-2000:]['ms'].to_numpy()
                stepct_limit.process(module, action, ms2000)

    def extract_date_from_path(self, path):
        """從檔案路徑中提取日期"""
        folder_match = re.search(r'\\(\d{8})\\', path)
        if folder_match:
            return folder_match.group(1)
        file_match = re.search(r'_(\d{8,12})', path)
        if file_match:
            return file_match.group(1)[:8]
        return None

    def get_files(self, target_datetime=None):
        """獲取STEPCT檔案"""
        base_path = Path(self.step_dir) / "STEPCT"
        if target_datetime:
            date_str, hour_str = target_datetime
            pattern = str(base_path / date_str / f"*{date_str}{hour_str}*.csv")
            return glob.glob(pattern)
        
        recent_dates = [(get_system_time() - timedelta(days=i)).strftime("%Y%m%d") for i in range(5)]
        allct_files = []
        for date_str in recent_dates:
            date_path = base_path / date_str
            if date_path.exists():
                pattern = str(date_path / f"*{date_str}*.csv")
                allct_files.extend(glob.glob(pattern))
        return allct_files

    def find_columns(self, df, prefix):
        """尋找符合前綴的欄位"""
        pattern = re.compile(f"^{re.escape(prefix)}.*$", re.IGNORECASE)
        matches = [col for col in df.columns if pattern.match(col)]
        return matches[0] if matches else None

    def transform_action_data(self, group):
        """處理 group 數據，調整欄位格式"""
        df = group.copy()
        df.columns = [c.upper() for c in df.columns]
        
        start_time_col = next((col for col in df.columns if "開始時間" in col or "开始时间" in col), None)
        if start_time_col is None:
            raise ValueError("找不到開始時間欄位")
        
        actual_col = self.find_columns(df, "ACTUAL")
        target_col = self.find_columns(df, "TARGET")
        
        if actual_col is None or target_col is None:
            raise ValueError("找不到 Actual 或 Target 欄位")
        
        result = pd.DataFrame()
        result["timestamp"] = pd.to_datetime(df[start_time_col]).astype('int64') // 10**6
        result["count"] = 0
        result["ms"] = pd.to_numeric(df[actual_col], errors='coerce')
        return result

    def process_and_classify_csv(self, filepath, target_datetime=None):
        """分類單一CSV檔案，數據持續迭加"""
        temp_dir = temp_file = None
        try:
            temp_dir = tempfile.mkdtemp(prefix="csv_classify_")
            temp_file = os.path.join(temp_dir, os.path.basename(filepath))
            shutil.copy2(filepath, temp_file)
            
            required_cols = ['动作', '模块', '开始时间', 'Actual', 'Target']
            header_df = pd.read_csv(temp_file, nrows=0)
            available_cols = list(header_df.columns)
            
            usecols, col_mapping = [], {}
            for req in required_cols:
                matched = next((col for col in available_cols if req.lower() in col.lower() or col.lower() in req.lower()), None)
                if matched:
                    usecols.append(matched)
                    col_mapping[matched] = req
            
            if len(usecols) < 2:
                return False
            
            for chunk in pd.read_csv(temp_file, usecols=usecols, chunksize=10000):
                chunk = chunk.rename(columns=col_mapping)
                if "动作" not in chunk.columns or "模块" not in chunk.columns:
                    continue
                
                for (module, action), group in chunk.groupby(["模块", "动作"]):
                    safe_module = self._sanitize_name(module)
                    safe_action = self._sanitize_name(action)
                    
                    ct_event_dir = os.path.join(self.step_dir, "COMPONENT", "CT_EVENT", safe_module)
                    os.makedirs(ct_event_dir, exist_ok=True)
                    ct_event_file = os.path.join(ct_event_dir, f"{safe_action}.csv")
                    
                    if len(group) < 3:
                        continue
                    
                    try:
                        processed_group = self.transform_action_data(group)
                    except ValueError as e:
                        self.log(f"處理錯誤 [{module}/{action}]: {str(e)}")
                        continue
                    
                    # 統一 DataFrame 合併邏輯
                    if os.path.exists(ct_event_file):
                        existing_df = pd.read_csv(ct_event_file)
                        if not processed_group.empty and 'timestamp' in processed_group.columns:
                            new_ts_min, new_ts_max = processed_group['timestamp'].min(), processed_group['timestamp'].max()
                            time_mask = (existing_df['timestamp'] >= new_ts_min - 1) & (existing_df['timestamp'] <= new_ts_max + 1)
                            potential_dup = existing_df[time_mask]
                            
                            if not potential_dup.empty:
                                check_df = pd.concat([potential_dup, processed_group], ignore_index=True).drop_duplicates(subset=['timestamp', 'ms'], keep='first')
                                merged_df = pd.concat([existing_df[~time_mask], check_df], ignore_index=True)
                            else:
                                merged_df = pd.concat([existing_df, processed_group], ignore_index=True)
                        else:
                            merged_df = pd.concat([existing_df, processed_group], ignore_index=True)
                        
                        # 排序並限制筆數
                        merged_df = merged_df.sort_values(by="timestamp", ascending=False).head(30000).reset_index(drop=True)
                        merged_df.to_csv(ct_event_file, index=False)
                    else:
                        processed_group.to_csv(ct_event_file, index=False)
                        
            return True
            
        except Exception as e:
            self.log(f"錯誤處理 {os.path.basename(filepath)}: {str(e)}")
            return False
        finally:
            if temp_file and os.path.exists(temp_file):
                try: os.remove(temp_file)
                except: pass
            if temp_dir and os.path.exists(temp_dir):
                try: shutil.rmtree(temp_dir)
                except: pass

    def process_files(self, target_datetime=None):
        """處理檔案並分類"""
        files = self.get_files(target_datetime)
        if not files:
            self.log("該時段無檔案可處理。")
            return

        for filepath in files:
            self.log(f"處理: {os.path.basename(filepath)}")
            self.process_and_classify_csv(filepath, target_datetime)