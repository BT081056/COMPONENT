import os
import sys
import string
import json
import time
import threading
from datetime import datetime
from pathlib import Path

DEFAULT_ALERT_TIMES = "07:30, 19:30"

class ConfigManager:
    DEFAULT_CONFIG = {
        "data_root": "",
        "is_auto_running": False,
        "is_mandatory": False,
        "alert_times": DEFAULT_ALERT_TIMES,
        "anomaly_threshold": 0.90,
        "baseline_reset_time": "",
        "baselines": {},
        "simulation_date": "" ##"2026-06-30"
    }

    CONFIG_FILE = "config.json" 
    
    # 💡 建立類別層級的執行緒鎖
    _lock = threading.Lock()

    @classmethod
    def set_config_path(cls, path):
        cls.CONFIG_FILE = path

    @classmethod
    def _read_file(cls):
        if os.path.exists(cls.CONFIG_FILE):
            try:
                with open(cls.CONFIG_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                print(f"讀取 config 失敗: {e}")
        return {}

    @classmethod
    def _write_file(cls, data):
        """共用的寫入邏輯（已在呼叫端上鎖），包含防毒軟體衝突的 Retry 機制"""
        temp_file = f"{cls.CONFIG_FILE}.tmp"
        try:
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno()) 
            
            max_retries = 5
            for i in range(max_retries):
                try:
                    os.replace(temp_file, cls.CONFIG_FILE)
                    break
                except PermissionError as e:
                    if i == max_retries - 1:
                        raise e
                    time.sleep(0.05)
                    
        except Exception as e:
            print(f"儲存 config 失敗: {e}")
            if os.path.exists(temp_file):
                try: os.remove(temp_file)
                except: pass

    # ================= app_config 區塊讀寫 =================

    @classmethod
    def load(cls):
        with cls._lock:
            data = cls._read_file()
            if not isinstance(data, dict):
                data = {}
            return data.get("app_config", cls.DEFAULT_CONFIG.copy())

    @classmethod
    def save(cls, config):
        with cls._lock:
            data = cls._read_file()
            if not isinstance(data, dict): 
                data = {}
            data["app_config"] = config
            cls._write_file(data)

    # ================= path_config 區塊讀寫 =================

    @classmethod
    def load_path_config(cls):
        with cls._lock:
            data = cls._read_file()
            if not isinstance(data, dict):
                data = {}
            return data.get("path_config", {})

    @classmethod
    def save_path_config(cls, path_config):
        with cls._lock:
            data = cls._read_file()
            if not isinstance(data, dict):
                data = {}
            data["path_config"] = path_config
            cls._write_file(data)

