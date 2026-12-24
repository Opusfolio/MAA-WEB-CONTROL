# 本地任务与 OCR 补丁

默认关闭。需要时手动创建项目下的 `data/resource_overrides/patches.json`（UTF-8）；不要改核心或缓存中的资源。示例仅说明格式，使用前请核对本机任务名和字段：

```json
{
  "tasks": {
    "StartUpThemes": {"preDelay": 500}
  },
  "ocr_replace_append": {
    "NumberOcrReplaceHotfix": [["^０$", "0"]]
  }
}
```

- 两项可单独使用。同一任务不要同时写入两项。`tasks` 按任务名浅合并，嵌套对象和数组整体替换。`ocr_replace_append` 的键是[核心热修复表](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/resource/tasks/hotfix/ocr_replace.json)中已有的任务名，值为 `[匹配式, 替换文本]` 列表。按完整字符串对去重，原规则在前；空替换文本有效。
- 枚举增量资源时按核心、缓存、区服、区服缓存顺序读取，最后应用本地补丁。仅输出涉及的任务到 `data/resource_overrides/resource/` 下的 `tasks/tasks.json` 和 `tasks/hotfix/ocr_replace.json`。兼容旧版 `tasks.json`；与 OCR 共用时会写入两种任务路径，因为[新版加载器](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Config/ResourceLoader.cpp)发现 `tasks/` 后会忽略根目录任务表。
- 输出目录由程序管理，不要手工放入其他资源。JSON 损坏、路径含链接、混入其他文件或写入失败时会告警并跳过本次覆盖，不回退到旧输出。补丁文件不存在时不生成、不清理、不加载覆盖目录。
- 仅使用可信补丁；程序不验证所有 MaaCore 字段或正则语义。输出目录由各区服共用，请勿并发切服加载。修改或移除补丁后，在任务停止时重启服务以清除核心内存中的旧任务。
