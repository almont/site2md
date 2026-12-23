# 0002 — Estado de retomada em SQLite

Status: Aceita
Data: 2026-12-23

## Contexto
A retomada após Ctrl+C ou queda é um requisito. A fila, a deduplicação de URLs, o status por página e o relatório final precisam de persistência confiável para milhares de URLs.

## Opções
| Critério | SQLite (stdlib) | JSONL append-only |
|---|---|---|
| Atomicidade | transações | risco de linha final truncada |
| Deduplicação | índice UNIQUE | set em memória reconstruído |
| Relatório | SQL | varredura do arquivo |
| Inspeção manual | precisa de ferramenta | editor de texto |

## Decisão
SQLite via `sqlite3` da stdlib, em `<saida>/.crawl-state.db`, com uma tabela de URLs (URL normalizada única, status, profundidade, erro, caminho do arquivo). Todo acesso ao banco passa por uma única tarefa ou conexão.

## Consequências
- (+) Retomada e deduplicação robustas, sem dependência extra.
- (−) O estado não é legível sem o `sqlite3` CLI.
- (−) Mudanças de esquema exigem migração ou recomeçar o crawl.

## Reversibilidade
Média: reescrever a camada de estado e descartar os crawls em andamento.

## Fontes (verificadas em 2026-12-23)
- Módulo `sqlite3` da biblioteca padrão do CPython 3.12–3.15 (https://endoflife.date/python)
