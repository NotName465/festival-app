---
name: Schedule page filters
description: Verify the schedule page with venue and date filtering in the web UI
---
# Страница расписания с фильтрацией

## Процедура
1. Откройте `GET /schedule` и `GET /schedule?venue_id=1&date=2026-07-10`.
2. Убедитесь, что фильтры по площадке (`venue_id`) и дате (`date`, формат `YYYY-MM-DD`) применяются на сервере и сохраняются в выбранных элементах формы.
3. Проверьте отображение: запланированные мероприятия, блок конфликтов (если есть), блок неразмещённых мероприятий с причинами.
4. Шаблон: `app/templates/schedule.html`, обработчик: `app/main.py:schedule_page`.

Кнопки записи посетителя доступны только роли `visitor`; права проверяются на сервере.
