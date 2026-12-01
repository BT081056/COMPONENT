import os
import glob
import json
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import shutil
import re
from utils import app_state, ConfigManager, get_system_time

class EVENTProcessor:
    def __init__(self):
        self.base_path = ""
        self.app_config = {}
        self.log_callback = print
        self.self_test_config = {
        'enabled': False,
        'test_duration_minutes': 30,      # 自測執行時長
        'sample_interval_ms': 100,        # 取樣間隔
        'stability_check_window': 50,     # 穩定性檢查視窗
        'pass_criteria': {
            'max_cv': 0.05,               # 最大變異係數
            'max_std': 10.0,              # 最大標準差
            'min_samples': 100            # 最少有效樣本數
        }
    }
    def set_logger(self, callback):
        if callable(callback):
            self.log_callback = callback
    def log(self, message):
        self.log_callback(message)
        
    def set_app_config(self, config):
        """接收前端傳來的設定，包含 baseline_reset_time 等"""
        self.app_config = config
        
    def set_base_path(self, path):
        self.base_path = path

    def _manage_baseline(self, raw_df, part_id, action_type, window_size=30, std_threshold=3.0):
        """
        管理該模組的基礎數據，並鎖定健康基準。
        加入「穩態偵測」功能：開機大甩轎的數據將被自動剔除，直到連續數據的標準差 < 3 才開始計算。
        """
        #reset_time_str = self.app_config.get("baseline_reset_time", "")
        # 1. 先取得個別模組的重置時間
        module_key = f"{part_id}_{action_type}"
        module_reset_times = self.app_config.get("module_reset_times", {})
        module_specific_reset = module_reset_times.get(module_key, "")

        # 2. 如果個別模組有重置時間，優先使用；否則使用全域重置時間
        reset_time_str = module_specific_reset if module_specific_reset else self.app_config.get("baseline_reset_time", "")
        
        
        baseline_dir = os.path.join(self.base_path, "COMPONENT", "BASELINE")
        os.makedirs(baseline_dir, exist_ok=True)
        baseline_file = os.path.join(baseline_dir, f"{part_id}_{action_type}.json")
        baseline_data = {"reset_time": reset_time_str, "count": 0, "mean": 0.0, "std": 0.0, "locked": False}
        
        # 1. 讀取現有 Baseline 狀態
        if os.path.exists(baseline_file):
            try:
                with open(baseline_file, 'r', encoding='utf-8') as f:
                    saved_data = json.load(f)
                    if saved_data.get("reset_time") == reset_time_str:
                        baseline_data = saved_data
            except: pass

        # 2. 根據重置時間過濾原始數據
        if reset_time_str:
            try: 
                valid_df = raw_df[raw_df['timestamp'] >= pd.to_datetime(reset_time_str)].copy()
            except: 
                valid_df = raw_df.copy()
        else:
            valid_df = raw_df.copy()
        
        if valid_df.empty:
            return baseline_data

        # 3. 若已經集滿 500 筆且鎖定，直接回傳數據 (此時的 valid_df 全部都是穩態放行的)
        if baseline_data["locked"]:
            return baseline_data  

        # ==========================================
        # 4. 尚未鎖定，進行數據累積與「穩態偵測」
        # ==========================================
        # 累積未滿 base_data_size 筆時，將新數據暫存在 raw csv 內
        raw_acc_file = os.path.join(baseline_dir, f"{part_id}_{action_type}_raw.csv")
        old_raw = pd.DataFrame()
        if os.path.exists(raw_acc_file):
            try: old_raw = pd.read_csv(raw_acc_file)
            except: pass
            
        combined = pd.concat([old_raw, valid_df[['timestamp', 'ms']]])
        combined['timestamp'] = pd.to_datetime(combined['timestamp'], errors='coerce')
        combined = combined.drop_duplicates('timestamp').sort_values('timestamp').reset_index(drop=True)
        base_data_size = 500

        # --- 核心：穩態偵測與剔除 ---
        if len(combined) >= window_size:
            # 計算滾動標準差
            rolling_std = combined['ms'].rolling(window=window_size).std()
            stable_mask = rolling_std < std_threshold
            
            if stable_mask.any():
                # 找到第一個達到穩態 (連續 30 筆 std < 3) 的區間
                first_stable_end = stable_mask.idxmax()
                first_stable_start = first_stable_end - window_size + 1
                
                # 【剔除不穩定數據】裁切掉前面大甩轎的數據
                combined = combined.iloc[first_stable_start:].reset_index(drop=True)
                
                # 同步剔除 valid_df 中的不穩定數據，確保回傳給外部做判斷的都是乾淨數據
                stable_start_time = combined['timestamp'].iloc[0]
                valid_df = valid_df[valid_df['timestamp'] >= stable_start_time].reset_index(drop=True)
            else:
                # 累積了數據，但全部都在劇烈震盪，尚未穩定
                valid_df = pd.DataFrame(columns=raw_df.columns) # 外部不應該拿這些數據去判斷異常，所以回傳空 df
                # 防止一直不穩定導致 CSV 無限膨脹，最高只保留近 1000 筆等待收斂
                if len(combined) > 1000:
                    combined = combined.tail(1000).reset_index(drop=True)
        else:
            # 數據筆數還不足以做滾動視窗計算，全部攔截
            valid_df = pd.DataFrame(columns=raw_df.columns)

        # ==========================================
        # 5. 判斷是否滿足鎖定條件 (穩態數據達到 500 筆)
        # ==========================================
        if len(combined) >= base_data_size:
            # 取最前面的 500 筆「純穩態」數據作為標準
            final_baseline = combined.head(base_data_size)
            
            mean_val = float(final_baseline['ms'].mean())
            calc_std = float(final_baseline['ms'].std())
            median_val = float(final_baseline['ms'].median())
            
            if pd.isna(calc_std): calc_std = 0.0
            if pd.isna(mean_val) or mean_val == 0: mean_val = 0.001
            
            # 計算 CV (變異係數)
            cv_val = calc_std / mean_val if mean_val != 0 else 0
            
            # 判斷 CV 值
            if cv_val < 0.05:
                # 5-1. CV < 5%: 採用 平均值 ± 3倍標準差，標準差小於 5 則保底為 5
                final_std = max(7, calc_std)
                lower_limit = max(0.0, mean_val - 3 * final_std)
                upper_limit = mean_val + 3 * final_std
            else:
                # 5-2. CV >= 5%: 採用 中位數 ± 2.5倍IQR
                q1 = float(final_baseline['ms'].quantile(0.2))
                q3 = float(final_baseline['ms'].quantile(0.8))
                iqr = q3 - q1
                lower_limit = max(0.0, median_val - 2.5 * iqr)
                upper_limit = median_val + 2.5 * iqr
                final_std = calc_std # 紀錄真實標準差
            
            # 將上下限與狀態寫入 JSON
            baseline_data["mean"] = mean_val
            baseline_data["std"] = final_std
            baseline_data["lower"] = lower_limit
            baseline_data["upper"] = upper_limit
            baseline_data["cv"] = cv_val
            baseline_data["count"] = base_data_size
            baseline_data["locked"] = True
            
            with open(baseline_file, 'w', encoding='utf-8') as f:
                json.dump(baseline_data, f, indent=4)
            if os.path.exists(raw_acc_file): os.remove(raw_acc_file)
            self.log(f"[{part_id}_{action_type}] 基準鎖定！均值: {mean_val:.2f}, CV: {cv_val:.2%}, 標準差: {baseline_data['std']:.2f}")

        else:
            # 穩態數據還沒集滿 500 筆，先存檔繼續等
            baseline_data["count"] = len(combined)
            combined.to_csv(raw_acc_file, index=False)
            with open(baseline_file, 'w', encoding='utf-8') as f:
                json.dump(baseline_data, f, indent=4)

        return baseline_data

    def delete_old_event_folders(self):
        event_path = os.path.join(self.base_path, "COMPONENT", "CYLINDER")
        if not os.path.exists(event_path): return
        cutoff_time = datetime.now() - timedelta(hours=25)
        pattern = re.compile(r'^\d{8}$')
        for folder_name in os.listdir(event_path):
            folder_path = os.path.join(event_path, folder_name)
            if not os.path.isdir(folder_path) or not pattern.match(folder_name): continue
            try:
                stat = os.stat(folder_path)
                create_time = datetime.fromtimestamp(stat.st_ctime)
                if create_time < cutoff_time: shutil.rmtree(folder_path)
            except: pass

    def _get_all_files(self, date_filter=None):
        try:
            now = get_system_time()
            dates = [(now - timedelta(days=i)).strftime("%Y%m%d") for i in range(7)]
            event_dir = os.path.join(self.base_path, "COMPONENT", "CYLINDER")
            subdirs = [d for d in os.listdir(event_dir) if os.path.isdir(os.path.join(event_dir, d))]
            
            all_files = []
            valid_suffixes = ("_retract.csv", "_extend.csv", "_伸出.csv", "_縮回.csv")
            date_set = set(dates)  # O(1) 查找
            
            for subdir in subdirs:
                subdir_path = os.path.join(event_dir, subdir)
                # 仅列出该子目录下的文件（避免递归，假设文件不在更深层）
                try:
                    files = os.listdir(subdir_path)
                except OSError:
                    continue
                for fname in files:
                    # 检查后缀
                    if not any(fname.endswith(suf) for suf in valid_suffixes):
                        continue
                    # 提取日期部分（假设文件名中包含日期，需根据实际命名调整）
                    # 例如: "xxx_20261107_retract.csv" → 需解析日期
                    # 若日期在路径中（如 subdir 是日期），则直接判断 subdir
                    # 此处假设日期在子目录名中（需根据你的实际结构调整）
                    if subdir in date_set:
                        full_path = os.path.join(subdir_path, fname)
                        all_files.append(full_path)

            # 3. 清理旧文件夹（确保在返回前执行）
            self.delete_old_event_folders()

            return sorted(set(all_files))  # set 保留以防万一

        except (OSError, ValueError) as e:
            # 记录日志或重新抛出，避免静默失败
            import logging
            logging.exception("Error in get_event_files")
            return []
    
    def _get_today_files(self):
        try:
            today = get_system_time().strftime("%Y%m%d")
            suffixes = ("_retract.csv", "_extend.csv", "_伸出.csv", "_縮回.csv")
            all_files = []
            for suffix in suffixes:
                pattern = os.path.join(self.base_path, "COMPONENT", "CYLINDER", "*", today, f"*{suffix}")
                all_files.extend(glob.glob(pattern))
            # 兼容檔名直接為 YYYYMMDD.csv 或一般 csv 的結構
            if not all_files:
                fallback_pattern = os.path.join(self.base_path, "COMPONENT", "CYLINDER", "*", today, "*.csv")
                all_files.extend(glob.glob(fallback_pattern))
                
            return sorted(set(all_files))
        except Exception as e:
            self.log(f"取得今日檔案失敗: {e}")
            return []
    
    def _get_cleaned_path(self, part_id, action_type):
        return os.path.join(self.base_path, "COMPONENT", "CLEAN_EVENT", part_id, f"{part_id}_{action_type}.csv")

    def _get_error_path(self, part_id, action_type):
        return os.path.join(self.base_path, "COMPONENT", "ERROR_EVENT", part_id, f"{part_id}_{action_type}.csv")
    
    def _convert_ts(self, ts):
       """
       時間戳轉換為datetime
       - 13位Unix時間戳（毫秒）→ datetime
       - 字串格式 '2026-06-09 14:07:01:052' → datetime
       """
       # 處理空值
       if pd.isna(ts):
           return pd.NaT
       
       # 判斷是否為字串格式（含日期分隔符 - 或 /）
       if isinstance(ts, str) and ('-' in ts or '/' in ts):
           try:
               # 處理格式: '2026-06-09 14:07:01:052' 或 '2026-06-09 14:07:01.052'
               # 統一將冒號改為點號，方便解析毫秒
               ts_clean = ts.replace(':', '.', 2)  # 只改最後兩個冒號（時分秒的冒號）
               # 或者更精確：只改時間部分最後的冒號
               if ts.count(':') >= 3:
                   # 找到最後一個冒號替換為點
                   ts_clean = ts.rsplit(':', 1)[0] + '.' + ts.rsplit(':', 1)[1]
               
               # 嘗試多種格式解析
               for fmt in ['%Y-%m-%d %H:%M:%S.%f', '%Y/%m/%d %H:%M:%S.%f',
                          '%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M:%S']:
                   try:
                       return pd.to_datetime(ts_clean, format=fmt)
                   except ValueError:
                       continue
               
               # 若指定格式都失敗，使用pandas自動推斷
               return pd.to_datetime(ts_clean)
           except:
               return pd.NaT
       
       # 處理13位Unix時間戳（毫秒級）
       try:
           return pd.to_datetime(float(ts) / 1000, unit='s')
       except (ValueError, TypeError):
           return pd.NaT
    
    def _fmt_ts(self, dt):
        try: return dt.strftime("%Y-%m-%d %H:%M:%S") if pd.notna(dt) else ""
        except: return ""
    
    def _round5(self, v, n=5):
        try: return round(float(v), n) if pd.notna(v) else 0
        except: return 0.0

    def _calc_hourly(self, df, baseline_info):
        try:
            df = df[df['ms'] >= 10].copy()
            if len(df) == 0: return None
            try:
                df['hour'] = df['timestamp'].dt.floor('h')
            except:
                df['hour'] = df['timestamp'].dt.floor('H')
            stats = []
            
            for h, g in df.groupby('hour'):
                if len(g) < 3: continue
                
                if baseline_info.get('locked'):
                    # [修正] 兼容舊版 JSON
                    default_lower = baseline_info.get('mean', 0) - 3 * baseline_info.get('std', 0)
                    default_upper = baseline_info.get('mean', 0) + 3 * baseline_info.get('std', 0)
                    
                    lower = baseline_info.get('lower', default_lower)
                    upper = baseline_info.get('upper', default_upper)
                else:
                    mean_val = g['ms'].mean()
                    std_val = g['ms'].std()
                    
                    # [修正] 避免小樣本導致的 NaN 崩潰
                    if pd.isna(std_val): std_val = 0.0
                    cv_val = std_val / mean_val if mean_val != 0 and not pd.isna(mean_val) else 0
                    
                    if cv_val < 0.05:
                        std_val = max(5.0, std_val)
                        lower = mean_val - 3 * std_val
                        upper = mean_val + 3 * std_val
                    else:
                        q1, q3 = g['ms'].quantile(0.25), g['ms'].quantile(0.75)
                        lower = g['ms'].median() - 2.5 * (q3 - q1)
                        upper = g['ms'].median() + 2.5 * (q3 - q1)
                
                outside_count = len(g[(g['ms'] < lower) | (g['ms'] > upper)])
                anomaly_ratio = outside_count / len(g) if len(g) > 0 else 0.0
                out_ratio = 1 - anomaly_ratio
                
                stats.append({
                    'timestamp': self._fmt_ts(g['timestamp'].min()), 'count': len(g),
                    'Max': g['ms'].max(), 'Min': g['ms'].min(),
                    'Median': self._round5(g['ms'].median()), 'Std': self._round5(g['ms'].std()),
                    'IQR': self._round5(g['ms'].quantile(0.90) - g['ms'].quantile(0.10)),
                    'Outlimit_Ratio': self._round5(out_ratio, 2)
                })
            return pd.DataFrame(stats)
        except: return None
    
    def _load_clean(self, path):
        try:
            df = pd.read_csv(path, skiprows=[1])
            col_map = {}
            for col in df.columns:
                c_lower = str(col).strip().lower()
                # 時間相關欄位別名
                if c_lower in ['time', 'timestamp', 'datetime', 'date_time']:
                    col_map[col] = 'timestamp'
                # 數值/耗時相關欄位別名 (支援 ms, value, time(ms) 等)
                elif c_lower in ['ms', 'value', 'time(ms)', 'val', 'duration']:
                    col_map[col] = 'ms'

            # 批次重新命名
            df.rename(columns=col_map, inplace=True)

            # 2. 檢查必要欄位是否存在
            if 'timestamp' not in df.columns or 'ms' not in df.columns: 
                return pd.DataFrame()
            
            df = df[['timestamp', 'ms']]
            
            df['timestamp'] = df['timestamp'].apply(self._convert_ts)
            df['ms'] = pd.to_numeric(df['ms'], errors='coerce')
            
            # 物理雜訊過濾數據
            min_ms = float(self.app_config.get("min_valid_ms", 10.0))
            df = df[df['ms'] >= min_ms]
            
            if df.empty:
                return pd.DataFrame()
            df_final = df[df['timestamp'].notna()].copy()
            if df_final.empty:
                return pd.DataFrame()
            return df_final
        except Exception as e:
            return pd.DataFrame()
        
    def _parse_path(self, file_path):
        parts = file_path.split(os.sep)
        try:
            for i, p in enumerate(parts):
                if p.startswith("Part") and i + 2 < len(parts):
                    return {'part_id': p, 'action_type': parts[i + 2].replace(f"{p}_", "").replace(".csv", "")}
                else:
                    part_id = parts[-3]
                    filename = parts[-1]
                    action_type = filename.replace("extend.csv", "伸出").replace("retract.csv", "縮回")
                    action_type = action_type.split("_")[-1]
                    return {'part_id': part_id, 'action_type': action_type}
        except Exception as e:
            print('_parse_path', e)
            return None
    def _save_result(self, df, part_id, action_type):
        try:
            out_path = self._get_cleaned_path(part_id, action_type)
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            if os.path.exists(out_path):
                # 檔案存在：追加模式，不寫入 header
                df.to_csv(out_path, mode='a', header=False, index=False)
            else:
                # 新檔案：寫入模式，包含 header
                df.to_csv(out_path, mode='w', header=True, index=False)
            return True
        except: return False

    def _save_raw_error_result(self, raw_anomalies_df, part_id, action_type):
        """將超出上下限範圍的原始 ms 數據儲存為異常清單"""
        if raw_anomalies_df.empty: return True
        try:
            out_path = self._get_error_path(part_id, action_type)
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            old_df = pd.DataFrame()
            if os.path.exists(out_path):
                try: old_df = pd.read_csv(out_path)
                except: pass
            
            combined_df = pd.concat([old_df, raw_anomalies_df], ignore_index=True)
            if 'timestamp' in combined_df.columns:
                combined_df['timestamp'] = pd.to_datetime(combined_df['timestamp'])
                combined_df = combined_df.drop_duplicates('timestamp', keep='last').sort_values('timestamp')
            
            combined_df.to_csv(out_path, index=False)
            return True
        except Exception as e:
            print(f"儲存異常原始文件失敗: {e}")
            return False
    
    def _merge_save(self, new_df, part_id, action_type):
        try:
            out_path = self._get_cleaned_path(part_id, action_type)
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            old_df = pd.DataFrame()
            if os.path.exists(out_path):
                try: old_df = pd.read_csv(out_path)
                except: pass
            
            combined_df = pd.concat([old_df, new_df], ignore_index=True)
            combined_df = combined_df.drop_duplicates('timestamp', keep='last').sort_values('timestamp')
            combined_df.to_csv(out_path, index=False)
            return True
        except: return False
    
    # ==================== 公開介面 ====================
    # ==================== 公開介面 ====================
    
    def auto_process_and_feedback(self, base_path):
        self.set_base_path(base_path)
        files = self._get_all_files()
        if not files: return {}, "未找到任何EVENT文件"
        
        part_results = {}
        for f in files:
            info = self._parse_path(f)
            if not info: continue
            key = f"{info['part_id']}_{info['action_type']}"
            if key not in part_results: part_results[key] = {'part_id': info['part_id'], 'action_type': info['action_type'], 'files': []}
            part_results[key]['files'].append(f)
        
        summary = {}
        for key, data in part_results.items():
            all_dfs = []
            all_anomalies = []  # 【優化】新增容器，用於集中收集異常數據
            self.log(f'運行: {key}')
            for f in data['files']:
                import time
                time.sleep(0.02)
                try:
                    df = self._load_clean(f)
                    if not df.empty:
                        baseline_info = self._manage_baseline(df, data['part_id'], data['action_type'])
                        
                        
                        if baseline_info.get('locked'):
                            # [修正] 兼容舊版 JSON 檔案（若無 lower/upper 則用舊版的 mean +/- 3*std 退場）
                            default_lower = baseline_info.get('mean', 0) - 3 * baseline_info.get('std', 0)
                            default_upper = baseline_info.get('mean', 0) + 3 * baseline_info.get('std', 0)
                            
                            lower = baseline_info.get('lower', default_lower)
                            upper = baseline_info.get('upper', default_upper)
                        else:
                            mean_val = df['ms'].mean()
                            std_val = df['ms'].std()
                            
                            # [修正] 避免未鎖定時數據過少導致的 NaN
                            if pd.isna(std_val): std_val = 0.0
                            cv_val = std_val / mean_val if mean_val != 0 and not pd.isna(mean_val) else 0
                            
                            if cv_val < 0.05:
                                std_val = max(5.0, std_val)
                                lower = mean_val - 3 * std_val
                                upper = mean_val + 3 * std_val
                            else:
                                median_val = df['ms'].median()
                                q1, q3 = df['ms'].quantile(0.25), df['ms'].quantile(0.75)
                                iqr = q3 - q1
                                lower = median_val - 2.5 * iqr
                                upper = median_val + 2.5 * iqr
                        
                        
                        anomalies = df[(df['ms'] < lower) | (df['ms'] > upper)].copy()
                        if not anomalies.empty:
                            anomalies['base_range'] = f"{lower:.2f} ~ {upper:.2f}"
                            # 【優化】先放進記憶體列表，不要急著寫入硬碟
                            all_anomalies.append(anomalies[['timestamp', 'ms', 'base_range']])

                        result = self._calc_hourly(df, baseline_info)
                        if result is not None and not result.empty:
                            all_dfs.append(result)
                except Exception as e:
                    print('event_process', e)
                    continue
            
            # 【優化】檔案迴圈結束後，一次性合併異常數據並寫入硬碟 (大幅節省 I/O 負擔)
            if all_anomalies:
                try:
                    combined_anomalies = pd.concat(all_anomalies, ignore_index=True)
                    self._save_raw_error_result(combined_anomalies, data['part_id'], data['action_type'])
                except: pass
            
            if all_dfs:
                try:
                    combined = pd.concat(all_dfs).drop_duplicates('timestamp', keep='last')
                    if self._save_result(combined, data['part_id'], data['action_type']):
                        summary[key] = {'records': len(combined), 'files_processed': len(data['files'])}
                except: continue
        
        return summary, f"完成，共處理 {len(summary)} 個零件類型"
    
    def one_process_and_feedback(self, base_path, part_file_name = 'None'):
        self.set_base_path(base_path)
        files = self._get_today_files()
        
        if not files:
            if '_' not in part_file_name: return None, "文件名格式錯誤", ""
            part_id, action_type = part_file_name.split('_', 1)
            cleaned_path = self._get_cleaned_path(part_id, action_type)
            if cleaned_path and os.path.exists(cleaned_path):
                try: return pd.read_csv(cleaned_path), "回傳既有結果", cleaned_path
                except: pass
            return None, "無資料", ""
        
        part_groups = {}
        for f in files:
            info = self._parse_path(f)
            if not info: continue
            key = f"{info['part_id']}_{info['action_type']}"
            if key not in part_groups: part_groups[key] = {'part_id': info['part_id'], 'action_type': info['action_type'], 'files': []}
            part_groups[key]['files'].append(f)
        
        processed_parts = {}
        for key, data in part_groups.items():
            all_results = []
            all_anomalies = [] # 【優化】新增容器
            
            for f in data['files']:
                try:
                    df = self._load_clean(f)
                    if not df.empty:
                        baseline_info = self._manage_baseline(df, data['part_id'], data['action_type'])
                        
                        if baseline_info.get('locked'):
                            # [修正] 兼容舊版 JSON 檔案（若無 lower/upper 則用舊版的 mean +/- 3*std 退場）
                            default_lower = baseline_info.get('mean', 0) - 3 * baseline_info.get('std', 0)
                            default_upper = baseline_info.get('mean', 0) + 3 * baseline_info.get('std', 0)
                            
                            lower = baseline_info.get('lower', default_lower)
                            upper = baseline_info.get('upper', default_upper)
                        else:
                            mean_val = df['ms'].mean()
                            std_val = df['ms'].std()
                            
                            # [修正] 避免未鎖定時數據過少導致的 NaN
                            if pd.isna(std_val): std_val = 0.0
                            cv_val = std_val / mean_val if mean_val != 0 and not pd.isna(mean_val) else 0
                            
                            if cv_val < 0.05:
                                std_val = max(5.0, std_val)
                                lower = mean_val - 3 * std_val
                                upper = mean_val + 3 * std_val
                            else:
                                median_val = df['ms'].median()
                                q1, q3 = df['ms'].quantile(0.25), df['ms'].quantile(0.75)
                                iqr = q3 - q1
                                lower = median_val - 2.5 * iqr
                                upper = median_val + 2.5 * iqr

                            
                        anomalies = df[(df['ms'] < lower) | (df['ms'] > upper)].copy()
                        if not anomalies.empty:
                            anomalies['base_range'] = f"{lower:.2f} ~ {upper:.2f}"
                            # 【優化】暫存異常點
                            all_anomalies.append(anomalies[['timestamp', 'ms', 'base_range']])

                        result = self._calc_hourly(df, baseline_info)
                        if result is not None and not result.empty:
                            all_results.append(result)
                except: continue
                
            # 【優化】批次寫入當天的所有異常
            if all_anomalies:
                try:
                    combined_anomalies = pd.concat(all_anomalies, ignore_index=True)
                    self._save_raw_error_result(combined_anomalies, data['part_id'], data['action_type'])
                except: pass
                
            if all_results:
                try:
                    today_combined = pd.concat(all_results).drop_duplicates('timestamp', keep='last')
                    if self._merge_save(today_combined, data['part_id'], data['action_type']):
                        processed_parts[key] = True
                except: continue
        
        if '_' not in part_file_name: return None, "文件名格式錯誤", ""
        part_id, action_type = part_file_name.split('_', 1)
        cleaned_path = self._get_cleaned_path(part_id, action_type)
        if cleaned_path and os.path.exists(cleaned_path):
            try: return pd.read_csv(cleaned_path), "回傳結果", cleaned_path
            except: pass
        return None, "無法找到結果", ""
