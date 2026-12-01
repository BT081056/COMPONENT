import os
import glob
import csv
import re
from datetime import datetime
import pandas as pd
class ExceptionLogger:
    """僅記錄異常事件的輕量日誌器"""
    
    def __init__(self):
        self._enabled = False
        self.log_file = None
    
    def init(self, base_path: str = None) -> bool:
        """初始化日誌系統，建立異常記錄檔"""
        try:
            # 取得執行目錄
            if base_path:
                current_dir = base_path
            else:
                try:
                    from utils import app_state
                    current_dir = app_state.exe_dir
                except ImportError:
                    current_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
            
            log_dir = os.path.join(current_dir, "logs")
            self.log_file = os.path.join(log_dir, "DPOACC_log.csv")
            
            os.makedirs(log_dir, exist_ok=True)
            
            # 建立標題（若檔案不存在）
            if not os.path.exists(self.log_file):
                with open(self.log_file, 'w', newline='', encoding='utf-8-sig') as f:
                    csv.writer(f).writerow(['timestamp', 'message'])
            
            self._enabled = True
            return True
                
        except Exception:
            self._enabled = False
            return False
    
    def log(self, message: str = "") -> None:

        if not self._enabled:
            return
            
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            with open(self.log_file, 'a', newline='', encoding='utf-8-sig') as f:
                csv.writer(f).writerow([timestamp, message])
                
        except Exception:
            pass  # 日誌失敗不阻斷主流程


# 全域日誌實例
_log = ExceptionLogger()

def init_log(base_path: str = None) -> bool:
    """外部初始化入口"""
    return _log.init(base_path)


