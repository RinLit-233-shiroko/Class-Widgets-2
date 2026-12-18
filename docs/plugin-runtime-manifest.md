# 插件运行时依赖清单

主程序构建流程在 PyInstaller 构建、清理完成后运行 [`scripts/generate_plugin_runtime_manifest.py`](../scripts/generate_plugin_runtime_manifest.py)，生成 `plugin-runtime.json`。

## 生成与发布

脚本只把同时满足以下条件的发行版写入 `provides`：

- 属于主程序 `[project].dependencies` 的完整运行时闭包；
- 其顶层模块存在于实际 PyInstaller `PYZ` 或 `dist` 产物中。

开发虚拟环境里的工具和未进入产物的包不会写入。

Windows 清单放在 `dist/Class Widgets 2/plugin-runtime.json`，macOS 放在 `.app/Contents/Resources/plugin-runtime.json`，同时作为 Release 资产 `plugin-runtime-<OS>-<ARCH>.json` 上传。SDK 默认读取最新两个正式版和两个预发布版的同平台清单。

## 清单示例

```json
{
  "schema": 1,
  "kind": "class-widgets-2-plugin-runtime",
  "host_version": "2.0.1.0",
  "plugin_api_version": "0.7.0",
  "python": {"implementation": "cpython", "version": "3.12", "platform": "win32", "machine": "amd64"},
  "provides": {
    "requests": {"version": "2.34.2", "top_level": ["requests"]}
  }
}
```

`provides` 使用规范化发行版名，`python` 用于匹配打包环境。SDK 只排除可用清单中同名同版本的包；最新正式版无清单时回退完整打包。
