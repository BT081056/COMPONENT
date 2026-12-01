# wave_segmenter.py — STEPCT 週期追溯模組（基於 STEPCT_Seg_TK.py）
import numpy as np
import pandas as pd
import os
import glob
import json
import pickle
from datetime import datetime
from PIL import Image, ImageDraw
from filter_v2 import LimitCalculator
from utils import app_state, get_system_time
CONFIG_FILE = os.path.join(app_state.exe_dir, "config.json")
THRESHOLD_TIME_DIFF = 0.2      # 時間差閾值
THRESHOLD_MIN_VALUE = -900     # 最小值閾值

import tempfile
import shutil
from pathlib import Path


# ============ 任務配置管理 ============

def save_task_configs(configs, config_file=CONFIG_FILE):
    """儲存任務配置到 JSON"""
    try:
        data = {}
        if os.path.exists(config_file):
            try:
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if not isinstance(data, dict):
                        data = {}
            except: pass
        data["trace_tasks"] = configs
        with open(config_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"儲存任務配置失敗: {e}")


def load_task_configs(config_file=CONFIG_FILE):
    """載入任務配置，回傳 list[dict]"""
    if not os.path.exists(config_file):
        return []
    try:
        with open(config_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, dict):
                return data.get("trace_tasks", [])
            elif isinstance(data, list):
                return data
    except Exception as e:
        print(f"載入任務配置失敗: {e}")
    return []


# ============ STEPCT 核心處理 ============
# wave_segmenter.py — 優化路徑自動搜尋版本
def find_column(columns, keywords):
    return next((c for c in columns if any(k in c for k in keywords)), None)

def extract_cycles(step_files, model):
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_files = []
        for f in step_files:
            temp_path = os.path.join(temp_dir, os.path.basename(f))
            shutil.copy2(f, temp_path)
            temp_files.append(temp_path)
        df_step = pd.concat([pd.read_csv(f) for f in temp_files], ignore_index=True)
        # 自動清理，無需 finally 區塊
    
    # 從檔名解析日期 (假設格式包含 8 位數字 YYYYMMDD)
    # 例如：STEPCT_A6上料龙门工位_2026032309.csv -> 20260323
    import re
    match = re.search(r'(\d{8})', os.path.basename(step_files[0]))
    ymd = match.group(1) if match else get_system_time().strftime("%Y%m%d")
    

    # 自動偵測欄位名
    c_act = find_column(df_step.columns, ['動', '动'])
    c_gotime = find_column(df_step.columns, ['開始時間', '开始时间'])
    c_stoptime = find_column(df_step.columns, ['結束時間', '结束时间'])
    c_ct = find_column(df_step.columns, ['ctual'])
    c_mod = find_column(df_step.columns, ['模块', '模塊'])
    df_step = df_step.sort_values(by=c_gotime).reset_index(drop=True)

        # 7.1 導入json limit
    STEPCT_limit = LimitCalculator()
    SegbyAction = STEPCT_limit.load_limits(model)
    # 分段處理（修正後：不符合項不納入）
    maker_keywords = STEPCT_limit.apply_mask_filter(SegbyAction, threshold=0.15)
    KeyWord = '|'.join(maker_keywords)
    if not c_act or not c_gotime:
        return [], ymd

    valid_indices = []
    i = 0
    n = len(df_step)

    while i < n:
       # 确认循环开始：CT1_
       if not df_step.loc[i, c_act].startswith('CT1_'):
           i += 1
           continue
       
       # 收集当前完整循环 (CT1_ 开始到下一个CT1_之前)
       cycle_indx = []
       
       while i < n:
           act_name = df_step.loc[i, c_act]
           
           # 必须是CT开头的动作
           if not act_name.startswith('CT'):
               break
               
           # 提取CT编号
           try:
               step_num = int(act_name.split('_')[0].replace('CT', ''))
           except:
               break
           
           cycle_indx.append(i)
           i += 1
           
           # 下一个动作是CT1_ 或 非CT开头，则循环结束
           if i < n:
               next_act = df_step.loc[i, c_act]
               if next_act.startswith('CT1_') or not next_act.startswith('CT'):
                   break
       # 检查该循环所有CT动作是否在SPEC内
       is_valid = True
       for j in cycle_indx:
           act_name = df_step.loc[j, c_act]
           actual_ct = df_step.loc[j, c_ct]
           
           if act_name in SegbyAction:

               spec_up = SegbyAction[act_name]['upper_limit']
               spec_lo = SegbyAction[act_name]['lower_limit']
               
               if actual_ct > spec_up or actual_ct < spec_lo:
                   is_valid = False
                   break
       #print('cycle_indx', len(SegbyAction), cycle_indx)
       # 全部合格才保留整个循环
       if is_valid and len(cycle_indx) == len(SegbyAction):
           valid_indices.extend(cycle_indx)
    df_filtered = df_step.loc[valid_indices].reset_index(drop=True)
    #df_filtered.to_csv('df_filtered.csv')
    #####檢查CT是否規範內#####檢查CT是否規範內#####檢查CT是否規範內
    
    
    
    df_filtered[c_gotime] = pd.to_datetime(df_filtered[c_gotime])
    df_filtered[c_stoptime] = pd.to_datetime(df_filtered[c_stoptime])
    KeyWord_current = []
    KeyWord_next = []
    
    for ki in range(len(maker_keywords)):
        if ki%2 == 0:
            KeyWord_current.append(maker_keywords[ki])
        else:
            KeyWord_next.append(maker_keywords[ki])
    
    markers = df_filtered[df_filtered[c_act].str.contains(KeyWord, na=False)]
    markers = markers.sort_values(by=c_gotime).reset_index(drop=True)
    cycles = []
    i = 0
    while i < len(markers) - 1:
        current_act = str(markers.iloc[i][c_act])
        next_act = str(markers.iloc[i + 1][c_act])
        if current_act in KeyWord_current and next_act in KeyWord_next:
            # 假設連續兩筆為一週期：第一筆為起始，第二筆為結束
            start_time = markers.iloc[i][c_gotime]
            end_time = markers.iloc[i + 1][c_stoptime]
            start_idx = markers.iloc[i].name
            end_idx = markers.iloc[i + 1].name
            #print(start_time, end_time, start_idx, end_idx, current_act)
            
            cycles.append((start_time, end_time, start_idx, end_idx, current_act))
        i += 1  # 兩個一組，跳兩筆
    return cycles, ymd, df_filtered


