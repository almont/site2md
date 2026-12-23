# 0001 — Concorrência com asyncio + httpx

Status: Aceita
Data: 2026-12-23

## Contexto
O crawler precisa baixar de dezenas a milhares de páginas com concorrência limitada por host e um atraso entre requisições. Ele também precisa retomar após interrupção. Essa escolha define a forma de todo o núcleo.

## Opções
| Critério | asyncio + httpx 0.29 | asyncio + aiohttp 3.14 | threads + requests 2.34 |
|---|---|---|---|
| Polidez | semáforo + sleep | semáforo + sleep | locks manuais |
| Escala | ótima | ótima | boa |
| Testes | MockTransport nativo | precisa de servidor | simples |
| Maturidade | 0.x, "Beta", ativo | estável | estável, lento |

## Decisão
asyncio + httpx (`AsyncClient`), com a versão fixada no lockfile.

## Consequências
- (+) Concorrência controlada e simples de testar sem rede.
- (−) Código todo `async`; os testes precisam de suporte a async.
- (−) httpx ainda está em 0.x: atualizações exigem revisar o changelog.

## Reversibilidade
Trocar para aiohttp custa pouco: só o módulo de fetch muda. Trocar para threads custa caro: é uma reescrita do orquestrador.

## Fontes (verificadas em 2026-12-23)
- https://pypi.org/project/httpx/ — 0.29.0 (2026-11-26), BSD-3, Python >=3.10
- https://pypi.org/project/aiohttp/ — 3.14.5 (2026-10-11)
- https://pypi.org/project/requests/ — 2.34.2 (2026-05-14)
