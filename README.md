# Local LLM

на домашнем ПК с RTX 5070 две модели прошли все 15 запусков каждая. какая из них быстрее справилась с задачами? в [сводке по 75 запускам](results/home/coding-v1/README.md) есть результаты тестов, но нет времени решения. поэтому в следующих сериях будем измерять и скорость генерации, и время от первого запроса до прохождения тестов.

## цель

локальные модели самостоятельно выполняют большинство повседневных задач разработки. Codex оставляем для архитектуры, сложных исследований и критической приёмки.

первый шаг — [сравнить режимы размышлений](benchmarks/reasoning.md) на B01–B05. затем проверить [самостоятельность](benchmarks/autonomy.md) и [восстановление после ошибок](benchmarks/failure-recovery.md). прогресс оцениваем по [доле проверенных локальных решений](benchmarks/agent-efficiency.md). это план исследований.

| задача | приоритет | эксперимент | подготовка |
|---|---|---|---|
| [#18](https://github.com/Faustze/local-llm/issues/18) | P1 | [когда повышать глубину размышлений](experiments/adaptive-reasoning.md) | 3 ч |
| [#19](https://github.com/Faustze/local-llm/issues/19) | P1 | [как выбрать локальную модель по типу задачи](experiments/model-routing.md) | 3 ч |
| [#20](https://github.com/Faustze/local-llm/issues/20) | P1 | [сколько времени экономит параллельный запуск проверок](experiments/parallel-tools.md) | 2 ч |
| [#21](https://github.com/Faustze/local-llm/issues/21) | P1 | [сколько контекста нужно для решения задачи](experiments/context-sizing.md) | 3 ч |
| [#22](https://github.com/Faustze/local-llm/issues/22) | P1 | [может ли агент сам обнаружить и исправить ошибку](experiments/self-verification.md) | 3 ч |
| [#23](https://github.com/Faustze/local-llm/issues/23) | P2 | [помогают ли агенту проверенные решения прошлых задач](experiments/agent-memory.md) | 4 ч |
| [#24](https://github.com/Faustze/local-llm/issues/24) | P2 | [как агент продолжает работу после прерывания](experiments/long-running-agents.md) | 4 ч |
| [#25](https://github.com/Faustze/local-llm/issues/25) | P2 | [один исполнитель или несколько на одной серии задач](experiments/multi-agent.md) | 4 ч |

## где запускать модели

| машина | роль | документация |
|---|---|---|
| [HOME](machines/home/README.md) | локальный запуск на RTX 5070 12 ГБ | [настройки Qwen4](machines/home/strata-qwen4.json) |
| [WORK](machines/work/README.md) | удалённый клиент OpenCode | проверка связи с HOME |
| [AI Server](machines/ai-server/README.md) | сервер с несколькими GPU в планах | подготовка к первому замеру |

## эксперименты

- [llama.cpp на HOME. параметры Muse и Ornith](runtimes/llama-cpp/README.md)
- [сколько времени Muse тратит на длинный запрос](results/home/llama-cpp-2026-12-19/README.md)
- [12 циклов compaction OpenCode на HOME](results/home/opencode-compaction/README.md)
- [планы экспериментов](https://github.com/Faustze/local-llm/issues/)
- [модели и варианты весов](models/README.md)
- [Strata и OpenCode](runtimes/strata/README.md)
- [OpenCode и compaction](runtimes/opencode/README.md)
- [методика сравнения](benchmarks/README.md)
- [план эксперимента с Muse, LoRA и DFlash-2](experiments/muse-dflash.md)

## где вести задачи

в [issues](https://github.com/Faustze/local-llm/issues) собираем вопросы о моделях, движках, железе и методике сравнения. сюда же добавляем код для воспроизведения опытов и обезличенные результаты. для нового замера укажите машину, контрольную конфигурацию и критерий успеха.

за запуск сервисов, переключение моделей и откат отвечает `strata-remote`. правила работы агентов, доступ к инструментам и приёмку интеграций ведём в `engineering-workbench`. редакционные тесты, тексты и решения о публикации остаются в `ai-independent`. если результат нужен в другом проекте, оставьте там ссылку на эксперимент.

## как добавить машину

скопируйте [шаблон](machines/template.md) в `machines/<id>/README.md`. укажите, какое железо установлено и где работает модель. рядом сохраните параметры каждой связки движка и модели. если конфигурация изменилась, укажите в отчёте SHA коммита с настройками конкретного запуска.

инструкции для движков хранятся в `runtimes/`, методика замеров в `benchmarks/`, отчёты в `results/<id>/<эксперимент>/`. при удалённом запуске укажите обе машины. скорость генерации измеряйте на сервере, задержку до первого токена на клиенте.

перед публикацией проверьте список файлов и diff. оставьте на своей машине веса, ключи, адреса узлов, настройки доступа, полные логи и приватные задания.
