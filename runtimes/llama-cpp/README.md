# llama.cpp на HOME

19 декабря 2026 года Muse Glimmer 1.5 30B запускали через `llama-server` с файлом `Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf`. в [журнале замеров](../../results/home/llama-cpp-2026-12-19/README.md) этим запускам соответствуют метки `muse16` и `muse64`.

## общие параметры Muse

ниже приведены фрагменты аргументов из команд запуска. путь к модели, адрес сервера и настройки доступа зависят от машины.

```text
--alias muse-glimmer-1.5-30b
--threads 8
--threads-batch 16
--flash-attn on
--cache-type-k q8_0
--cache-type-v q8_0
--parallel 1
--jinja
--temp 1.0
--top-p 0.95
--top-k 64
```

## что менялось

| параметр | muse16 | muse64 |
|---|---|---|
| окно | `--ctx-size 16384` | `--ctx-size 65536` |
| размещение слоёв | `--n-gpu-layers 32` | `--fit on --fit-target 1024` |
| рассуждения | явные флаги в команде отсутствуют | `--reasoning on --reasoning-effort low --reasoning-budget 512 --no-reasoning-preserve` |

число слоёв в команде задаёт желаемое размещение. при повторе проверьте фактическое распределение по журналу загрузки. версия сборки для каждой команды требует сверки. в этих командах нет Fable LoRA и DFlash-2.

## Ornith

в проверке Go использовали ID `ornith/ornith-1.5-9b` в OpenCode. в CSV этот запуск обозначен как `ornith`. параметры Muse к нему не относятся.

при повторе сохраните версию llama.cpp, хеш весов, параметры запуска, фактическое заполнение окна и причину завершения каждого ответа. [как сравнивать результаты](../../benchmarks/README.md)
