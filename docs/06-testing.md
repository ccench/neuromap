# 6. Тестирование

## Виды тестирования
| Вид | Как | Результат |
|---|---|---|
| Модульное | pytest: `test_importers.py`, `test_topics_graph.py` (без Flask и БД) | пройдено |
| Интеграционное | pytest + Flask test client: `test_web.py`, база из `TEST_DATABASE_URL` | пройдено на SQLite и PostgreSQL |
| Системное | Playwright в браузере: `tests/system` (`uv run pytest -m system`) | 5 из 5 |
| Регрессионное | весь набор в CI на каждый push | настроено (этап 7) |
| Нагрузочное | locust, 20 пользователей, 1 минута, gunicorn + PostgreSQL | без ошибок |
| Безопасность | bandit, pip-audit, чек-лист ниже | без замечаний |
| Приёмочное | чек-лист ниже, проводит человек | не проводилось |
| Юзабилити | 3 задания для пользователя ниже | не проводилось |

## Трассировка требований
| Требование | Тесты |
|---|---|
| F1 Вход и регистрация | test_register_validation, test_password_hashed_and_lockout, test_login_ok_and_safe_next, test_register_and_wrong_login (system) |
| F2 Мои нейросети | test_upload_sources_and_reupload_without_duplicates, test_upload_and_graph_main_scenario (system) |
| F3 Загрузка | test_upload_wrong_provider_and_bad_file, test_upload_too_large, test_read_upload_rejects_bad_inputs, test_zip_bomb_rejected |
| F4 ChatGPT | test_chatgpt_main_branch_and_attachments, test_chatgpt_without_current_node_takes_latest_leaf, test_chatgpt_image_part_is_attachment, test_read_upload_zip_prefers_conversations_and_merges_parts |
| F5 Claude | test_claude_messages_and_files_dedup, test_samples[claude] |
| F6 DeepSeek / универсальный | test_generic_deepseek_api_shape_and_hash_id, test_generic_skips_empty_chats, test_deepseek_and_claude_import |
| F7 Повторная загрузка | test_upload_sources_and_reupload_without_duplicates |
| F8 Темы | test_cluster_edge_cases, test_cluster_separates_obvious_topics, test_cluster_is_deterministic |
| F9 Граф | test_graph_by_topic_shared_file_links_chats, test_graph_by_month_and_date_filter, test_layouts_search_and_filters (system) |
| F10 Карточка узла | test_graph_api_and_chat_card, test_upload_and_graph_main_scenario (system) |
| F11 Поиск и фильтры | test_graph_by_month_and_date_filter, test_layouts_search_and_filters (system) |
| F12 Удаление и изоляция | test_delete_cascades, test_foreign_chat_is_404 |

## Результаты
```
uv run pytest            → 38 passed (SQLite и PostgreSQL 16)
uv run pytest -m system  → 5 passed
```
**Нагрузка** (locust, 20 пользователей, 1 мин, gunicorn 2×8 потоков, PostgreSQL):
1003 запроса, 0 ошибок, медиана 8 мс, 95% — до 15 мс (вход — около 230 мс из-за
намеренно медленного хэширования пароля scrypt).
**Импорт** 1000 чатов: разбор 0,05 с, запись и пересчёт тем ≈1 с (требование — до 30 с).

## Безопасность
| Проверка | Подтверждение |
|---|---|
| bandit по `neuromap` | 0 замечаний |
| pip-audit по зависимостям из uv.lock | уязвимостей нет |
| CSRF во всех формах | test_csrf_enforced (POST без токена → 400) |
| Пароли хэшем scrypt | test_password_hashed_and_lockout |
| Перебор пароля | 5 ошибок → блокировка 5 минут (тот же тест) |
| Чужие данные → 404 | test_foreign_chat_is_404 |
| Открытый редирект после входа | test_login_ok_and_safe_next |
| Zip-бомба, лимит 50 МБ | test_zip_bomb_rejected, test_upload_too_large |
| Заголовки (CSP, X-Frame-Options) | test_security_headers; CSP запрещает eval — это подтвердили системные тесты |
| XSS | текст чатов выводится через textContent и Jinja-экранирование, innerHTML не используется |
| Журналы без текстов чатов | JsonFormatter пишет только метод, путь, код, время, user_id |

## Найденные дефекты
1. **Повторная загрузка на SQLite помечала все чаты изменёнными.** SQLite не хранит часовой
   пояс, сравнение дат было неверным. Исправлено сравнением в UTC; тест повторной загрузки.
2. **KMeans при повторяющихся текстах давал меньше кластеров, чем просили** (предупреждение
   ConvergenceWarning, «пустые» темы). Исправлено: перебор числа тем останавливается.
3. **Раскладка «Сеть» была нечитаемой** (cose, затем fcose сжимали граф в узкую полосу).
   Заменена собственной радиальной расстановкой; проверено по скриншотам.
4. **Горизонтальная прокрутка на ширине 360 px.** Исправлена вёрстка; системный тест
   test_mobile_width_has_no_horizontal_scroll.

## Приёмочный чек-лист (заполняет человек)
- [ ] Зарегистрироваться и войти
- [ ] Загрузить свою настоящую выгрузку ChatGPT или Claude
- [ ] Темы на графе соответствуют реальным темам переписки
- [ ] Клик по чату показывает верные даты и файлы
- [ ] Повторная загрузка той же выгрузки не создаёт дублей
- [ ] Удаление данных нейросети работает

## Юзабилити (задания для пользователя, отметки заполняет наблюдатель)
- [ ] Найти чат, к которому был прикреплён определённый файл (время: ___)
- [ ] Определить, в каком месяце было больше всего чатов (время: ___)
- [ ] Понять без подсказки, как получить выгрузку DeepSeek (да/нет: ___)

## Ограничения тестирования
Проверка шла на вымышленных выгрузках, собранных по описаниям форматов. Реальные выгрузки
могут содержать поля, которых нет в демоданных; первым делом проверить на настоящем архиве.
