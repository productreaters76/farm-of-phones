# Направление А («Без телефона») — Переносимый виртуальный Android-рантайм

Эта папка изолирует всю контейнерную инфраструктуру **Направления А (`Track A: Phone-Free`)** и не имеет ни одной общей зависимости с физическими смартфонами (`./device_agent_android/`, `./firmware/`).

## Поддерживаемые режимы на любом Linux-сервере (`Arch / Ubuntu / Debian / Rocky / ARM64`)
1. **`kvm_qemu` (`/dev/kvm` + `/dev/dri`):** аппаратно-ускоренная ВМ настоящей ОС Android с copy-on-write оверлеем `qcow2` (сброс до чистого смартфона за 3 секунды без копирования базового образа).
2. **`redroid_binder` (`nodev binder` в `/proc/filesystems`):** высокоплотный контейнерный образ Android (`ReDroid`) для серверов `x86_64` и `ARM64` (`RK3588`).
3. **`fast_sim`:** мгновенный встроенный PFDP-симулятор для быстрых smoke-тестов на легких облачных VPS без виртуализации.

## Запуск и обязательная очистка Docker (согласно разделу 4 `AGENTS.md`)

```bash
# Проверка возможностей текущего сервера:
python3 scripts/preflight_host_check.py

# Запуск изолированного стенда Направления А:
docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml up -d --build

# Обязательная полная очистка сразу после завершения отладки:
docker compose -p phonefarm-virtual -f docker-compose.phone-free.yml down -v --rmi local --remove-orphans
docker container prune -f --filter "label=com.phonefarm.managed=true"
docker image prune -f --filter "label=com.phonefarm.managed=true"
docker volume prune -f --filter "label=com.phonefarm.managed=true"
docker builder prune -f
docker system df
```
