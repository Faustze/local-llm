# Допуск движков Muse Glimmer 1.5 на HOME

Проверка документации и доступных релизов от 2026-12-29. Целевая машина использует RTX 5070 12 GB с SM120, Ubuntu x86-64, 32 GB RAM и активным рабочим столом.

## vLLM — SKIP для текущей конфигурации HOME

Официальный рецепт поддерживает Muse Glimmer 1.5 NVFP4 на Blackwell при наличии памяти. Указаны CUDA nightly либо специализированный официальный образ `vllm/vllm-openai:muse-glimmer-15`, OpenAI-compatible endpoint, parser `muse_glimmer` для reasoning и tool calls, и DFlash2. Это применимость архитектуры, а не проверенный профиль RTX 5070. [Рецепт vLLM](https://recipes.vllm.ai/meta-models/Muse-Glimmer-1.5-30B) · [Патчи и проверенные GPU](https://vllm.ai/blog/2026-12-21-muse-glimmer-1-5.html)

Официальный NVFP4 checkpoint занимает около 17.4 GB на диске. Полный resident запуск требует больше 12 GB ещё до KV, CUDA graphs и рабочего стола. Исключение vision и размещение таблиц в RAM снижают VRAM, но официальный рецепт не подтверждает размещение 32K для этого сочетания. CPU offload возможен через UVA либо предвыборку слоёв, при этом данные неразмещённых слоёв идут через PCIe во время проходов модели. FP8 KV и chunked prefill снижают расход кэша и рабочий пик префилла. Для checkpoint и двух вариантов offload нет подтверждённого профиля с 32K и 40 tok/s на HOME. После загрузки IQ2_S отдельная копия NVFP4 оставила бы около 4 GiB на системном SSD до установки зависимостей и временных файлов. Готовый образ также требует NVIDIA Container Toolkit, которого нет на HOME. Отдельный нативный venv был бы предпочтителен при наличии подтверждённого профиля загрузки и места. Проверка является оценкой допуска, пределы CPU offload на HOME в запуске не измерялись. [Веса Meta](https://dev.meta.ai/docs/muse-glimmer/get-the-model) · [Аргументы vLLM](https://docs.vllm.ai/en/stable/configuration/engine_args/)

## Специализированные движки

| Движок | Статус | Причина |
|---|---|---|
| Sneo v0.5.2 | SKIP | Документированы Muse и локальный API. Релиз содержит Windows x64, репозиторий описывает Windows-сборку. Готовая Linux x86-64 сборка для SM120 и ограничения памяти не подтверждены. [Релиз](https://github.com/oscarsantanaarias/Sneo/releases/tag/v0.5.2) |
| glimmer-turbo-win v0.8.3 | SKIP | Готовый артефакт только Windows x64 SM86. [Релиз](https://github.com/ApatheticMioz/glimmer-turbo-win/releases/tag/v0.8.3) |
| glimmer-forge v0.3.7 | SKIP | Linux возможен из исходников с nvcc, однако опубликованная проверка Muse на Linux относится к RTX 3090/3090 Ti SM86. Подтверждения SM120 при 12 GB нет. [Репозиторий](https://github.com/ApatheticMioz/glimmer-forge) |
| Betelgeuse FQ4_G256 | SKIP | Linux и 12 GB подтверждены на SM86. Профиль Muse требует SM86 и не менее 11 600 MiB свободной VRAM при старте. [Glimmer server](https://github.com/Betelgeuse-AI/Betelgeuse/blob/main/docs/glimmer-server.md) |
| glimmer-exl3-cpp | SKIP | Native backend на RTX 5070 Ti SM120 требует сборки из исходников. Результат на 16 GB не подтверждает размещение Muse, KV и tool calling при нагрузке рабочего стола HOME с 12 GB. [Репозиторий](https://github.com/snirjhar-colab/glimmer-exl3-cpp) |
| Meta muse-inference | SKIP | Предлагает OpenCode и Linux CUDA, включая вариант NVFP4 для SM120. Опубликованная матрица для 4-bit с резидентными весами начинается с 24 GB, пригодность для 12 GB с CPU offload не подтверждена. [Репозиторий](https://github.com/meta-models/muse-inference) · [Матрица Meta](https://research.meta.ai/blog/muse-glimmer-1-5) |
| SGLang | SKIP | Meta публикует Muse с патчами и NVFP4 для Blackwell. Для того же checkpoint нет подтверждённого размещения на 12 GB с полезным контекстом и резервом. Для отдельной копии NVFP4 действует то же ограничение SSD. [Рецепт Meta](https://dev.meta.ai/docs/muse-glimmer/deploy) |