########################################################
#######################　　自測新增　　##################
########################################################
    def configure_self_test(self, config_dict):
        """設定自測參數"""
        self.self_test_config.update(config_dict)
        
    def get_self_test_plan(self, part_id, action_type):
        """生成指定模組的自測方案"""
        return {
            'module': f"{part_id}_{action_type}",
            'config': self.self_test_config,
            'baseline_required': not self._is_baseline_locked(part_id, action_type),
            'estimated_time': self.self_test_config['test_duration_minutes']
        }

    def run_self_test(self, base_path, part_id, action_type, test_data_source=None):
        """
        執行自測並生成報告
        - test_data_source: 可傳入模擬數據或用於即時串流
        """
        self.set_base_path(base_path)
        
        # 收集自測數據（可複用現有 _load_clean 邏輯）
        test_df = self._collect_self_test_data(
            part_id, action_type, 
            duration=self.self_test_config['test_duration_minutes'],
            source=test_data_source
        )
        
        if test_df.empty:
            return None, "自測數據收集失敗"
        
        # 執行分析
        report = self._generate_self_test_report(test_df, part_id, action_type)
        
        # 儲存報告
        report_path = self._save_self_test_report(report, part_id, action_type)
        
        return report, f"自測完成，報告儲存於: {report_path}"

    def _generate_self_test_report(self, df, part_id, action_type):
        """生成結構化自測報告"""
        
        # 基礎統計（複用現有計算邏輯）
        mean_val = df['ms'].mean()
        std_val = df['ms'].std()
        cv_val = std_val / mean_val if mean_val != 0 else 0
        
        # 穩定性評估
        rolling_std = df['ms'].rolling(
            window=self.self_test_config['stability_check_window']
        ).std()
        stability_achieved = (rolling_std < self.self_test_config['pass_criteria']['max_std']).any()
        
        # 與既有基準比對
        baseline_info = self._manage_baseline(df, part_id, action_type)
        baseline_comparison = None
        if baseline_info.get('locked'):
            baseline_comparison = {
                'baseline_mean': baseline_info['mean'],
                'baseline_std': baseline_info['std'],
                'deviation_pct': abs(mean_val - baseline_info['mean']) / baseline_info['mean'] * 100 if baseline_info['mean'] != 0 else 0,
                'within_baseline': baseline_info['lower'] <= mean_val <= baseline_info['upper']
            }
        
        # 判定結果
        criteria = self.self_test_config['pass_criteria']
        passed = all([
            cv_val <= criteria['max_cv'],
            std_val <= criteria['max_std'],
            len(df) >= criteria['min_samples'],
            stability_achieved
        ])
        
        return {
            'test_info': {
                'module': f"{part_id}_{action_type}",
                'test_time': self._fmt_ts(get_system_time()),
                'duration_minutes': self.self_test_config['test_duration_minutes'],
                'total_samples': len(df)
            },
            'statistics': {
                'mean_ms': self._round5(mean_val),
                'std_ms': self._round5(std_val),
                'cv': self._round5(cv_val, 4),
                'median_ms': self._round5(df['ms'].median()),
                'min_ms': df['ms'].min(),
                'max_ms': df['ms'].max()
            },
            'stability_analysis': {
                'stability_achieved': stability_achieved,
                'first_stable_index': int(rolling_std[rolling_std < criteria['max_std']].index[0]) if stability_achieved else None
            },
            'baseline_comparison': baseline_comparison,
            'result': {
                'passed': passed,
                'grade': 'A' if passed and cv_val < 0.02 else 'B' if passed else 'C',
                'recommendation': '基準已鎖定，可投入生產' if passed and baseline_info.get('locked') 
                                else '建議重新執行基準鎖定' if passed 
                                else '穩定性不足，請檢查機構狀態'
            }
        }


    def _get_self_test_report_path(self, part_id, action_type, timestamp=None):
        ts = timestamp or get_system_time().strftime("%Y%m%d_%H%M%S")
        return os.path.join(
            self.base_path, "COMPONENT", "SELF_TEST", 
            part_id, f"{part_id}_{action_type}_{ts}.json"
        )

    def _save_self_test_report(self, report, part_id, action_type):
        path = self._get_self_test_report_path(part_id, action_type)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=4, ensure_ascii=False)
        return path

    def get_self_test_history(self, part_id, action_type, limit=10):
        """查詢歷史自測報告"""
        import glob
        pattern = os.path.join(
            self.base_path, "COMPONENT", "SELF_TEST",
            part_id, f"{part_id}_{action_type}_*.json"
        )
        files = sorted(glob.glob(pattern), reverse=True)[:limit]
        return [json.load(open(f, 'r', encoding='utf-8')) for f in files]

    def self_test_and_report(self, base_path, part_id, action_type, config=None):
        """
        公開介面：執行完整自測流程
        """
        if config:
            self.configure_self_test(config)
        
        if not self.self_test_config['enabled']:
            return None, "自測功能未啟用"
        
        report, message = self.run_self_test(base_path, part_id, action_type)
        return report, message
# ============ 測試執行區塊 ============
if __name__ == "__main__":
    #tasks = scan_waveform_tasks(base_path=r"E:\MPSF_STEP_LOG_0428")
    processor = EVENTProcessor()
    processor.auto_process_and_feedback(base_path=r"E:\BCM-S4\L4_BCM-S4_0630")
    ee
    #tasks = scan_waveform_tasks(base_path="E:\BSM_S4_LOG_0428")
    tasks = scan_waveform_tasks(base_path=r"D:\FX\data\BCM-S4\L4_BCM-S4_0630")
    tasks = scan_waveform_tasks(base_path=r"E:\BCM-S4\L4_BCM-S4_0630")
    
    
    for cfg in tasks:
        total, saved = execute_trace_analysis(cfg, is_manual=True, manual_date = f'20260630')
    ee
    for cfg in tasks:
        for day in range(14, 31):
            try:
                total, saved = execute_trace_analysis(cfg, is_manual=True, manual_date = f'202604{day:02d}')
            except:
                pass