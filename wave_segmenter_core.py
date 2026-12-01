import threading
from datetime import datetime

# 假設這些核心方法從波型分割庫導入
try:
    from wave_segmenter import (load_task_configs, save_task_configs, 
                                execute_trace_analysis, scan_waveform_tasks)
    WAVE_SEGMENTER_AVAILABLE = True
except ImportError:
    WAVE_SEGMENTER_AVAILABLE = False

class WaveSegmenterCore:
    def __init__(self, data_dir):
        """
        初始化波型追溯核心
        :param data_dir: 驅動與資料根目錄
        """
        self.data_dir = data_dir
        self.configs = load_task_configs() if WAVE_SEGMENTER_AVAILABLE else []
        self.stop_event = threading.Event()

    def log(self, message, level='info'):
        """純文字輸出的日誌功能"""
        prefix = {'ok': '✓', 'err': '✗', 'warn': '!', 'info': '•'}.get(level, '•')
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {prefix} [WaveSegmenter] {message}")

    def auto_scan(self):
        """自動掃描任務設定"""
        if not WAVE_SEGMENTER_AVAILABLE or not self.data_dir:
            self.log("無法自動掃描：wave_segmenter 模組或目錄未找到", "warn")
            return
        
        try:
            new_tasks = scan_waveform_tasks(self.data_dir)
            if not new_tasks:
                self.log("在該目錄下找不到符合結構的資料", "warn")
                return
            
            existing_names = {c["name"] for c in self.configs}
            added = 0
            for task in new_tasks:
                if task["name"] not in existing_names:
                    
                    self.configs.append(task)
                    added += 1
            
            save_task_configs(self.configs)
            self.log(f"自動掃描完成，新增 {added} 個任務", "ok")
        except Exception as e:
            self.log(f"自動掃描失敗: {e}", "err")

    def run_batch(self, manual_date=None, save_img=True):
        """
        執行波型分割與追溯
        :param manual_date: 若有指定則針對特定日期 (MMDD)
        :param save_img: 是否產生對應圖表
        """
        if not self.configs:
            self.log("無任務可執行", "err")
            return
            
        self.stop_event.clear()
        is_manual = manual_date is not None

        for cfg in self.configs:
            if self.stop_event.is_set():
                self.log("執行中斷", "warn")
                break
                
            def log_fn(msg, _cfg=cfg):
                self.log(msg, "info")
                
            try:
                cycle_count, output_count = execute_trace_analysis(
                    cfg, 
                    is_manual=is_manual, 
                    manual_date=manual_date,
                    save_img=save_img, 
                    stop_event=self.stop_event,
                    log_fn=log_fn
                )
                self.log(f"{cfg['name']}: 完成，追溯組數: {output_count}/{cycle_count}", "ok")
            except Exception as e:
                self.log(f"{cfg['name']}: 錯誤 - {e}", "err")