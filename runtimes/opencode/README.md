# OpenCode и compaction

29 декабря 2026 года исправление применили на HOME. Статус HOME — PASS.
Статус WORK — `WORK_ACCEPTANCE_PENDING`: на WORK исправление не применяли и не проверяли.

## причина ошибки

OpenCode начинает compaction после порога, который зависит от `compaction.buffer`.
При `"25%"` и входном лимите Qwen4 61 440 токенов порог составлял 46 080 токенов.
Сессия превышала порог, но следующий запрос compaction занимал 61 928 токенов.
В окне 65 536 токенов оставалось 3 600 токенов для ответа.

Strata 0.1.74.4 ограничивала `max_new` остатком окна вместо ошибки переполнения.
Модель сгенерировала 938 токенов ответа и 2 662 токена рассуждений.
Сервер вернул `finish_reason: length`.
OpenCode показал ошибку `Compaction summary reached the output token limit`.
llama.cpp на Ornith тоже ограничивает вывод остатком окна у границы контекста.

Лимит `limit.output` 32 768 токенов уменьшал запас. Для compaction нужен запас на ответ и рассуждения.

## рекомендуемые параметры

Задайте `compaction.buffer` = `"48%"`.
Верните исторические лимиты `limit.output` для известных ID моделей.
Порог compaction считайте как `input - 0.48 * input`, где `input = min(limit.input, limit.context)`.

| модель | `limit.context` | `limit.input` | `limit.output` | порог при 48% |
|---|---:|---:|---:|---:|
| `strata/qwen4-35b-a3b-ud-iq4_xs` | 65 536 | 61 440 | 8 192 | ≈31 949 |
| `strata/qwen4-35b-a3b-compact` | 65 536 | 57 344 | 8 192 | ≈29 819 |
| `strata/strata` | 32 768 | 28 672 | 4 096 | ≈14 909 |
| `strata/inkling-2-mini-sq-10` | 65 536 | не задан | 8 192 | ≈34 079 |
| `ornith/ornith-1.5-9b` | 131 072 | не задан | 8 192 | ≈68 157 |

Если `limit.input` не задан, используйте `limit.context`.
Исправление не меняет глубину рассуждений и не задаёт отдельный лимит рассуждений для compaction.
Модели `qwen4-35b-a3b-compact`, `strata` и `inkling-2-mini-sq-10` не проверяли повторно: сервисы не были активны.

## применение

Закройте OpenCode перед применением.
Скрипт `patch_opencode_compaction_config.py` меняет только `compaction.buffer` и `limit.output` известных пар provider/model.
Он проверяет структуру JSON перед записью и восстановлением.
Он создаёт уникальные резервные копии и временные файлы с правами `0600`.
Он использует `O_EXCL` и не перезаписывает симлинки и файлы с совпавшими именами.
Он заменяет конфигурацию и восстанавливает её через `os.replace`.
Скрипт не печатает ключи и другие значения настроек.

По умолчанию скрипт использует `~/.config/opencode/opencode.json`.
Для другого пути задайте `--path`.

Сначала выполните dry-run. Затем примените изменения и сохраните путь к резервной копии.
Параметры `--dry-run` и `--restore` взаимоисключающие.

```bash
python3 runtimes/opencode/patch_opencode_compaction_config.py --dry-run
python3 runtimes/opencode/patch_opencode_compaction_config.py
```

После применения запустите OpenCode снова.

На HOME исправление уже применено. Не изменяйте рабочую конфигурацию HOME повторно.
Повторный dry-run показывает `none (already patched)`.

На WORK перенесите скрипт согласованным способом.
Выполните dry-run, затем применение.
Проверьте, что изменились только `compaction.buffer` и `limit.output` известных моделей.
Проведите по 3 ручных и 3 автоматических цикла compaction для каждой активной модели.
Не запускайте Strata и Ornith одновременно.
Храните адреса и ключи только в локальных настройках клиента.

Если нужно вернуть исходные значения, закройте OpenCode и восстановите резервную копию.

```bash
python3 runtimes/opencode/patch_opencode_compaction_config.py --restore /path/to/backup
```

После восстановления запустите OpenCode снова.

## проверка

Запустите регрессионные тесты.

```bash
python3 -m unittest discover -s tests -v
```

[результаты 12 циклов на HOME](../../results/home/opencode-compaction/README.md)