def update_pm_history(base_path):
    """檢查 WipNozzleDateTime.txt 是否有更新，若有則記錄到 PM_His.csv"""
    maint_file = os.path.join(base_path, "Maintenance", "WipNozzleDateTime.txt")
    pm_his_file = os.path.join(base_path, "COMPONENT", "DPO_Analytics", "PM_His.csv")
    
    output_dir = os.path.dirname(pm_his_file)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    
    if not os.path.exists(maint_file):
        return
        
    with open(maint_file, 'r', encoding='utf-8') as f:
        current_dt_str = f.read().strip()
        
    if not current_dt_str:
        return
        
    last_recorded_dt = None
    
    if os.path.exists(pm_his_file):
        with open(pm_his_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            rows = list(reader)
            if len(rows) > 1:
                last_recorded_dt = rows[-1][1] 
                
    if current_dt_str != last_recorded_dt:
        write_header = not os.path.exists(pm_his_file)
        
        with open(pm_his_file, 'a', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            if write_header:
                writer.writerow(["Record_Timestamp", "WipNozzleDateTime"])
                
            record_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            writer.writerow([record_time, current_dt_str])
            
        print(f"[PM紀錄更新] 偵測到保養時間變更，已記錄至 PM_His.csv -> {current_dt_str}")

def parse_time(time_str):
    """解析時間格式 [HH:MM:SS]"""
    match = re.search(r'\[(\d{2})\s*[:：]\s*(\d{2})\s*[:：]\s*(\d{2})\]', time_str)
    if match:
        return f"{match.group(1)}:{match.group(2)}:{match.group(3)}"
    return None

def load_existing_csv(output_file):
    """讀取舊 CSV，回傳 [(datetime, content, type, stop_time_str, start_time_str, diff), ...]"""
    existing = []
    if not os.path.exists(output_file):
        return existing
    
    try:
        with open(output_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.reader(f)
            next(reader, None)  # 跳過表頭
            for row in reader:
                # 跳過分隔線
                if len(row) >= 3 and row[1] == "--- 事件過程結束 ---":
                    continue
                try:
                    dt = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S")
                    # 讀取 6 個欄位，不足則補空值
                    content = row[1] if len(row) > 1 else ""
                    etype = row[2] if len(row) > 2 else ""
                    stop_time = row[3] if len(row) > 3 else ""
                    start_time = row[4] if len(row) > 4 else ""
                    diff = row[5] if len(row) > 5 else ""
                    existing.append((dt, content, etype, stop_time, start_time, diff))
                except (ValueError, IndexError):
                    pass
    except Exception as e:
        print(f"警告：讀取舊文件失敗：{e}")
    return existing


def get_makerdt(input_time_str, df):
    """
    查找輸入時間前後最接近的數據點，並計算與上方時間點的差值。
    
    返回:
        tuple: (stop_time_str, start_time_str, diff_seconds)
            - stop_time_str: 停機前生產時間 (字串) 或 ""
            - start_time_str: 停機後生產時間 (字串) 或 ""
            - diff_seconds: 與 Upper 時間點的差值 (秒, float) 或 0
    """
    
    target = pd.to_datetime(input_time_str)
    
    lower_candidates = df[df['TIME'] < target]
    upper_candidates = df[df['TIME'] > target]

    stop_time_str = ""
    start_time_str = ""
    diff_seconds = 0

    if not lower_candidates.empty:
        stop_row = lower_candidates.iloc[-1]
        stop_time_str = stop_row['TIME'].strftime('%Y-%m-%d %H:%M:%S') if pd.notna(stop_row['TIME']) else ""

    if not upper_candidates.empty:
        start_row = upper_candidates.iloc[0]
        start_time_str = start_row['TIME'].strftime('%Y-%m-%d %H:%M:%S') if pd.notna(start_row['TIME']) else ""
        diff_seconds = (start_row['TIME'] - target).total_seconds()

    return stop_time_str, start_time_str, diff_seconds

def get_interval_count(current_stop_dt, prev_stop_dt, df):
    """
    計算兩次停機之間的生產數據筆數。
    
    參數:
        current_stop_dt: 本次停機時間 (datetime)
        prev_stop_dt: 上次停機時間 (datetime or None)
        df: 生產數據 DataFrame
    
    返回:
        int: (prev_stop_dt, current_stop_dt] 區間內的生產筆數
             若無前次停機，則返回 0
    """
    if prev_stop_dt is None:
        return 0
    
    # 區間: (上次停止, 本次停止]
    mask = (df['TIME'] > current_stop_dt) & (df['TIME'] <= prev_stop_dt)
    return len(df[mask])


def process_daily_data(base_dir, date_str):
    mk_input = os.path.join(base_dir, "STEP", "STEP"+date_str+".txt")
    input_files = glob.glob(mk_input)
    for input_file in input_files:
        process(input_file, base_dir)
    
    
import os
import pandas as pd
from datetime import datetime

def process(input_file, base_path):
    folder = os.path.dirname(input_file)
    batch_name = os.path.basename(input_file)
    update_pm_history(base_path)
    date_str = batch_name[4:12]
    
    date_obj = datetime.strptime(date_str, "%Y%m%d")
    new_filename = f"{date_obj.strftime('%Y-%m-%d')}_DPO.csv"
    output_file = os.path.join(base_path, "COMPONENT", "DPO_Analytics", "Merged_Data", f"{date_str}_Analysis.csv")
    
    output_dir = os.path.dirname(output_file)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    
    product_folder = folder.replace('STEP', 'PRODUCT')
    product_path = os.path.join(product_folder, date_str, new_filename)
    
    if not os.path.exists(product_path):
        print(f"錯誤：找不到生產文件 {product_path}")
        return
    
    # 1. 讀取並處理 Product 數據
    Product_df = pd.read_csv(product_path)
    Product_df['TIME'] = Product_df['TIME'].astype(str).str.replace(r':\d{3}$', '', regex=True)
    Product_df['TIME'] = pd.to_datetime(Product_df['TIME'], format='%Y-%m-%d %H:%M:%S', errors='coerce')
    Product_df = Product_df.dropna(subset=['TIME']).sort_values(by='TIME').reset_index(drop=True)

    # 2. 讀取原始日誌行
    with open(input_file, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]

    KEY_STOP = "整机停止"
    KEY_EXIT = "设备退出闪喷模式"
    
    # 3. 匹配 Stop/Exit 事件對
    stop_indices = [i for i, line in enumerate(lines) if KEY_STOP in line]
    pairs = []
    
    for stop_idx in stop_indices:
        stop_time = parse_time(lines[stop_idx])
        if not stop_time:
            continue
            
        # 搜尋後20行內的 Exit
        for j in range(stop_idx + 1, min(stop_idx + 21, len(lines))):
            if KEY_EXIT in lines[j]:
                exit_time = parse_time(lines[j])
                if exit_time and exit_time >= stop_time:
                    pairs.append((stop_idx, j))
                    break

    if not pairs:
        return

    # 4. 構建最終數據列表 (只保留 Exit 事件及其計算結果)
    final_rows = []
    current_stop_dt = None

    for stop_idx, exit_idx in pairs:
        # 遍歷該事件對內的每一行，但我們只關心 Exit 行的最終計算
        # 為了保持邏輯一致，我們依然遍歷以獲取正確的 stop_time/start_time，但只記錄 Exit 行
        for i in range(stop_idx, exit_idx + 1):
            line_time = parse_time(lines[i])
            if not line_time:
                continue
                
            dt = datetime.strptime(f"{date_str} {line_time}", "%Y%m%d %H:%M:%S")
            event_type = "Context"
            stop_t, start_t, diff = "", "", 0
            
            if i == stop_idx:
                event_type = KEY_STOP
            elif i == exit_idx:
                event_type = KEY_EXIT
                stop_t, start_t, diff = get_makerdt(dt, Product_df)
                
                # 計算 Product_Count (原始邏輯：在 Exit 行計算)
                count = 0
                if current_stop_dt is None:
                    current_stop_dt = stop_t
                else:
                    count = get_interval_count(current_stop_dt, stop_t, Product_df)
                    current_stop_dt = stop_t
                
                # 格式化 diff
                diff_str = f"{diff:.0f}" if isinstance(diff, (int, float)) else str(diff)
                
                # 只收集 Exit 事件 (對應原始代碼 final_rows 的邏輯)
                final_rows.append({
                    'datetime': dt,
                    'Content': lines[i].strip(),
                    'Type': event_type,
                    '停機前': stop_t,
                    '停機後': start_t,
                    'Cleaning_Time_Sec': diff_str,
                    'Product_Count_After': count
                })

    if not final_rows:
        return

    # 5. 去重與排序 (使用 Pandas)
    df_out = pd.DataFrame(final_rows)
    
    # 去重鍵：datetime_str, content, type
    df_out['dt_str'] = df_out['datetime'].dt.strftime('%Y-%m-%d %H:%M:%S')
    df_out = df_out.drop_duplicates(subset=['dt_str', 'Content', 'Type'], keep='first')
    
    # 按時間排序
    df_out = df_out.sort_values('datetime').reset_index(drop=True)

    
    # 準備輸出欄位
    output_df = df_out[['datetime', 'Content', 'Type', '停機前', '停機後', 'Cleaning_Time_Sec', 'Product_Count_After']].copy()
    output_df['datetime'] = output_df['datetime'].dt.strftime('%Y-%m-%d %H:%M:%S')
    output_df['Product_Count_After'] = output_df['Product_Count_After'].fillna(0).astype(int)
    output_df = output_df.drop_duplicates(subset=['datetime'], keep='first')
    output_df.to_csv(output_file, mode='a', index=False,encoding='utf-8-sig')

    return True



def AnalyzeApp(base_path, target_days):
    """主控制流程"""
    product_dir = os.path.join(base_path, "PRODUCT")
    maint_dir = os.path.join(base_path, "Maintenance")
    
    if not os.path.exists(base_path):
        _log.log(f"[錯誤] 找不到主路徑: {base_path}")
        return
    if not os.path.exists(product_dir) or not os.path.exists(maint_dir):
        _log.log("[錯誤] 找不到 PROUDCT 或 Maintenance 來源資料夾。")
        return
        
    analytics_dir = os.path.join(base_path, "COMPONENT", "DPO_Analytics")
    merged_data_dir = os.path.join(analytics_dir, "Merged_Data")
    os.makedirs(merged_data_dir, exist_ok=True)
    
    update_pm_history(base_path)
    
    folder_names = [d for d in os.listdir(product_dir) 
                    if os.path.isdir(os.path.join(product_dir, d)) and d.isdigit() and len(d) == 8]
    
    folder_names.sort(reverse=True)
    
    processed_count = 0
    print(f"環境準備完畢。開始執行分析... 目標收集天數: {target_days} 天")
    
    for date_str in folder_names:
        if processed_count >= target_days:
            break 
            
        #success = process_daily_data(base_path, date_str, merged_data_dir)
        success = process_daily_data(base_path, date_str)
        
        if success:
            processed_count += 1
            print(f"[成功] {date_str} - 分析完成 ({processed_count}/{target_days})")
        else:
            pass
            
    print("-" * 30)
    print(f"執行完畢。共成功匯出 {processed_count} 天的分析結果至:\n{merged_data_dir}")

if __name__ == "__main__":
    Path = r"D:\FX\data\DPO\BZ"
    AnalyzeApp(Path, 10)