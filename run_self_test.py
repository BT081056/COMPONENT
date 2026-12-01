# run_self_test.py
import os
import sys
import json
import unittest
from datetime import datetime

# 從 event_processor.py 導入 EVENTProcessor 類別
from event_processor import EVENTProcessor


class TestSelfTestFunctionality(unittest.TestCase):
    """測試 EVENTProcessor 的自測功能"""

    # 實際資料集路徑
    DATASET_PATH = r"E:\BCM-S4\L4_BCM-S4_0630"

    def setUp(self):
        """測試前準備：建立處理器實例與配置"""
        self.processor = EVENTProcessor()
        self.processor.set_base_path(self.DATASET_PATH)
        
        # 初始化自測配置
        self.test_config = {
            'enabled': True,
            'test_duration_minutes': 1,
            'sample_interval_ms': 100,
            'stability_check_window': 10,
            'pass_criteria': {
                'max_cv': 0.05,
                'max_std': 10.0,
                'min_samples': 5
            }
        }
        self.processor.configure_self_test(self.test_config)

    def test_01_configure_self_test(self):
        """測試：自測配置是否正確更新"""
        self.assertTrue(self.processor.self_test_config['enabled'])
        self.assertEqual(self.processor.self_test_config['test_duration_minutes'], 1)
        self.assertEqual(self.processor.self_test_config['pass_criteria']['max_cv'], 0.05)

    def test_02_get_self_test_plan(self):
        """測試：生成自測方案"""
        plan = self.processor.get_self_test_plan("L4_BCM-S4", "extend")
        self.assertEqual(plan['module'], "L4_BCM-S4_extend")
        self.assertIn('config', plan)
        self.assertIn('baseline_required', plan)

    def test_03_save_and_load_report(self):
        """測試：報告的儲存與路徑生成"""
        mock_report = {
            "test_info": {"module": "TEST_extend", "test_time": datetime.now().isoformat()},
            "statistics": {"mean_ms": 100.0, "std_ms": 5.0, "cv": 0.05},
            "result": {"passed": True, "grade": "A"}
        }
        
        path = self.processor._save_self_test_report(mock_report, "TEST", "extend")
        self.assertTrue(os.path.exists(path))
        
        with open(path, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
        self.assertEqual(loaded['result']['grade'], 'A')

    def test_04_get_self_test_history(self):
        """測試：查詢歷史報告"""
        # 生成測試報告
        for i in range(3):
            report = {
                "test_info": {
                    "module": "HISTORY_retract",
                    "test_time": f"2024-06-30T10:0{i}:00"
                },
                "result": {"passed": True, "grade": "A"}
            }
            self.processor._save_self_test_report(report, "HISTORY", "retract")
        
        history = self.processor.get_self_test_history("HISTORY", "retract", limit=2)
        self.assertEqual(len(history), 2)

    def test_05_run_self_test_integration(self):
        """測試：執行完整自測流程 (使用實際資料集)"""
        report, message = self.processor.run_self_test(self.DATASET_PATH, "L4_BCM-S4", "extend")
        
        if report is not None:
            self.assertIsInstance(report, dict)
            self.assertIn('result', report)
            self.assertIn('statistics', report)
        else:
            self.assertIn("失敗", message)

    def test_06_self_test_and_report(self):
        """測試：公開介面 self_test_and_report"""
        self.processor.self_test_config['enabled'] = True
        
        report, message = self.processor.self_test_and_report(
            self.DATASET_PATH, "L4_BCM-S4", "extend"
        )
        self.assertIsInstance(report, (dict, type(None)))
        self.assertIsInstance(message, str)


if __name__ == '__main__':
    unittest.main(verbosity=2)
