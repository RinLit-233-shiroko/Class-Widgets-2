import multiprocessing
import os
import sys

# Add the project root to Python path (parent directory of src)
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
sys.path.insert(0, project_root)

from src.bootstrap import (
    apply_dev_launch_options,
    apply_x11_compat_bootstrap,
    handle_version_request,
    parse_dev_launch_args,
    wait_for_process_exit,
)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.argv[1:] = wait_for_process_exit(sys.argv[1:])
    launch_options = parse_dev_launch_args()
    handle_version_request(launch_options)
    apply_dev_launch_options(launch_options)
    apply_x11_compat_bootstrap()

    from PySide6.QtWidgets import QApplication

    from src.core import AppCentral

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    instance = AppCentral()
    try:
        instance.run()
    except Exception as error:
        # 启动流程中 init() 之外的步骤出错时，也要交给崩溃处理：
        # 这样报告窗口能显示，事件循环也仍然会启动。
        instance.crash_handler.report_exception(
            type(error), error, error.__traceback__, source="startup"
        )
    app.exec()
