---
name: Schedule conflicts and unplaced events
description: Inspect and report schedule conflicts, hard-constraint violations and unplaced events with reasons
---
# Выявление конфликтов расписания и неразмещённых мероприятий

## Процедура
1. Вызовите `POST /api/conflicts/scan` (роль: организатор) или прочитайте `app/services/scheduling.py:find_conflicts_for_schedule`.
2. Конфликты проверяются по видам: недоступность/отсутствие площадки, вместимость, выход за окно фестиваля, пересечение на площадке с учётом саундчека, конфликт исполнителя, перегрузка ресурсов (пиковая одновременная занятость), превышение регистраций.
3. Неразмещённые мероприятия (`status = unplaced`) выводятся отдельно с причинами из `app/services/algorithm.py:_why_unplaceable`; частичное расписание никогда не выдаётся за полное.
4. Для построения/проверки расписания используйте `POST /api/schedule/generate` и проверьте, что все значения `violations` равны нулю.

Ключевые модули: `app/services/scheduling.py`, `app/services/algorithm.py`, `app/services/bridge.py`.
