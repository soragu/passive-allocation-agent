"""定投计划每日检查入口（手动或 Windows 计划任务调用）。

用法：
    python src/plan_run.py            # 检查并按需推送
    python src/plan_run.py --no-push  # 只落库新建议，不推送
"""
from daily import main

if __name__ == "__main__":
    raise SystemExit(main())
