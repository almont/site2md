# Refinamento — Crawler local de site para Markdown

Status: **acordado**, pronto para `implementing`
Data: 2026-12-23
Base: [planning.md](planning.md) · [architecture.md](../../architecture.md) · ADRs [0001](../../decisions/0001-asyncio-httpx.md), [0002](../../decisions/0002-sqlite-crawl-state.md), [0003](../../decisions/0003-trafilatura-markdown.md)

## Contexto verificado

Este é um projeto novo: a pasta não tem código nem Git, só `docs/`. A arquitetura e os ADRs aceitos servem de base no lugar do código-fonte. Nenhum comando de instalação, build ou teste foi executado nesta fase.

## Decisões desta fase

| # | Tema | Decisão |
|---|------|---------|
| R1 | Query strings | A query string é mantida, com os parâmetros ordenados. Parâmetros de rastreamento (`utm_*`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`) são removidos. **Aceito pelo usuário.** |
| R2 | Cabeçalho do MD | Front matter YAML com `title`, `source_url` e `fetched_at` (ISO-8601 UTC). **Aceito pelo usuário.** |
| R3 | Detecção de HTML | Uma página só é processada se `Content-Type` contém `text/html` ou `application/xhtml+xml`. Antes do GET, links cuja extensão indica claramente não-HTML (`.pdf`, `.png`, `.jpg`, `.zip` etc.) são descartados para poupar requisições. Padrão técnico. |
| R4 | Retomada | Rodar de novo com a mesma pasta de saída retoma o crawl, mas só se a URL inicial for a mesma; se for outra, o programa aborta com erro. A opção `--restart` apaga o estado e recomeça. Padrão técnico. |
| R5 | Valores padrão | `--concurrency 4`, `--delay 0.5` s entre requisições, `--timeout 20` s, 3 tentativas com backoff exponencial para 429/5xx/timeout (respeitando `Retry-After`) e User-Agent `site2md/<versão>`. Se o `robots.txt` definir `Crawl-delay`, ele prevalece quando for maior que o `--delay`. Padrão técnico. |
| R6 | `robots.txt` inacessível | Adicionada durante o `implementing` e ajustada após a revisão. Seguindo a RFC 9309, um `robots.txt` que continua inacessível depois de 3 tentativas (erro de rede, 429 ou 5xx) bloqueia o site inteiro. Um 4xx libera tudo. O bloqueio aparece como aviso na CLI e no `_report.md`. Aceito pelo usuário. |
| R7 | Redirecionamentos | Adicionada após a revisão. Cada salto é checado antes de ser pedido: outro host vira `skipped redirect-external` e não é baixado; destino bloqueado pelo robots vira `skipped robots`; destino já baixado ou em andamento vira apelido, sem novo download. A página é salva sob a URL final, e a URL original vira um apelido com um `.md` curto que aponta para ela. Quando a URL inicial redireciona para outro host, a CLI mostra uma dica. O esquema do estado passou para a versão 2 (coluna `alias_of`); um estado de outra versão exige `--restart`. |

## Contrato da CLI

```
scrape URL [-o PASTA=./output] [--max-pages N] [--max-depth N]
           [--concurrency 4] [--delay 0.5] [--timeout 20] [--restart] [-v]
```

Códigos de saída:
- `0`: concluído, mesmo que algumas páginas tenham dado erro (elas aparecem no relatório).
- `1`: erro de uso ou de configuração.
- `130`: interrompido com Ctrl+C. O estado é salvo e o crawl pode ser retomado.

Ao terminar, o programa imprime um resumo (salvas, ignoradas, com erro e pendentes) e grava `<saida>/_report.md` com a lista de URLs que deram erro.

## Regras de URL

**Normalização**, em `urls.py`:
1. Resolver a URL relativa em relação à URL base, respeitando `<base href>`.
2. Aceitar só os esquemas `http` e `https`.
3. Passar o host para minúsculas e remover a porta padrão.
4. Remover o fragmento (`#...`).
5. Converter um caminho vazio em `/`.
6. Aplicar a regra R1 na query string.

**Escopo:** a URL está no escopo se o host for exatamente o host da URL inicial. `http` e `https` do mesmo host contam como a mesma página, e a chave normalizada usa o esquema da URL inicial. Um redirecionamento para outro host é tratado como link externo e não é seguido.

**Mapeamento de URL para arquivo:** o arquivo fica em `<saida>/<host>/<caminho>`.
- Caminho terminado em `/`: `.../index.md`.
- Caminho com extensão `.html`, `.htm` ou `.php`: a extensão é trocada por `.md`.
- Outros caminhos: recebem `.md` no final.
- Com query string: sufixo `__q-<8 hex do sha1 da query>` antes do `.md`.
- Segmentos de caminho são decodificados e caracteres inválidos em Windows (`<>:"\|?*`) viram `_`.
- Colisões, como `/a` (arquivo `a.md`) e `/a/` (`a/index.md`), não ocorrem por construção. Qualquer colisão restante é resolvida pelo índice `UNIQUE` em `file_path`, acrescentando `-2`, `-3` etc.

**Reescrita de links**, feita no MD gerado:
- Um link interno para página **já mapeada** vira caminho relativo ao `.md` atual.
- Um link interno para página ainda não capturada também é reescrito, porque o caminho é determinístico. No fim de cada raspagem, links para arquivos que não existem (página com erro ou não baixada) voltam para a URL da web, e links da web cuja página ganhou arquivo viram locais (PR #11).
- Links fora do escopo, links para arquivos não-HTML e links bloqueados pelo robots ficam como URL absoluta.

## Esquema SQLite (ADR 0002)

```sql
CREATE TABLE meta  (key TEXT PRIMARY KEY, value TEXT);  -- start_url, schema_version
CREATE TABLE pages (
  url        TEXT PRIMARY KEY,           -- normalizada
  depth      INTEGER NOT NULL,
  status     TEXT NOT NULL,              -- pending|in_progress|done|skipped|error
  reason     TEXT,                       -- erro, robots, non-html, redirect-external
  file_path  TEXT UNIQUE,
  attempts   INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);
```

Ao iniciar, as páginas que ficaram em `in_progress` voltam para `pending`, porque uma interrupção pode tê-las deixado pela metade. Há uma única conexão com o banco, usada só no loop de eventos, com commit depois de cada página. A gravação do `.md` acontece antes do commit e é atômica: o arquivo é escrito como `.tmp` e depois renomeado.

## Módulos (`src/site2md/`)

| Arquivo | Responsabilidade |
|---|---|
| `cli.py` | Ler as opções com click, mostrar o progresso com rich e definir os códigos de saída |
| `crawler.py` | Orquestrador asyncio: workers, semáforo, atraso, profundidade e limite de páginas |
| `fetch.py` | `httpx.AsyncClient`, tentativas, verificação do Content-Type e do host final |
| `robots.py` | Baixar o `robots.txt` com httpx e interpretá-lo com protego. Sem `robots.txt` (404), tudo é permitido |
| `urls.py` | Normalização, escopo e mapeamento de URL para caminho de arquivo |
| `links.py` | Extrair os `href` com lxml e `<base>`, ignorando `mailto:`, `javascript:` e `tel:` |
| `convert.py` | Gerar o MD com a trafilatura e montar o front matter |
| `rewrite.py` | Reescrever os links internos do MD para caminhos relativos |
| `state.py` | Camada SQLite |

## Passos de implementação

1. **Spike da trafilatura** (fecha o risco do ADR 0003): confirmar com 3 HTMLs de exemplo que `include_links=True` gera links `[texto](url)` no MD. Se não gerar, seguir o plano B do ADR: trafilatura para HTML limpo e markdownify para converter. Critério de aceite: nenhum.
2. **Walking skeleton:** `pyproject` com uv, layout `src/`, comando `scrape`, ruff, pytest e CI no GitHub Actions. Um teste ponta a ponta com um site de 2 páginas servido por `httpx.MockTransport` gera 2 arquivos `.md`. Critérios de aceite: 1 e 9.
3. **`urls.py` com testes unitários** de normalização, escopo e mapeamento, incluindo colisões e query strings. Critérios de aceite: 2 e 5.
4. **`state.py` com retomada:** testar com um crawl interrompido que é retomado. Critério de aceite: 6.
5. **`links.py`, `rewrite.py` e `convert.py`:** testar que os links internos ficam relativos, que os externos ficam absolutos e o front matter. Critérios de aceite: 3 e 4.
6. **`robots.py`, `fetch.py` com tentativas, não-HTML e limites:** testar com páginas bloqueadas, 429 com `Retry-After`, PDF, redirecionamento externo, `--max-pages` e `--max-depth`. Critérios de aceite: 5, 7 e 8.
7. **CLI e relatório:** códigos de saída, `_report.md` e `--restart`. Critérios de aceite: 6 e 8.
8. **Teste manual** num site real pequeno de documentação, com `--max-pages 50`. É só verificação, não fica automatizado.

## Testes propostos (nenhum foi executado)

- Testes unitários: `urls.py`, `rewrite.py` e `convert.py`, este último com HTML de fixture.
- Testes de integração: um site fixture em memória via `httpx.MockTransport`, cobrindo loop de links, robots, 404/500/429, PDF, redirecionamento para outro host e uma interrupção simulada (cancelar após N páginas e retomar).
- Comandos: `uv run ruff check`, `uv run ruff format --check` e `uv run pytest`.

## Riscos e controles

| Risco | Controle |
|---|---|
| Links perdidos na saída MD da trafilatura | Spike no passo 1 e plano B com markdownify |
| Crawl infinito por causa de query strings | Remoção de parâmetros de rastreamento, `--max-pages` e `--max-depth`. O log mostra a contagem de páginas pendentes |
| Bloqueio pelo site | Concorrência baixa, atraso, `Crawl-delay` e `Retry-After` |
| Estado inconsistente após Ctrl+C | Escrita atômica do arquivo, commit por página e páginas `in_progress` voltando a `pending` |
| Páginas que dependem de JS saem vazias | Fora do escopo da v1. Quando o conteúdo extraído vem vazio, a página fica como `skipped` com reason `empty-content` |

## Premissas restantes

- `rel=canonical` é ignorado na v1. A deduplicação depende só da normalização da URL.
- O sitemap (`sitemap.xml`) não é usado como fonte de URLs na v1.
- Páginas com conteúdo vazio não geram arquivo.

## Próxima fase

`implementing`, começando pelo spike (passo 1) e pelo walking skeleton (passo 2).
