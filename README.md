<!-- mcp-name: io.github.atomno-mcp/mcp-fssp -->

# mcp-fssp

MCP-клиент для поиска исполнительных производств и сведений о розыске должников ФССП.
Поддерживает подключение по MCP к Cursor, Claude Desktop и другим помощникам.

Russian bailiff proceedings lookup for MCP clients with configured access.

[![PyPI](https://img.shields.io/pypi/v/atomno-mcp-fssp.svg)](https://pypi.org/project/atomno-mcp-fssp/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-server-blue)](https://modelcontextprotocol.io)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

## Доступ к данным

**Новые подключения к размещённой услуге Atomno для ФССП пока недоступны.**
Статус доступа публикуется на [карточке услуги](https://atomno-mcp.ru/mcp/fssp/).
Для входа в размещённый API используйте ранее выданный действующий ключ Atomno для ФССП.
Режим `atomno_pro` выбран по умолчанию. Задайте ключ в `MCP_FSSP_ATOMNO_API_KEY`.

**Собственный ключ DaMIA.** Режим `damia` использует прежний контракт
`https://api-fssp.damia.ru/api`. Укажите свой совместимый ключ в `MCP_FSSP_DAMIA_KEY`.
В [текущей документации API-ФССП DaMIA](https://damia.ru/apifssp) указан другой адрес
и набор методов. Сверьте с провайдером совместимость своего доступа с прежним
контрактом перед использованием. Исправность актуального контракта этим клиентом
не подтверждена.

Без подходящего доступа проверьте сведения вручную в
[банке исполнительных производств ФССП](https://fssp.gov.ru/iss/ip) или
[банке розыска должников ФССП](https://fssp.gov.ru/iss/wanted).
Установка пакета сама по себе доступа к данным не даёт.

## Установка и запуск

```bash
pipx install atomno-mcp-fssp
atomno-mcp-fssp --version
atomno-mcp-fssp --help
```

Для Cursor (`~/.cursor/mcp.json`) или Claude Desktop (`claude_desktop_config.json`)
добавьте блок в существующую конфигурацию. Пример рассчитан на уже выданный ключ
Atomno для ФССП.

```json
{
  "mcpServers": {
    "fssp": {
      "command": "uvx",
      "args": ["atomno-mcp-fssp"],
      "env": {
        "MCP_FSSP_PROVIDER": "atomno_pro",
        "MCP_FSSP_ATOMNO_API_KEY": "<ранее выданный ключ для ФССП>"
      }
    }
  }
}
```

Для собственного совместимого ключа DaMIA задайте `MCP_FSSP_PROVIDER=damia` и
`MCP_FSSP_DAMIA_KEY` в блоке `env`. Клиент читает окружение процесса.
Файл [`.env.example`](.env.example) служит справочником переменных.

`atomno-mcp-fssp --check-config` проверяет локальную настройку. Фактический
доступ к источнику подтверждает ответ на запрос.

## Инструменты

| Инструмент | Назначение |
|---|---|
| `ping` | Версия, выбранный адаптер и состояние локальной настройки. |
| `check_individual_debts(fio, birth_date, region?)` | Исполнительные производства физлица по ФИО и дате рождения. |
| `check_legal_entity_debts(inn?, ogrn?)` | Исполнительные производства компании или ИП по ИНН либо ОГРН/ОГРНИП. |
| `get_proceeding_details(proceeding_id)` | Карточка одного исполнительного производства по номеру. |
| `check_debtor_wanted(fio, birth_date)` | Отдельная проверка по банку розыска должников. При недоступном источнике используйте официальный банк розыска вручную. |

`not_found=true` означает, что источник явно сообщил об отсутствии записей.
Ошибка доступа или источника означает, что проверка не выполнена.

## Переменные окружения

| Переменная | Назначение |
|---|---|
| `MCP_FSSP_PROVIDER` | Выбор адаптера. `atomno_pro` по умолчанию, `damia` для прежнего API-ФССП DaMIA. |
| `MCP_FSSP_ATOMNO_API_KEY` | Ранее выданный действующий ключ Atomno для ФССП. Поддерживается прежнее имя `ATOMNO_API_KEY`. |
| `MCP_FSSP_ATOMNO_API_BASE` | Адрес размещённого API. По умолчанию `https://api.atomno-mcp.ru/mcp-fssp/v1`. Поддерживается прежнее имя `ATOMNO_API_BASE`. |
| `MCP_FSSP_DAMIA_KEY` | Собственный совместимый ключ прежнего API-ФССП DaMIA. |
| `MCP_FSSP_HTTP_TIMEOUT` | Таймаут в секундах. По умолчанию 15. |
| `MCP_FSSP_USER_AGENT` | Необязательный User-Agent. |
| `MCP_FSSP_AUDIT_DB` | Путь к локальному SQLite-аудиту. По умолчанию `./audit.sqlite`. |
| `MCP_FSSP_LOG_LEVEL` | Уровень журнала. По умолчанию INFO. |

## Использование сведений

ФИО и дата рождения передаются выбранному источнику при запросе о физлице.
Идентификатор запроса в локальном аудите хэшируется. Обрабатывайте персональные
данные на законном основании. Сведения клиента носят справочный характер.
Для юридически значимых решений сверяйте их с первичными документами ФССП.

## Лицензия

[MIT](LICENSE) © 2026 atomno.
