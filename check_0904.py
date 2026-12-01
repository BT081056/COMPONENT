import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import datetime
import json
import os


class AlarmApp:
    def __init__(self, root):
        self.root = root
        self.root.title("鬧鐘管理器")
        self.root.geometry("450x500")
        self.root.resizable(False, False)

        # 鬧鐘列表: {"hour": int, "minute": int, "enabled": bool, "triggered_on_date": str}
        self.alarms = []
        self.next_id = 1
        self.alarm_thread = None
        self.running = True

        # 加載已保存的鬧鐘
        self.load_alarms()
        # 構建主頁
        self.build_home_page()
        # 定期保存狀態
        self.update_status()

        # 窗口關閉處理
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
    # ==================== 主頁（只讀清單）====================
    def build_home_page(self):
        """构建主页界面"""
        # 创建主页 Frame
        self.home_frame = tk.Frame(self.root)
        self.home_frame.pack(fill="both", expand=True)

        # 标题
        tk.Label(self.home_frame, text="我的鬧鐘", font=("Arial", 18, "bold")).pack(pady=(20, 10))

        # 创建闹钟列表显示标签（放在 home_frame 内部）
        self.main_list_label = tk.Label(
            self.home_frame,
            text="無鬧鐘",
            font=("Arial", 14),
            fg="blue"
        )
        self.main_list_label.pack(pady=20)

        # 其他按钮
        tk.Button(
            self.home_frame,
            text="配置鬧鐘",
            font=("Arial", 12),
            command=self.show_config_page
        ).pack(pady=10)

        # 添加闹钟按钮
        tk.Button(
            self.home_frame,
            text="添加鬧鐘",
            font=("Arial", 12),
            command=self.show_config_page
        ).pack(pady=5)

        # 退出按钮
        tk.Button(
            self.home_frame,
            text="退出",
            font=("Arial", 12),
            command=self.root.quit
        ).pack(pady=10)


    # ==================== 配置頁（增減與管理）====================
    def build_config_page_in_window(self, window):
        """在独立窗口中构建配置页"""
        # 创建主 Frame 挂载到独立窗口
        config_frame = tk.Frame(window)
        config_frame.pack(fill="both", expand=True)

        # 标题与返回 (返回按钮改为关闭窗口)
        tk.Label(config_frame, text="配置鬧鐘", font=("Arial", 16, "bold")).pack(pady=(20, 10))
        tk.Button(config_frame, text="關閉", font=("Arial", 10), command=window.destroy).pack(pady=(0, 10))

        # --- 添加鬧鐘區域 ---
        add_frame = tk.LabelFrame(config_frame, text="添加新鬧鐘", font=("Arial", 11))
        add_frame.pack(pady=10, padx=20, fill="x")

        # 时间选择 (保持原有逻辑，变量 self.hour_var 等仍属于 AlarmApp 实例)
        time_frame = tk.Frame(add_frame)
        time_frame.pack(pady=5)
        tk.Label(time_frame, text="小時：", font=("Arial", 10)).pack(side="left")
        self.hour_var = tk.IntVar(value=8)
        tk.Spinbox(time_frame, from_=0, to=23, textvariable=self.hour_var, width=5, state="readonly", justify="center").pack(side="left", padx=5)

        tk.Label(time_frame, text="分鐘：", font=("Arial", 10)).pack(side="left", padx=(20, 0))
        self.minute_var = tk.IntVar(value=0)
        tk.Spinbox(time_frame, from_=0, to=59, textvariable=self.minute_var, width=5, state="readonly", justify="center").pack(side="left", padx=5)

        tk.Button(add_frame, text="添加", font=("Arial", 10), command=self.add_alarm).pack(pady=5)

        # --- 管理現有鬧鐘區域 ---
        manage_frame = tk.LabelFrame(config_frame, text="管理現有鬧鐘 (含已停用)", font=("Arial", 11))
        manage_frame.pack(pady=10, padx=20, fill="both", expand=True)

        tree_frame = tk.Frame(manage_frame)
        tree_frame.pack(fill="both", expand=True, padx=5, pady=5)

        self.config_tree = ttk.Treeview(
            tree_frame, columns=("time", "status"), show="headings", height=6
        )
        self.config_tree.heading("time", text="設定時間")
        self.config_tree.heading("status", text="狀態")
        self.config_tree.column("time", width=150, anchor="center")
        self.config_tree.column("status", width=150, anchor="center")

        config_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.config_tree.yview)
        self.config_tree.configure(yscrollcommand=config_scrollbar.set)
        self.config_tree.pack(side="left", fill="both", expand=True)
        config_scrollbar.pack(side="right", fill="y")

        # 操作按鈕
        action_frame = tk.Frame(manage_frame)
        action_frame.pack(pady=10)
        tk.Button(action_frame, text="刪除選中", font=("Arial", 10), command=self.delete_selected_alarm).pack(side="left", padx=10)
        tk.Button(action_frame, text="切換狀態", font=("Arial", 10), command=self.toggle_alarm_status).pack(side="left", padx=10)

        tk.Label(manage_frame, text="（此列表包含所有鬧鐘）", font=("Arial", 9), fg="gray").pack(pady=(0, 5))

        self.refresh_config_list()

    
    def build_config_page(self):
        """構建配置頁"""
        self.config_frame = tk.Frame(self.root)

        # 標題與返回
        tk.Label(self.config_frame, text="配置鬧鐘", font=("Arial", 16, "bold")).pack(pady=(20, 10))
        tk.Button(self.config_frame, text="返回主頁", font=("Arial", 10), command=self.show_home_page).pack(pady=(0, 10))

        # --- 添加鬧鐘區域 ---
        add_frame = tk.LabelFrame(self.config_frame, text="添加新鬧鐘", font=("Arial", 11))
        add_frame.pack(pady=10, padx=20, fill="x")

        # 時間選擇 (禁止手動輸入)
        time_frame = tk.Frame(add_frame)
        time_frame.pack(pady=5)

        tk.Label(time_frame, text="小時：", font=("Arial", 10)).pack(side="left")
        self.hour_var = tk.IntVar(value=8)
        tk.Spinbox(time_frame, from_=0, to=23, textvariable=self.hour_var, width=5, state="readonly", justify="center").pack(side="left", padx=5)

        tk.Label(time_frame, text="分鐘：", font=("Arial", 10)).pack(side="left", padx=(20, 0))
        self.minute_var = tk.IntVar(value=0)
        tk.Spinbox(time_frame, from_=0, to=59, textvariable=self.minute_var, width=5, state="readonly", justify="center").pack(side="left", padx=5)

        tk.Button(add_frame, text="添加", font=("Arial", 10), command=self.add_alarm).pack(pady=5)

        # --- 管理現有鬧鐘區域 ---
        manage_frame = tk.LabelFrame(self.config_frame, text="管理現有鬧鐘 (含已停用)", font=("Arial", 11))
        manage_frame.pack(pady=10, padx=20, fill="both", expand=True)

        # 列表 (顯示所有，包含已停用，無編號)
        tree_frame = tk.Frame(manage_frame)
        tree_frame.pack(fill="both", expand=True, padx=5, pady=5)

        self.config_tree = ttk.Treeview(
            tree_frame, columns=("time", "status"), show="headings", height=6
        )
        self.config_tree.heading("time", text="設定時間")
        self.config_tree.heading("status", text="狀態")
        self.config_tree.column("time", width=150, anchor="center")
        self.config_tree.column("status", width=150, anchor="center")

        config_scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.config_tree.yview)
        self.config_tree.configure(yscrollcommand=config_scrollbar.set)
        self.config_tree.pack(side="left", fill="both", expand=True)
        config_scrollbar.pack(side="right", fill="y")

        # 操作按鈕
        action_frame = tk.Frame(manage_frame)
        action_frame.pack(pady=10)
        tk.Button(action_frame, text="刪除選中", font=("Arial", 10), command=self.delete_selected_alarm).pack(side="left", padx=10)
        tk.Button(action_frame, text="切換狀態", font=("Arial", 10), command=self.toggle_alarm_status).pack(side="left", padx=10)

        tk.Label(manage_frame, text="（此列表包含所有鬧鐘）", font=("Arial", 9), fg="gray").pack(pady=(0, 5))

        self.refresh_config_list()

    # ==================== 頁面切換 ====================
    def show_home_page(self):
        self.config_frame.pack_forget()
        self.refresh_alarm_list()
        self.home_frame.pack(fill="both", expand=True)

    def show_config_page(self):
        config_window = tk.Toplevel(self.root)
        config_window.title("配置鬧鐘")
        config_window.geometry("450x600")
        config_window.resizable(False, False)
        
        # 定义局部关闭函数
        def on_close():
            self.refresh_alarm_list()
            config_window.destroy()
            
        config_window.protocol("WM_DELETE_WINDOW", on_close)
        self.build_config_page_in_window(config_window)


    # ==================== 邏輯操作 ====================
    def add_alarm(self):
        """添加新闹钟"""
        hour = self.hour_var.get()
        minute = self.minute_var.get()
        
        # 创建闹钟数据
        alarm = {
            "id": self.next_id,
            "hour": hour,
            "minute": minute,
            "enabled": True
        }
        
        self.alarms.append(alarm)
        self.next_id += 1
        
        # 保存到文件
        self.save_alarms()
        
        # 刷新配置窗口的列表
        self.refresh_config_list()
        
        # 关键：刷新主页显示
        self.refresh_alarm_list()


    def delete_selected_alarm(self):
        """删除选中的闹钟"""
        selected = self.config_tree.selection()
        if not selected:
            messagebox.showwarning("警告", "請先選擇要刪除的鬧鐘")
            return
        
        # 获取选中的闹钟 ID
        item = self.config_tree.item(selected[0])
        alarm_id = item["values"][0]  # 假设第一列是 ID
        
        # 删除闹钟
        self.alarms = [a for a in self.alarms if a["id"] != alarm_id]
        
        # 保存到文件
        self.save_alarms()
        
        # 刷新配置窗口列表
        self.refresh_config_list()
        
        # 刷新主页显示
        self.refresh_alarm_list()

    def toggle_alarm_status(self):
        """切换闹钟状态"""
        selected = self.config_tree.selection()
        if not selected:
            messagebox.showwarning("警告", "請先選擇要切換狀態的鬧鐘")
            return
        
        # 获取选中的闹钟 ID
        item = self.config_tree.item(selected[0])
        alarm_id = item["values"][0]  # 假设第一列是 ID
        
        # 切换状态
        for alarm in self.alarms:
            if alarm["id"] == alarm_id:
                alarm["enabled"] = not alarm["enabled"]
                break
        
        # 保存到文件
        self.save_alarms()
        
        # 刷新配置窗口列表
        self.refresh_config_list()
        
        # 刷新主页显示
        self.refresh_alarm_list()


    # ==================== 列表刷新 ====================
    def refresh_alarm_list(self):
        """刷新主页闹钟列表，格式为 08:30, 09:00（最多3个）"""
        # 过滤出已启用的闹钟
        enabled_alarms = [alarm for alarm in self.alarms if alarm.get("enabled", False)]
        
        # 只取前3个
        display_alarms = enabled_alarms[:3]
        
        # 提取时间字符串并格式化为 "HH:MM"
        time_list = []
        for alarm in display_alarms:
            # 使用 hour 和 minute 字段
            time_str = f"{alarm['hour']:02d}:{alarm['minute']:02d}"
            time_list.append(time_str)
        
        display_text = ", ".join(time_list)
        
        # 更新显示（确保 main_list_label 已存在）
        if hasattr(self, 'main_list_label'):
            self.main_list_label.config(text=display_text if display_text else "無鬧鐘")
        else:
            print("警告：main_list_label 未创建")
    def refresh_config_list(self):
        """配置頁：顯示所有鬧鐘 (含已停用)，無編號"""
        for item in self.config_tree.get_children():
            self.config_tree.delete(item)
        
        for alarm in sorted(self.alarms, key=lambda x: (x["hour"], x["minute"])):
            status = "已啟用" if alarm["enabled"] else "已停用"
            self.config_tree.insert("", "end", values=(
                f"{alarm['hour']:02d}:{alarm['minute']:02d}",
                status
            ))

    # ==================== 後台檢查 ====================
    def check_alarms(self):
        while self.running:
            try:
                now = datetime.datetime.now()
                current_h, current_m = now.hour, now.minute
                current_date = str(now.date())

                for alarm in self.alarms:
                    if not alarm["enabled"]:
                        continue
                    
                    if alarm["hour"] == current_h and alarm["minute"] == current_m:
                        if alarm.get("triggered_on_date") != current_date:
                            alarm["triggered_on_date"] = current_date
                            # 在主線程彈窗
                            self.root.after(0, lambda a=alarm: self.trigger_alarm(a))
                
                time.sleep(10) # 每10秒檢查一次，提高響應度
            except Exception as e:
                print(f"Error: {e}")
                time.sleep(10)

    def trigger_alarm(self, alarm):
        messagebox.showwarning("鬧鐘提醒", f"時間到了！\n{alarm['hour']:02d}:{alarm['minute']:02d}")

    def update_status(self):
        self.save_alarms()
        self.root.after(60000, self.update_status)

    def save_alarms(self):
        try:
            with open("alarms_data.json", "w", encoding="utf-8") as f:
                json.dump(self.alarms, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"Save Error: {e}")

    def load_alarms(self):
        try:
            if os.path.exists("alarms_data.json"):
                                
                with open("alarms_data.json", "r", encoding="utf-8") as f:
                    data = json.load(f)
                    #alert_times = data.get("app_config", {}).get("alert_times", "")
                    if isinstance(data, list):
                        self.alarms = data
                        # 確保舊數據有 triggered_on_date 字段
                        for a in self.alarms:
                            if "triggered_on_date" not in a:
                                a["triggered_on_date"] = None
                    else:
                        self.alarms = []
            else:
                # 沒有保存文件，創建默認鬧鐘
                self.alarms = [
                    {"hour": 7, "minute": 30, "enabled": True, "triggered_on_date": None},
                    {"hour": 19, "minute": 30, "enabled": True, "triggered_on_date": None}
                ]
                self.next_id = 3
                self.save_alarms()
        except Exception as e:
            print(f"Load Error: {e}")
            self.alarms = []

    def on_close(self):
        self.running = False
        self.save_alarms()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = AlarmApp(root)
    root.mainloop()
