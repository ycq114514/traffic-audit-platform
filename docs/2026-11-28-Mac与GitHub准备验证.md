# Mac 与 GitHub 版本整理验证

日期：2026-11-28（Asia/Hong_Kong）。

- 从当前“科技立项”目录复制前后端源码，保留原有项目目录。
- 上传版本排除真实 `.env`、API 密钥、数据库、上传日志、原始审计报告、node_modules 和 Windows 虚拟环境。保留明确的配置模板及合成示例日志。
- 已核对前端 src 文件与原目录逐字节一致，后端核心 API 源码一致。
- Mac 三个启动入口使用 LF，并通过 Git Bash 的 Bash 语法检查。Git 中设置可执行位；首次运行各自在本机重建依赖。
- 后端自动化测试：**69 passed, 1 skipped，耗时 23.75 秒**。跳过的是 Windows 批处理实际启动检查，因为这个干净副本没有 Windows Python 环境。
- Git staged diff 通过空白检查，真实本地 API Key 与待上传文件进行内容比对，未发现该密钥。
- 当前没有实际 Mac 设备，尚未验证 macOS 依赖安装或端到端启动。
- 本地 Git 提交、上传 GitHub 和在 Mac 运行是独立状态；本记录不证明 GitHub 已完成上传。是否上传成功以远程仓库和提交校验结果为准。