class AppState:
    def __init__(self):
        # 1. 取得執行檔/腳本所在目錄
        self._exe_dir = self._determine_exe_dir()
        
        # 2. 設定檔的路徑，固定放在執行檔或腳本所在的目錄
        self._config_path = os.path.join(self._exe_dir, 'config.json')
        
        # 💡 3. 將路徑直接交給 ConfigManager 統一管理
        ConfigManager.set_config_path(self._config_path)
        
        # 4. 初始化 data_dir (會優先讀取設定檔，若無則自動搜尋)
        self._data_dir = self._load_or_determine_data_dir()

    def _determine_exe_dir(self):
        """判斷並回傳軟體運行的主目錄位置"""
        if getattr(sys, 'frozen', False):
            # PyInstaller 打包環境
            return os.path.dirname(sys.executable)
        else:
            # 一般 Python 腳本環境
            return os.path.dirname(os.path.abspath(sys.argv[0]))

    def _load_or_determine_data_dir(self):
        """啟動時的判斷邏輯：讀取設定檔，若沒有或路徑失效則重新搜尋"""
        # 透過 ConfigManager 取得設定，享受鎖與錯誤處理的保護
        path_config = ConfigManager.load_path_config()
        saved_dir = path_config.get("data_dir")
        
        # 若 JSON 內有記錄，且該資料夾目前確實存在，則直接使用
        if saved_dir and os.path.exists(saved_dir):
            return saved_dir

        # 如果沒有紀錄或紀錄失效，重新搜尋並儲存
        found_dir = self._determine_data_dir()
        self._save_config(found_dir)
        return found_dir

    def _determine_data_dir(self):
        """優先搜尋 E:\（3 層目錄內），若無才依序檢查其他磁碟機，尋找 'STEPCT' 的上一層目錄"""

        def scan_drive(root_drive):
            """掃描單一磁碟機（僅用標準 list 批次推進層級），回傳 (best_dir, latest_time)"""
            if not os.path.exists(root_drive):
                return None, 0

            best_path = None
            max_time = 0

            # 當前層的目錄列表（0 層 = 根目錄）
            current_level = [root_drive]

            for _ in range(3):  # 最多掃描 3 層 (0, 1, 2)
                next_level = []
                for path in current_level:
                    try:
                        with os.scandir(path) as it:
                            for entry in it:
                                try:
                                    if entry.is_dir():
                                        if entry.name == "STEPCT":
                                            mod_time = entry.stat().st_mtime
                                            if mod_time > max_time:
                                                max_time = mod_time
                                                best_path = path
                                        else:
                                            next_level.append(entry.path)
                                except (PermissionError, OSError):
                                    continue
                    except (PermissionError, OSError):
                        continue

                # 若下一層沒有任何目錄，提前結束
                if not next_level:
                    break
                current_level = next_level

            return best_path, max_time

        # 1. 優先掃描標準路徑 E:\
        primary_drive = r"E:\\" if sys.platform == "win32" else "/"
        best_dir, latest_time = scan_drive(primary_drive)

        # E:\ 找到就直接返回，徹底省下其他磁碟機的所有 IO
        if best_dir is not None:
            return best_dir

        # 2. 備案：E:\ 沒找到才掃描其他磁碟機
        if sys.platform == "win32":
            remaining_drives = [
                f"{d}:\\"
                for d in string.ascii_uppercase
                if f"{d}:\\" != primary_drive and os.path.exists(f"{d}:\\")
            ]
            for drive in remaining_drives:
                found_dir, found_time = scan_drive(drive)
                if found_time > latest_time:
                    latest_time = found_time
                    best_dir = found_dir

        # 3. 兜底邏輯
        if best_dir is None:
            best_dir = self._determine_exe_dir()

        return best_dir

    def _save_config(self, target_dir):
        """將 data_dir 狀態寫入 JSON 設定檔，並保留其他既有設定"""
        # 統一透過 ConfigManager 寫入，解決 I/O 重複與執行緒安全問題
        path_config = ConfigManager.load_path_config()
        path_config["data_dir"] = target_dir
        ConfigManager.save_path_config(path_config)

    # ================= 公開方法 (Public Methods) =================

    def set_data_dir(self, folder: str):
        """手動設定目標資料夾，並自動儲存"""
        if os.path.exists(folder):
            self._data_dir = folder
            self._save_config(folder)
        else:
            raise FileNotFoundError(f"設定失敗：路徑 {folder} 不存在！")

    def reset(self):
        """強制重新搜尋資料夾位置，並覆寫現有儲存紀錄"""
        print("正在重新搜尋目錄，請稍候...")
        self._data_dir = self._determine_data_dir()
        self._save_config(self._data_dir)

    # ================= 唯讀屬性 (Properties) =================

    @property
    def exe_dir(self):
        return self._exe_dir

    @property
    def data_dir(self):
        return self._data_dir
        #return r"D:\FX\data\BCM-S4\L4_BCM-S4_0630"

def find_stepct_dir(base_path=None):
    """STEPCT 資料夾搜索的統一入口。

    優先使用傳入的 base_path；若未提供或該路徑下無 STEPCT 子目錄，
    則退回 app_state.data_dir（其初始化已透過 _determine_data_dir()
    搜尋各磁碟機中 'STEPCT' 的上一層目錄）。
    回傳 (stepct_dir: Path|None, root_dir: str)，root_dir 為實際採用的根目錄，
    確保所有模組以同一根目錄拼接 COMPONENT\\RAW / MOTOR / CT_EVENT / TRACE 等相對路徑。
    """
    if base_path:
        candidate = Path(base_path) / "STEPCT"
        if candidate.is_dir():
            return candidate, str(base_path)

    data_dir = app_state.data_dir
    if data_dir:
        candidate = Path(data_dir) / "STEPCT"
        if candidate.is_dir():
            return candidate, str(data_dir)

    # 找不到 STEPCT 時，仍回傳統一的根目錄供呼叫端記錄與除錯
    return None, str(data_dir) if data_dir else ""


def get_system_time():
    """統一的系統時間獲取器 (支援時光機測試模式)"""
    # 透過共用的 ConfigManager 取得設定檔內容
    config = ConfigManager.load()
    sim_date_str = config.get("simulation_date", "")
    
    if sim_date_str:
        try:
            # 將時間設定為測試日的深夜，確保能涵蓋當天所有舊數據
            curr_time_str = datetime.now().strftime("%H:%M:%S")
            return datetime.strptime(f"{sim_date_str} {curr_time_str}", "%Y-%m-%d %H:%M:%S")
        
        except Exception as e:
            print(f"模擬時間格式錯誤，回退至真實時間: {e}")
            
    return datetime.now()

# 實例化 AppState 供其他模組引入
app_state = AppState()
# 備註：ConfigManager 的路徑設定已移入 AppState.__init__ 內部執行，無需在此重複呼叫