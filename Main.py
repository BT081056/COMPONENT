"""伺服馬達監控系統 - 系統托盤版本 (最終修正版)"""

import sys
import os
import ctypes
from ctypes import wintypes
try:
    # 嘗試啟用 Per-Monitor DPI Aware (Windows 8.1+)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except (AttributeError, OSError):
    try:
        # 舊版 Windows 回退方案 
        ctypes.windll.user32.SetProcessDPIAware()
    except:
        pass # 如果失敗也不影響，只是可能縮放不對



import tkinter as tk
from tkinter import ttk
import threading
from utils import app_state

# ============================================================
# 模組級 WinAPI
# ============================================================
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
# 檢查 RAW 資料夾是否存在
print(app_state.data_dir)
RAW_PATH_EX = os.path.exists(os.path.join(app_state.data_dir, 'COMPONENT', 'MOTOR'))
DPO_PATH_EX = os.path.exists(os.path.join(app_state.data_dir, 'Maintenance'))
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
# 視窗狀態常數
SW_SHOWNORMAL = 3
SW_RESTORE = 9

def find_window_by_title(title, include_hidden=False):
    """
    用標題搜尋視窗
    include_hidden=True: 也搜尋隱藏的視窗（系統匣模式）
    """
    result = []
    
    @WNDENUMPROC
    def callback(hwnd, lparam):
        # 檢查是否為有效視窗
        if not user32.IsWindow(hwnd):
            return True
        # 取得視窗標題
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        window_title = buf.value
        # 標題匹配檢查
        if title not in window_title:
            return True
        
        # 可見性檢查（可選）
        if not include_hidden and not user32.IsWindowVisible(hwnd):
            return True
        # 找到匹配的視窗
        result.append(hwnd)
        return False  # 停止枚舉
    
    user32.EnumWindows(callback, 0)
    return result[0] if result else None
def find_window_all_states(title):
    """
    全面搜尋：先找可見視窗，找不到再找隱藏視窗
    回傳: (hwnd, was_hidden) 或 (None, False)
    """
    # 第一步：找可見視窗
    hwnd = find_window_by_title(title, include_hidden=False)
    if hwnd:
        return hwnd, False  # 找到可見視窗
    
    # 第二步：找隱藏視窗（系統匣模式）
    hwnd = find_window_by_title(title, include_hidden=True)
    if hwnd:
        return hwnd, True   # 找到隱藏視窗
    
    return None, False

# ============================================================
# 配置集中化
# ============================================================

class AppConfig:
    NAME = "PHM_Application"
    TITLE = "設備預防性維護(氣缸/伺服電機)_設備元件預防性維護v20260904"
    SPLASH_DURATION = 4000
    UPDATE_INTERVAL = 100
    MIN_WIDTH = 800
    MIN_HEIGHT = 650


# ============================================================
# 單例控制（支援系統匣隱藏）
# ============================================================

class SingleInstance:
    ERROR_ALREADY_EXISTS = 183
    
    def __init__(self):
        self.mutex = None
        self._create_mutex()
    
    def _create_mutex(self):
        mutex_name = f"Global\\{AppConfig.NAME}_Mutex"
        self.mutex = kernel32.CreateMutexW(None, False, mutex_name)
        
        if kernel32.GetLastError() == self.ERROR_ALREADY_EXISTS:
            self._activate_existing()
            sys.exit(0)
    
    def _activate_existing(self):
        """
        激活已存在視窗（處理各種狀態：正常、最小化、隱藏/系統匣）
        """
        hwnd, was_hidden = find_window_all_states(AppConfig.TITLE)
        
        if not hwnd:
            print(f"警告：找不到標題為 '{AppConfig.TITLE}' 的視窗")
            return
        
        print(f"找到視窗: hwnd={hwnd}, 原狀態={'隱藏' if was_hidden else '可見'}")
        
        # 核心：無論什麼狀態，強制還原並顯示
        # 對於系統匣隱藏的視窗，這會讓它重新出現
        
        # Step 1: 強制還原（關鍵！對隱藏視窗有效）
        user32.ShowWindow(hwnd, SW_RESTORE)
        
        # Step 2: 強制顯示（即使被隱藏）
        user32.ShowWindow(hwnd, SW_SHOWNORMAL)
        
        # Step 3: 搶奪焦點
        user32.SetForegroundWindow(hwnd)
        
        # Step 4: 強制視窗位置更新（確保顯示）
        user32.SetWindowPos(
            hwnd,
            0,  # 不設定 Z 順序頂端（用 SetForegroundWindow）
            0, 0,  # 不變位置
            0, 0,  # 不變大小
            0x0001 |      # SWP_NOSIZE
            0x0002 |      # SWP_NOMOVE
            0x0040        # SWP_SHOWWINDOW
        )
        
        # Step 5: 額外：如果之前是隱藏的，再確保一次顯示
        if was_hidden:
            # 對於某些系統匣實現，需要額外觸發
            user32.SendMessageW(hwnd, 0x001C, 1, 0)  # WM_ACTIVATEAPP 模擬激活
    
    def release(self):
        if self.mutex:
            kernel32.ReleaseMutex(self.mutex)
            kernel32.CloseHandle(self.mutex)
            self.mutex = None