def execute_trace_analysis(cfg, is_manual=False, manual_date=None, save_img=True, stop_event=None, log_fn=None):
    """
    cfg 預期包含:
    - base_path: 專案主路徑 (如 C:\\Users\\...\\Alp_BSM_S4_0325)
    - station_name: 工位關鍵字 (如 A6)
    - target_axis: 軸關鍵字 (如 龙门R轴)
    """
    def _log(msg):
        if log_fn: log_fn(msg)
    # 1. 決定日期與小時 (YMD 用於目錄, YMDH 用於檔案匹配)
    target_ymd = manual_date or get_system_time().strftime("%Y%m%d")
    target_ymdh = get_system_time().strftime("%Y%m%d") + '*' + get_system_time().hour if not is_manual else target_ymd+'*'
    # 2. 自動構建 STEPCT 路徑
    # 結構: {base_path}\STEPCT\{ymd}\STEPCT_{station_name}_{ymdh}*.csv
    step_pattern = os.path.join(
        cfg['base_path'], "STEPCT", f"*{target_ymd}*",
        f"STEPCT_*{cfg['station_name']}*{target_ymdh}.csv"
    )
    # 3. 自動構建 Log 路徑 (RAW 數據)
    # 結構: {base_path}\COMPONENT\RAW\{station_name}*\{ymd}\{target_axis}*\{ymdh}*.csv
    raw_pattern = os.path.join(
        cfg['base_path'], "COMPONENT", "RAW", f"*{cfg['station_name']}*",
        f"*{target_ymd}*", f"*{cfg['target_axis']}*", f"*{target_ymdh}.csv"
    )
    raw_pattern2 = os.path.join(
        cfg['base_path'], "COMPONENT", "MOTOR", f"*{cfg['station_name']}*",
        f"*{target_ymd}*", f"*{cfg['target_axis']}*", f"*{target_ymdh}.csv"
    )
    
    
    s_files = sorted(glob.glob(step_pattern))
    l_files = sorted(glob.glob(raw_pattern) + glob.glob(raw_pattern2))
    #print(raw_pattern, s_files, l_files)
    if not s_files:
        _log(f"找不到 STEPCT 檔案: {os.path.basename(step_pattern)}")
        return 0, 0
    if not l_files:
        _log(f"找不到 RAW 檔案: {os.path.basename(raw_pattern)}")
        return 0, 0
    # 提取週期
    cycles, ymd_str, df_step = extract_cycles(s_files, cfg['station_name'])##### (['E:\\STEPCT_A4升降流水线工位_2026041421.csv'], A4升降流水线工位)
    if not cycles:
        _log("未發現完整的工站開始/結束週期")
        return 0, 0
    # 設定儲存路徑
    # 輸出到: {base_path}\COMPONENT\TRACE\{station_name}\{ymd_str}\{target_axis}
    out_dir = os.path.join(
        cfg['base_path'], "COMPONENT", "TRACE", 
        cfg['station_name'], ymd_str, cfg['target_axis']
    )
    os.makedirs(out_dir, exist_ok=True)

    # 讀取 Log 數據
    df_raw, c_dt, c_val = read_log_data(l_files)
    



    # 7. 切分與儲存
    count = 0
    for s, e, idx_s, idx_e, current_act in cycles:
        if stop_event and stop_event.is_set(): break
        seg = df_raw[(df_raw[c_dt] >= s) & (df_raw[c_dt] <= e)]
        if seg.empty or seg[c_val].max()-seg[c_val].min() < 0.2:
            continue
        start_diff = (seg[c_dt].iloc[0] - s).total_seconds()

        end_diff = (e - seg[c_dt].iloc[-1]).total_seconds()
        if start_diff < THRESHOLD_TIME_DIFF and end_diff < THRESHOLD_TIME_DIFF and seg[c_val].min() > THRESHOLD_MIN_VALUE:
            time_tag = s.strftime('%H%M%S')
            base_fn = f"{cfg['station_name']}_{current_act}_{time_tag}"
            CTinlimit = True
            if CTinlimit:
                #print(f"模組: {row[c_mod]}, {base_fn}")
                seg = seg.drop(columns=['DT'])
                seg.to_csv(os.path.join(out_dir, f"{base_fn}.csv"), index=False, encoding='utf-8-sig')
                if save_img:
                    save_segment_image(seg[c_val].values, os.path.join(out_dir, f"{base_fn}.png"))
                count += 1

    return len(cycles), count

