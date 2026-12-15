# Автоматизация на сервере

## Что перенесено

Все регулярные задачи вынесены с локального компьютера на VPS:

- сбор ВК;
- концерты (Kassir, QuickTickets, афиши учреждений);
- HTML-агрегаторы;
- проверка дублей;
- очередь проверок источников из админки;
- мониторинг;
- дайджест;
- push-напоминания;
- отчёты площадкам.

Кино уже работало на сервере отдельным таймером `afisha-cinema.timer`.

## Где что лежит

| Что | Путь |
|---|---|
| скрипты автоматизации | `/opt/afisha-automation/tools` |
| выходы, кэш, логи | `/opt/afisha-automation/tools/out` |
| общий запускатель | `/opt/afisha-automation/tools/run_automation.sh` |
| переменные окружения | `/etc/afisha/automation.env` |
| аналитический токен | `/etc/afisha/analytics.env` |
| расписание | `/etc/cron.d/afisha-automation` |
| публичные данные | `/var/www/afisha/data` |
| данные админки | `/opt/afisha-admin/out` |

## Как запускать вручную

```bash
runuser -u www-data -- /opt/afisha-automation/tools/run_automation.sh concerts
runuser -u www-data -- /opt/afisha-automation/tools/run_automation.sh vk
runuser -u www-data -- /opt/afisha-automation/tools/run_automation.sh aggregators
runuser -u www-data -- /opt/afisha-automation/tools/run_automation.sh dedupe
```

Логи: `/opt/afisha-automation/tools/out/cron-<задача>.log`.

## Особенности

- **ВКонтакте** собирается публично через headless Chrome, без входа в аккаунт. Локальный Chrome с сессией для этого больше не нужен.
- **Встречи ВК из вкладки «Афиша».** `tools/vk_events_parse.mjs` получает список встреч сообществ через публичный веб-интерфейс ВК, открывает каждую встречу и передаёт текст в `vk_to_drafts`. Это нужно барам: концерты у них часто созданы как отдельные встречи, а не посты стены.
- **Серии дат.** Если в описании встречи указано несколько дат («18, 19, 25 и 26 декабря»), создаётся отдельный черновик на каждую дату.
- **Дедупликация импорта.** Если два поста ведут к одному событию на ту же дату и площадку, админка сравнивает нормализованный текст описания и не добавляет второй черновик, даже когда заголовки у постов разные. Общее правило `event_rules.is_duplicate` используется всеми сборщиками: ВК, агрегаторами, билетными источниками, ProSchools и QuickTickets.
- **OCR** на сервере работает через Tesseract (`tesseract-ocr` + русский язык), а не через Windows OCR.
- **Chrome** установлен в `/usr/bin/google-chrome`, используется headless-режим.
- **Node** для WebSocket и QuickTickets установлен в `/opt/node22`.
- **QuickTickets** отдаёт страницы через DDoS-Guard. С сервера IP может получать защитную страницу вместо расписания. Поэтому для Гулливера добавлен резервный источник **ProSchools** (`src-proschools-gulliver`): он собирает опубликованные сеансы с `pro-schools.ru` и входит в группу «Билетные сайты». Дубли с QuickTickets отсекаются общими правилами.
- **QuickTickets вручную с компьютера.** Задачи Windows для QuickTickets нет. Когда нужно обновить QuickTickets, запустите на компьютере `tools/quicktickets-manual.cmd`: команда сама поставит задание с меткой `local` и выполнит его. Кнопка «Проверить» в админке тоже ставит такое задание, но без ручного запуска оно ждёт. После проверки запустите `tools/apply-server-changes.cmd` — сервер пересоберёт публичную афишу. Если компьютер не используется, автономные сеансы Гулливера обновляет ProSchools.
- **Сервер не запускает браузер QuickTickets.** В `run_automation.sh` установлена переменная `AFISHA_SKIP_QUICKTICKETS=1`: на VPS QuickTickets не собирается, чтобы не перегружать 1 ГБ RAM и не упираться в DDoS-Guard. Резерв ProSchools работает без браузера.
- **Проверка всех источников** дополнительно создаёт отдельное задание QuickTickets для компьютера.
- **Локальные задачи Windows** отключены. `tools/fix-tasks.cmd` теперь только выключает их.
- Старые `.cmd`-обёртки на компьютере оставлены для ручной отладки, но по расписанию не работают.

## Проверка

- `/opt/afisha-automation/tools/run_automation.sh` — единая точка входа;
- `/etc/cron.d/afisha-automation` — расписание;
- `/opt/afisha-admin/out/source-groups.json` — группы правил источников;
- `tools/check_project.py` на локальной копии проверяет файлы, API и структуру проекта.