# ============================================================
# 啟動畫面（純文字版）
# ============================================================

class SplashScreen:
    """純文字啟動畫面"""
    
    WIDTH = 400
    HEIGHT = 200
    
    def __init__(self, on_complete_callback):
        self.on_complete = on_complete_callback
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.root.configure(bg='#2c3e50')
        
        self._setup_ui()
        self._center_window()
        # 標記加載狀態
        self.loading_complete = threading.Event()
        # 啟動背景加載執行緒
        self.load_thread = threading.Thread(target=self._load_heavy_modules, daemon=True)
        self.load_thread.start()
        
        self._start_progress()
    
    def _load_heavy_modules(self):
        """在背景加載重型模組"""
        try:
            from PIL import Image, ImageTk
            from EVENT_AEv58 import HealthMonitorApp
            if RAW_PATH_EX:
                from phm_analyzer_v3 import PHMDashboardApp
            if DPO_PATH_EX:
                from DPO_Viewer import DPO_DashboardApp
            try:
                import pystray
            except ImportError:
                pass
        except Exception as e:
            print(f"背景加載模組時發生錯誤: {e}")
        finally:
            self.loading_complete.set()
    
    def _setup_ui(self):
        """純文字介面"""
        # 標題文字
        self.label = tk.Label(
            self.root,
            text="INITIALIZE",
            font=('Consolas', 32, 'bold'),
            bg='#2c3e50',
            fg='#3498db'
        )
        self.label.pack(expand=True)
        
        # 進度條
        self.progress = ttk.Progressbar(
            self.root,
            length=self.WIDTH - 40,
            mode='determinate'
        )
        self.progress.pack(side=tk.BOTTOM, pady=20)
        
        # 進度條樣式
        style = ttk.Style()
        style.theme_use('clam')
        style.configure(
            'Horizontal.TProgressbar',
            background='#3498db',
            troughcolor='#34495e',
            bordercolor='#2c3e50',
            lightcolor='#3498db',
            darkcolor='#2980b9'
        )
    
    def _center_window(self):
            # 確保視窗可見的強制設定
        try:
            self.root.withdraw()
            self.root.update_idletasks()
            
            # 2. 獲取螢幕尺寸
            screen_width = self.root.winfo_screenwidth()
            screen_height = self.root.winfo_screenheight()
            
            # 如果沒定義，這裡設個預設值 1024x768
            w = getattr(self, 'WIDTH', 500)
            h = getattr(self, 'HEIGHT', 300)
            
            # 4. 計算置中座標 (確保不超出螢幕範圍)
            x = (screen_width - w) // 2
            y = (screen_height - h) // 2
            
            # 5. 強制移動到螢幕中心
            self.root.geometry(f"{w}x{h}+{x}+{y}")
            
            # 6. 強制顯示並置頂 (解決被遮擋問題)
            self.root.deiconify()       # 取消隱藏
            self.root.attributes('-topmost', True) # 強制最上層
            self.root.update()          # 強制刷新
            self.root.attributes('-topmost', False) # 恢復正常層級
            self.root.state('normal')# 7. 確保視窗狀態為正常 (非最小化)
            
        except Exception as e:
            print(f"視窗強制顯示失敗: {e}")
        
        # 確保不是最小化狀態
        self.root.state('normal')
    def _start_progress(self):
        self.start_time = self.root.tk.call("clock", "milliseconds")
        self.update_progress()
    
    def update_progress(self):
        now = self.root.tk.call("clock", "milliseconds")
        elapsed = now - self.start_time
        # 如果還沒載入完，進度最多只到 90%
        progress = min(90, (elapsed / AppConfig.SPLASH_DURATION) * 100)
        
        if self.loading_complete.is_set():
            # 載入完成後直接將進度設為 100%
            progress = 100
            
        self.progress['value'] = progress
        
        if progress < 100:
            self.root.after(AppConfig.UPDATE_INTERVAL, self.update_progress)
        else:
            # 確保進度條顯示滿格後盡快關閉
            self.root.after(10, self.close_and_launch)
    
    def close_and_launch(self):
        self.root.destroy()
        self.root = None
        self.on_complete()