# wave_segmenter.py 新增自動偵測功能

def scan_waveform_tasks(base_path):
    """
    自動掃描 base_path/COMPONENT/RAW 下的所有資料夾並取得工位與軸
    """
    tasks = []
    raw_root = os.path.join(base_path, "COMPONENT", "RAW")
    
    if not os.path.exists(raw_root):
        return tasks

    # 取得所有工位資料夾
    try:
        stations = [d for d in os.listdir(raw_root) if os.path.isdir(os.path.join(raw_root, d))]
    except Exception:
        return tasks
    
    for st in stations:
        st_path = os.path.join(raw_root, st)
        # 進入日期資料夾
        dates = [d for d in os.listdir(st_path) if os.path.isdir(os.path.join(st_path, d))]
        if not dates: continue
        
        # 進入第一個日期資料夾找軸名稱 (target_axis)
        sample_date_path = os.path.join(st_path, dates[0])
        try:
            axes = [d for d in os.listdir(sample_date_path) if os.path.isdir(os.path.join(sample_date_path, d))]
        except Exception:
            continue
            
        for ax in axes:
            # 自動取得 station_name, name, target_axis
            tasks.append({
                "name": f"{st}_{ax}",        # 自動生成的任務名稱
                "base_path": base_path,      # 專案主路徑
                "station_name": st,          # 自動取得的工位名稱
                "target_axis": ax            # 自動取得的軸名稱
            })
    return tasks

def _has_significant_change(segment, threshold=2.0):
    """檢測數據變化範圍是否 > threshold"""
    if len(segment) < 2:
        return False
    valid = [v for v in segment if not np.isnan(v)]
    if len(valid) < 2:
        return False
    return (max(valid) - min(valid)) > threshold


