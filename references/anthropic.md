# какие идеи проверить локально

[Opus 5.6](https://platform.claude.com/docs/en/models/opus-5-6/overview) описывает длительную работу над сложными задачами. [Sonnet 5.6](https://platform.claude.com/docs/en/models/sonnet-5-6/overview) ориентирован на задачи с чёткими границами. у обеих моделей базовый режим medium.

для [выбора модели](../experiments/model-routing.md) проверим, помогает ли такое разделение на HOME. отдельно сравним [параллельные проверки](../experiments/parallel-tools.md) и [самостоятельность](../benchmarks/autonomy.md). уменьшение числа вопросов полезно только при сохранении правильных остановок.

Claude Code, учётная запись Anthropic и запросы к API для этих опытов не нужны. результаты для Claude нельзя автоматически переносить на другие модели.