# ============================================================
# 主應用程式
# ============================================================


def create_blue_image(size=(16, 16)):
    import base64
    from io import BytesIO
    from PIL import Image
    from assets import ICON_BASE64
    return Image.open(BytesIO(base64.b64decode(ICON_BASE64)))


# ============ 生產環境應用 ============

class ProductionTrayApp:
    """生產環境使用的完整托盤應用"""
    
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(AppConfig.TITLE)
        
        # 💡 新增：計算主視窗的置中座標
        self.root.withdraw() # 先隱藏避免閃爍
        self.root.update_idletasks()
        
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        w = AppConfig.MIN_WIDTH
        h = AppConfig.MIN_HEIGHT
        
        x = (screen_width - w) // 2
        y = (screen_height - h) // 2
        
        # 設定大小與置中座標
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(w, h)
        
        # 初始化屬性
        self.icon_image = None
        self.tray_image = None
        self.tray_icon = None
        self.tray_thread = None
        self.is_in_tray = False
        
        # 設置圖標 (純動態創建，無需 Base64)
        self._setup_icon()
        # 建立界面
        self._build_ui()
        # 托盤設定
        self._setup_tray()
        self._bind_events()
        
        # 💡 最後再顯示視窗
        self.root.deiconify()

    
    def _setup_icon(self):
        from PIL import ImageTk
        image = create_blue_image()
        # 保存供托盤使用
        self.tray_image = image
        # Tkinter 圖標
        self.icon_image = ImageTk.PhotoImage(image)
        self.root.iconphoto(True, self.icon_image)
        
        print(f"[OK] 圖標設置成功: {image.size}")
        
    def _bind_events(self):
        # 攔截關閉按鈕（改為最小化到系統匣）
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # 攔截 Alt+F4
        self.root.bind("<Alt-F4>", self._on_close)
    def _build_ui(self):
        """建立主界面"""
        from EVENT_AEv58 import HealthMonitorApp
        if RAW_PATH_EX:
            from phm_analyzer_v3 import PHMDashboardApp
        if DPO_PATH_EX:
            from DPO_Viewer import DPO_DashboardApp
        # 頂部工具列
        toolbar = tk.Frame(self.root, bg='#2196F3', padx=10, pady=5)
        toolbar.pack(fill=tk.X)
        
        tk.Label(
            toolbar, 
            text="🏭 客服人員 - 智強568-78653",
            font=('Microsoft JhengHei', 10, 'bold'),
            bg='#2196F3', fg='white'
        ).pack(side=tk.LEFT)
        

        tk.Label(
            toolbar,
            text="💡 點擊 X 縮小到系統托盤",
            bg='#2196F3', fg='white'
        ).pack(side=tk.RIGHT)
        
        # 主分頁
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # --- Cylinder_Healthy 分頁 ---
        event_tab = ttk.Frame(self.notebook, padding=5)
        self.notebook.add(event_tab, text="💓 氣缸健康度")
        self._event_app = HealthMonitorApp(event_tab)
        if RAW_PATH_EX:
            # --- Healthy 分頁 ---
            healthy_tab = ttk.Frame(self.notebook, padding=5)
            self.notebook.add(healthy_tab, text="💓 伺服馬達健康度")
            self._healthy_app = PHMDashboardApp(healthy_tab)

        # DPO監控
        if DPO_PATH_EX:
            DPO_tab = ttk.Frame(self.notebook, padding=5)
            self.notebook.add(DPO_tab, text="💦DPO噴頭紀錄")
            self._DPO_app = DPO_DashboardApp(DPO_tab)
            
        # --- 翻譯設置 分頁 ---
        from EN2CN import langtrans, EN2CN_UI
        shared_translator = langtrans()
        self._en2cn_app = EN2CN_UI(self.notebook, translator_instance=shared_translator)
        self.notebook.add(self._en2cn_app, text="⚙文字設置")
        
        # 狀態列
        self.status_var = tk.StringVar(value="就緒")
        tk.Label(
            self.root, 
            textvariable=self.status_var, 
            bd=1, 
            relief=tk.SUNKEN, 
            anchor=tk.W
        ).pack(side=tk.BOTTOM, fill=tk.X)
    
    def _setup_tray(self):
        """設定系統托盤"""
        if self.tray_image is None:
            print("警告: 無圖像，跳過托盤設定")
            return
        
        try:
            import pystray
            from PIL import Image
            
            # 調整為 16x16
            tray_img = self.tray_image.resize((16, 16), Image.LANCZOS)
            
            # ===== 修正: 正確使用 pystray.MenuItem =====
            menu = pystray.Menu(
                pystray.MenuItem('顯示視窗', self._show_from_tray, default=True),
                pystray.MenuItem('關閉程序', self._exit_from_tray)
            )
            
            self.tray_icon = pystray.Icon(
                "servo_monitor",
                tray_img,
                "運行中",
                menu
            )
            
            print("[OK] 托盤設定成功")
            
        except ImportError:
            print("警告: 未安裝 pystray，使用內建縮小功能")
            self.tray_icon = None
        except Exception as e:
            print(f"托盤設定失敗: {e}")
            self.tray_icon = None
    
    def _on_close(self, event=None):
        """關閉按鈕處理"""
        if self.tray_icon and not self.is_in_tray:
            # 第一次關閉 - 縮小到托盤
            self._hide_to_tray()
            
            # 啟動托盤
            if self.tray_thread is None or not self.tray_thread.is_alive():
                self.tray_thread = threading.Thread(
                    target=self._run_tray, 
                    daemon=True
                )
                self.tray_thread.start()
            
            self.status_var.set("已縮小到系統托盤 - 點擊右下角圖標還原")
            self.is_in_tray = True
            
        else:
            # 直接退出
            self._exit_app()
    
    def _run_tray(self):
        """執行托盤"""
        try:
            if self.tray_icon:
                self.tray_icon.run()
        except Exception as e:
            print(f"托盤執行錯誤: {e}")
    
    def _hide_to_tray(self):
        """隱藏到托盤"""
        self.root.withdraw()
        if self.tray_icon:
            self.tray_icon.title = "預防性維護 - 隱藏運行中"
    
    def _show_from_tray(self):
        """從托盤顯示"""
        self.is_in_tray = False
        self.root.deiconify()  # 顯示主視窗
        self.root.lift()       # 提到最前
        self.root.focus_force()  # 強制焦點
        if self.tray_icon:
            self.tray_icon.title = "預防性維護 - 運行中"
        
        self.status_var.set("就緒")
    
    def _exit_from_tray(self):
        """從托盤退出"""
        self._exit_app()
    
 
    
    def _exit_app(self):
        """完全退出"""
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except:
                pass
        
        # [修改處] 增加資源釋放與註解防護
        try:
            # 在此確保通訊與資料寫入已中斷
            # 確保 Modbus 通訊埠口與 I/O 資源已安全關閉，避免硬中斷導致日誌截斷或 COM Port 咬死
            if hasattr(app_state, 'cleanup'):
                app_state.cleanup()
        except Exception as e:
            print(f"[WARN] 資源釋放異常: {e}")
        finally:
            self.root.destroy()
            # 由於 pystray 屬於背景 daemon，使用 os._exit(0) 確保所有執行緒被強制回收
            os._exit(0)
    
    def run(self):
        """執行"""
        self.root.mainloop()

def main():
    import time
    diag_log = os.path.join(os.path.dirname(sys.executable if getattr(sys, 'frozen', False) else __file__), 'diag_window.log')
    def log(msg):
        with open(diag_log, 'a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    
    log(f"=== 啟動 ===")
    log(f"frozen={getattr(sys, 'frozen', False)}")
    log(f"MEIPASS={getattr(sys, '_MEIPASS', 'N/A')}")
    # ===== 診斷區塊結束 =====
    single = SingleInstance()
    
    def start_main():
        app = ProductionTrayApp()
        app.run()
        single.release()
    
    splash = SplashScreen(start_main)
    splash.root.mainloop()
# ============ 執行 ============

if __name__ == "__main__":
    main()