def read_robot_data(log_files):
    """讀取 log 檔案，回傳 (DataFrame, dt_col_name, val_col_name)"""
    dfs_to_concat = []
    c_dt = 'timestamp'
    for f in log_files:
        df1 = pd.read_csv(f)
        c_val = [col for col in df1.columns if 'J' in col]

        if not _has_significant_change(df1['J1'], threshold=2.0):
            os.remove(f)
        else:
            dfs_to_concat.append(df1)

    if dfs_to_concat:
        df_raw = pd.concat(dfs_to_concat, ignore_index=True)
    else:
        df_raw = pd.DataFrame()

    basename_dt = pd.to_datetime(os.path.basename(f), format='%Y%m%d_%H.csv')
    df1_dt = pd.to_datetime(df1[c_dt][0], unit='ms') + pd.Timedelta(hours=8)
    if basename_dt.hour != df1_dt.hour:
        df_raw['DT'] = pd.to_datetime(df_raw[c_dt], unit='ms')
    else:
        df_raw['DT'] = pd.to_datetime(df_raw[c_dt], unit='ms') + pd.Timedelta(hours=8)
    c_dt = 'DT'
    
    df_raw = df_raw.sort_values(c_dt).reset_index(drop=True)
    return df_raw, c_dt, c_val



def read_log_data(log_files):
    """讀取 log 檔案，回傳 (DataFrame, dt_col_name, val_col_name)"""
    dfs_to_concat = []
    c_dt = None
    c_val = None
    for f in log_files:
        df1 = pd.read_csv(f)
        
        if c_dt is None or c_val is None:
            c_dt = find_column(df1.columns, ['時間', '时间', 'timestamp', 'datetime'])
            c_val = find_column(df1.columns, ['ms', 'value', 'force'])
        if c_val not in df1.columns:
            print(f'Column {c_val} not found in {f}, skipping.')
            continue

        if not _has_significant_change(df1[c_val], threshold=2.0):
            os.remove(f)
        else:
            dfs_to_concat.append(df1)

    if dfs_to_concat:
        df_raw = pd.concat(dfs_to_concat, ignore_index=True)
    else:
        df_raw = pd.DataFrame()

    if not c_dt or not c_val:
        raise ValueError(f"無法找到必要欄位。可用欄位: {list(df_raw.columns)}")
    
    if str(df_raw[c_dt].dtype) == 'object':
        df_raw['DT'] = pd.to_datetime(df_raw[c_dt], format='%Y-%m-%d %H:%M:%S.%f', errors='coerce')
        c_dt = 'DT'
    else:
        
        
        df1_dt = pd.to_datetime(df1[c_dt][0], unit='ms') + pd.Timedelta(hours=8)
        if basename_dt.hour != df1_dt.hour:
            df_raw['DT'] = pd.to_datetime(df_raw[c_dt], unit='ms')
        else:
            df_raw['DT'] = pd.to_datetime(df_raw[c_dt], unit='ms') + pd.Timedelta(hours=8)
        c_dt = 'DT'
    
    df_raw = df_raw.sort_values(c_dt).reset_index(drop=True)
    return df_raw, c_dt, c_val


def save_segment_image(vals, filepath):
    """使用 PIL 產生簡易波形圖，回傳是否成功"""
    vals = vals[np.isfinite(vals)]
    if len(vals) < 2:
        return False

    v_min, v_max = vals.min(), vals.max()
    v_norm = (vals - v_min) / (v_max - v_min) if v_max > v_min else np.zeros_like(vals)

    W, H = 640, 240
    img = Image.new('RGB', (W, H), 'white')
    draw = ImageDraw.Draw(img)

    n = len(v_norm)
    points = [(int(i * (W - 1) / (n - 1)), int(H - 1 - v * (H - 1)))
              for i, v in enumerate(v_norm)]
    draw.line(points, fill='black', width=1)

    img.save(filepath, 'PNG')
    return True



def is_crossing_midnight():
    """檢查是否在跨日時段 (23:59-00:01)"""
    now = get_system_time()
    current_time = now.hour * 3600 + now.minute * 60 + now.second
    return current_time >= 86340 or current_time <= 60
# ============ 測試執行區塊 ============

if __name__ == "__main__":
    tasks = scan_waveform_tasks(base_path=r"E:\BCM-S4\L4_BCM-S4_0630")
    for cfg in tasks:
        print(cfg)
        for day in [20260629, 20260630, 20260701, 20260702, 20260706]:
            total, saved = execute_trace_analysis(cfg, is_manual=True, manual_date = str(day))
            print(f'搜索資料集: {day}, 成功匹配數量: {saved}')