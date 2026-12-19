import os
import numpy as np
import json
from pathlib import Path
import re

from utils import app_state


def _default_limit_root():
    """STEPCT_limit 統一放置於資料根目錄下（與 STEPCT / COMPONENT 同層），
    避免使用相對 CWD 的 'STEPCT_limit' 造成各模組搜索位置不一致。"""
    root = app_state.data_dir or app_state.exe_dir
    return os.path.join(root, "STEPCT_limit")


class LimitCalculator:
    def __init__(self, data_dir: str = None):
        self.data_dir = Path(data_dir if data_dir else _default_limit_root())
        self.data_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def hist_freq_filter(data: np.ndarray, bins=50, min_freq=5):
        if len(data) == 0:
            return data
        unique_vals = np.unique(data)
        if len(unique_vals) <= 2:
            return data
        actual_bins = min(bins, max(5, len(unique_vals) // 2))
        data_min, data_max = np.min(data), np.max(data)
        edges = np.linspace(data_min, data_max, actual_bins + 1)
        counts, _ = np.histogram(data, bins=edges)
        valid_bins = counts >= min_freq
        if not np.any(valid_bins):
            return data
        mask = np.zeros(len(data), dtype=bool)
        for i in range(len(edges) - 1):
            if valid_bins[i]:
                if i == len(edges) - 2:
                    mask |= (data >= edges[i]) & (data <= edges[i + 1])
                else:
                    mask |= (data >= edges[i]) & (data < edges[i + 1])
        return data[mask]

    def calculate_limits(self, data: np.ndarray) -> dict:
        filtered_data = self.hist_freq_filter(data)
        mean = np.mean(filtered_data)
        std = np.std(filtered_data)
        upper = mean + 3 * std
        lower = max(mean - 3 * std, 0)

        return {
            "mean": round(float(mean), 5),
            "std": round(float(std), 5),
            "upper_limit": round(float(upper), 5),
            "lower_limit": round(float(lower), 5),
            "sample_count": int(len(data))
        }

    def save_limits(self, module: str, action: str, limits: dict) -> str:
        filepath = self.data_dir / f"{module}.json"
        data = {}
        if filepath.exists():
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
        data[action] = limits
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return str(filepath)

    def load_limits(self, module: str, action: str = None) -> dict:
        filepath = self.data_dir / f"{module}.json"
        if not filepath.exists():
            raise FileNotFoundError(f"Module '{module}' not found")
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if action:
            if action not in data:
                raise KeyError(f"Action '{action}' not found in module '{module}'")
            return data[action]
        return data

    def process(self, module: str, action: str, data: np.ndarray) -> dict:
        limits = self.calculate_limits(data)
        
        #print('filter', limits, data)
        filepath = self.save_limits(module, action, limits)
        return {
            "module": module,
            "action": action,
            "limits": limits,
            "saved_to": filepath
        }

    # -------------------------------
    # 新增：掩碼與流程分段功能
    # -------------------------------

    def generate_mask(self, limits_dict: dict, threshold: float = 0.15) -> str:
        """
        根據 limits_dict 生成二進制掩碼
        符合: diff <= threshold → 1
        不符合: diff > threshold → 0
        """
        sorted_items = sorted(limits_dict.items(), key=lambda x: int(re.search(r'CT(\d+)', x[0]).group(1)))
        mask = ""
        for key, value in sorted_items:
            diff = value["upper_limit"] - value["lower_limit"]
            mask += "1" if diff <= threshold else "0"
        return mask

    def apply_mask_filter(self, limits_dict: dict, threshold: float = 0.15):
       """
       根據 diff 閾值分段提取數據：
       - 遇到 diff > threshold：結束前一段，該項不納入任何段
       - 後續符合項開始新段
       回傳: [[key1, key2, ...], [key3, key4, ...], ...]
       """
       sorted_items = sorted(limits_dict.items(), 
                             key=lambda x: int(re.search(r'CT(\d+)', x[0]).group(1)))
       
       result_segments = []
       current_segment = []

       for key, value in sorted_items:
           diff = value["upper_limit"] - value["lower_limit"]

           if diff > threshold:
               if current_segment and len(current_segment)>=2:
                   result_segments.append(current_segment[0])
                   result_segments.append(current_segment[-1])
                   current_segment = []
               continue

           current_segment.append(key)

       if current_segment and len(current_segment)>=2:
           result_segments.append(current_segment[0])
           result_segments.append(current_segment[-1])

       return result_segments



def main():
    STEPCT_limit = LimitCalculator()

    # 讀取已儲存的限制值
    print("\n讀取儲存的限制值：")
    SegbyAction = STEPCT_limit.load_limits("前上料模组")

    # 生成掩碼（CT1~CT15）
    mask = STEPCT_limit.generate_mask(SegbyAction, threshold=0.15)
    print(f"生成掩碼: {mask}")

    # 分段處理（修正後：不符合項不納入）
    SegbyAction_Seg = STEPCT_limit.apply_mask_filter(SegbyAction, threshold=0.15)

if __name__ == "__main__":
    main()
